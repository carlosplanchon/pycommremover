#!/usr/bin/env python3
"""Remove comments and docstrings from Python source code.

At the language level these are three different constructs, so the library
keeps them apart:

* **Line comments** -- ``#`` comments. The tokenizer discards them; no runtime
  effect.
* **Block comments** -- bare triple-quoted string statements that are *not*
  docstrings. Python has no block-comment syntax, so a lone string is the
  idiom; it evaluates to a discarded no-op.
* **Docstrings** -- the string literal in the first statement of a module,
  class or function. Unlike the two above it survives into ``__doc__`` and is
  visible to ``help()``, ``doctest`` and IDEs.

:func:`remove_comments` deletes line and block comments only (both no-ops), so
it is behaviour-preserving and keeps docstrings. :func:`remove_docstrings`
deletes docstrings and therefore *does* change ``__doc__``.
:func:`remove_comments_and_docstrings` does both in a single pass.

Correctness comes from analysing the source with the standard-library
``tokenize`` and ``ast`` modules: a ``#`` inside a string is never mistaken
for a comment, and a real string value (an assignment, a call argument, an
f-string) is never removed. The input must be syntactically valid Python.
"""

import ast
import bisect
import io
import tokenize


__all__ = [
    "remove_comments",
    "remove_docstrings",
    "remove_comments_and_docstrings",
]


# (start_row, start_col, end_row, end_col, action): a span of the source and
# what to do with it. Rows are 1-indexed; cols are 0-indexed *character*
# offsets, as ``tokenize`` reports them. ``ast`` reports UTF-8 *byte* offsets
# instead, so its columns go through ``_char_col`` first.
Edit = tuple[int, int, int, int, str]

_BLANK = "blank"  # overwrite the span with spaces
_PASS = "pass"  # blank it, then write ``pass`` at its start
# Delete the span, which a statement follows on its logical line (``_cut``):
_CUT = "cut"  # the span opens the logical line, on its own row
_SPLICE = "splice"  # it opens the line, after ``\`` continuation rows
_JOIN = "join"  # it comes after code on the line

# AST nodes whose first statement may be a docstring.
_DOCSTRING_OWNERS = (
    ast.Module,
    ast.ClassDef,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
)

# Tokens after which no other statement follows on the same logical line.
_LINE_END = (
    tokenize.NEWLINE,
    tokenize.NL,
    tokenize.COMMENT,
    tokenize.ENDMARKER,
)


def _is_string_statement(node: ast.AST) -> bool:
    """True if ``node`` is a bare string-literal statement."""
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


def _char_col(line: str, byte_col: int) -> int:
    """Convert an ``ast`` column, a UTF-8 byte offset, into an index of ``line``.

    The two only agree while the line is pure ASCII: ``"ñ"`` is one character
    but two bytes, so slicing ``line`` with the raw ``ast`` offset would cut in
    the wrong place.
    """
    if line.isascii():
        return byte_col
    return len(line.encode("utf-8")[:byte_col].decode("utf-8"))


def _cut_action(
    tokens: list[tokenize.TokenInfo],
    starts: list[tuple[int, int]],
    row: int,
    col: int,
) -> str:
    """How to delete a span at ``(row, col)`` that a statement follows.

    It depends on what comes before the span on its logical line, which the
    token before it tells: code (``_JOIN``), or nothing, with the line opening
    on the span's row (``_CUT``) or on ``\\`` continuation rows before it
    (``_SPLICE``). INDENT and DEDENT are passed over: where they go after a
    continuation changed in Python 3.12.
    """
    i = bisect.bisect_left(starts, (row, col)) - 1
    while i >= 0 and tokens[i].type in (tokenize.INDENT, tokenize.DEDENT):
        i -= 1
    if i >= 0 and tokens[i].type not in (tokenize.NEWLINE, tokenize.NL):
        return _JOIN
    opening_row = tokens[i].end[0] + 1 if i >= 0 else 1
    return _CUT if row == opening_row else _SPLICE


def _string_edits(
    text: str,
    tree: ast.Module,
    tokens: list[tokenize.TokenInfo],
    *,
    docstrings: bool | None,
) -> list[Edit]:
    """Edits that remove the selected bare string statements.

    ``docstrings`` selects which ones: ``True`` only docstrings, ``False`` only
    non-docstring block comments, ``None`` every bare string statement.

    The whole statement goes, parentheses included (``("doc")``), together
    with the ``;`` after it, if any: ``a; "x"; b`` must not become ``a; ; b``.
    When another statement follows on the same logical line, the removed one
    is cut out instead of blanked, so the next one takes its place -- and its
    indentation. If the removals would leave a block empty, its first
    statement becomes ``pass``, since an empty block is a syntax error.
    """
    lines = text.split("\n")  # the same rows ``_apply`` edits
    starts = [tok.start for tok in tokens]

    doc_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, _DOCSTRING_OWNERS):
            if node.body and _is_string_statement(node.body[0]):
                doc_ids.add(id(node.body[0]))

    removed = [
        node
        for node in ast.walk(tree)
        if _is_string_statement(node)
        and (docstrings is None or (id(node) in doc_ids) == docstrings)
    ]
    removed_ids = {id(node) for node in removed}

    # The first statement of every block that the removals would leave empty.
    pass_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module):
            continue  # an empty module is still valid; no ``pass`` needed.
        for _field, value in ast.iter_fields(node):
            if (
                isinstance(value, list)
                and value
                and isinstance(value[0], ast.stmt)
                and all(id(stmt) in removed_ids for stmt in value)
            ):
                pass_ids.add(id(value[0]))

    by_start = {
        (node.lineno, _char_col(lines[node.lineno - 1], node.col_offset)): node
        for node in removed
    }
    merged: set[int] = set()
    edits: list[Edit] = []
    for srow, scol in sorted(by_start):
        node = first = by_start[(srow, scol)]
        if id(node) in merged:
            continue  # inside the span of the run it belongs to
        # One span for the whole run of removed statements that starts here,
        # each with its ``;``: in ``x; "a"; "b"; y`` it covers ``"a"; "b"; ``.
        while True:
            erow = node.end_lineno
            ecol = _char_col(lines[erow - 1], node.end_col_offset)
            i = bisect.bisect_left(starts, (erow, ecol))
            if tokens[i].exact_type == tokenize.SEMI:
                erow, ecol = tokens[i].end
                i += 1
            following = tokens[i]
            if following.start not in by_start:
                break
            node = by_start[following.start]
            merged.add(id(node))
        if following.type not in _LINE_END:  # a statement that stays
            action = _cut_action(tokens, starts, srow, scol)
            edits.append((srow, scol, *following.start, action))
            continue
        if following.start[0] > erow:
            # ``\`` continuations up to the end of the line go too: left
            # alone, one could open a logical line, at a column that is no
            # indentation level, which Python 3.11's ``tokenize`` rejects.
            erow, ecol = following.start
        action = _PASS if id(first) in pass_ids else _BLANK
        edits.append((srow, scol, erow, ecol, action))
    return edits


def _cut(
    lines: list[str],
    srow: int,
    scol: int,
    erow: int,
    ecol: int,
    action: str,
    keep: dict[int, int],
) -> None:
    """Delete a span that another statement follows on its logical line.

    Within a row, that statement moves into the span's place. Across rows (a
    multi-line string), deleting rows would renumber the code below, so they
    stay, and that statement stays on the last one:

    * ``_CUT``: the other rows are left empty (but for a comment in ``keep``),
      and the statement opens a new logical line, at the span's indentation.
    * ``_JOIN``: they become ``\\`` continuations, which keep the logical line
      whole: in ``if x: <multi-line string>; y``, ``y`` stays in the ``if``.
    * ``_SPLICE``: the same, but the span's indentation moves down with the
      statement. At the start of a logical line, a ``\\`` after indentation
      would fix the line's indentation at its column, which with tabs is a
      ``TabError``; after a ``\\`` at column 0, it is measured where the code
      starts.

    A continued row loses any comment on it: no ``\\`` can come after one.
    """
    if srow == erow:
        line = lines[srow - 1]
        lines[srow - 1] = line[:scol] + line[ecol:]
        return
    head = lines[srow - 1][:scol]
    for row in range(srow, erow):
        line = lines[row - 1]
        eol = "\r" if line.endswith("\r") else ""
        if action != _CUT:
            prefix = head if action == _JOIN and row == srow else ""
            lines[row - 1] = prefix + "\\" + eol
        elif row in keep:
            lines[row - 1] = " " * keep[row] + line[keep[row]:]
        else:
            lines[row - 1] = eol
    rest = lines[erow - 1][ecol:]
    lines[erow - 1] = rest if action == _JOIN else head + rest


def _apply(text: str, edits: list[Edit], keep: dict[int, int]) -> str:
    """Apply ``edits``, then trim the line ends they left dead.

    Edits run from last to first, so cutting text out of a line never shifts
    one still to come. ``keep`` maps rows to the column of a comment that
    stays even inside a span: :func:`remove_docstrings` keeps comments, also
    one in the parentheses of a docstring it removes.

    A line is ``rstrip``-ped only when a removal reached its end -- that is
    the only whitespace we made dead. Anything we did not touch is returned
    verbatim, so trailing whitespace *inside* a preserved (multi-line) string
    is never altered, even when the removal shares the line via ``;``.
    """
    lines = text.split("\n")
    rstrip_rows: set[int] = set()

    for srow, scol, erow, ecol, action in sorted(edits, reverse=True):
        if action in (_CUT, _SPLICE, _JOIN):
            _cut(lines, srow, scol, erow, ecol, action, keep)
            continue
        for row in range(srow, erow + 1):
            line = lines[row - 1]
            start = scol if row == srow else 0
            end = ecol if row == erow else keep.get(row, len(line))
            lines[row - 1] = line[:start] + " " * (end - start) + line[end:]
            if end == len(line):  # removal reached the end of the line
                rstrip_rows.add(row)
            if action == _PASS and row == srow:
                # Over the spaces just made, never over text that stays:
                # ``def f(): "" #c`` must not become ``def f(): passc``.
                line = lines[row - 1]
                room = min(4, end - start)
                lines[row - 1] = line[:start] + "pass" + line[start + room:]
                rstrip_rows.add(row)

    return "\n".join(
        line.rstrip() if row in rstrip_rows else line
        for row, line in enumerate(lines, start=1)
    )


def _remove(text: str, *, comments: bool, docstrings: bool | None) -> str:
    """Shared body of the public functions (see :func:`_string_edits`)."""
    tree = ast.parse(text)  # first, so that invalid input raises SyntaxError
    tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    edits = _string_edits(text, tree, tokens, docstrings=docstrings)
    comment_tokens = [tok for tok in tokens if tok.type == tokenize.COMMENT]
    if comments:
        edits += [(*tok.start, *tok.end, _BLANK) for tok in comment_tokens]
        return _apply(text, edits, keep={})
    keep = {tok.start[0]: tok.start[1] for tok in comment_tokens}
    return _apply(text, edits, keep=keep)


def remove_comments(text: str) -> str:
    """Return ``text`` with line and block comments removed, docstrings kept.

    Behaviour-preserving: only ``#`` comments and non-docstring string
    statements -- both no-ops at runtime -- are deleted. Line numbers of the
    remaining code are preserved.
    """
    return _remove(text, comments=True, docstrings=False)


def remove_docstrings(text: str) -> str:
    """Return ``text`` with docstrings removed, comments kept.

    This changes ``__doc__`` (and what ``help()``/``doctest`` see), which is
    why it is separate from :func:`remove_comments`.
    """
    return _remove(text, comments=False, docstrings=True)


def remove_comments_and_docstrings(text: str) -> str:
    """Return ``text`` with comments, block comments and docstrings removed.

    A single-pass equivalent of applying both :func:`remove_comments` and
    :func:`remove_docstrings`.
    """
    return _remove(text, comments=True, docstrings=None)
