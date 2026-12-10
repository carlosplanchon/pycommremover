"""Tests for pycommremover."""

import ast

import pytest

from pycommremover import (
    remove_comments,
    remove_comments_and_docstrings,
    remove_docstrings,
)


def _parses(src: str) -> bool:
    """True if ``src`` is syntactically valid Python."""
    try:
        ast.parse(src)
        return True
    except SyntaxError:
        return False


# --- remove_comments: line comments -----------------------------------------


def test_trailing_line_comment_is_removed():
    assert remove_comments("x = 1  # a comment") == "x = 1"


def test_full_line_comment_becomes_blank():
    assert remove_comments("# a comment\ny = 2") == "\ny = 2"


def test_hash_inside_double_quoted_string_is_kept():
    src = 'url = "http://example.com#section"'
    assert remove_comments(src) == src


def test_hash_inside_single_quoted_string_is_kept():
    src = "s = 'a # b'"
    assert remove_comments(src) == src


def test_hash_inside_call_argument_is_kept():
    src = 'print("# not a comment")'
    assert remove_comments(src) == src


def test_hash_inside_fstring_is_kept():
    src = 'label = f"value #{n}"'
    assert remove_comments(src) == src


# --- remove_comments: block comments (bare non-docstring strings) ------------


def test_standalone_block_comment_is_removed():
    src = 'x = 1\n"""a block comment"""\ny = 2'
    assert remove_comments(src) == "x = 1\n\ny = 2"


def test_block_comment_only_in_block_gets_pass():
    src = 'if cond:\n    """just a note"""'
    out = remove_comments(src)
    assert out == "if cond:\n    pass"
    assert _parses(out)


# --- remove_comments: docstrings and real strings are kept ------------------


def test_remove_comments_keeps_module_docstring():
    src = '"""Module docstring."""\nimport os'
    assert remove_comments(src) == src


def test_remove_comments_keeps_function_docstring():
    src = 'def f():\n    """doc"""\n    return 1'
    assert remove_comments(src) == src


def test_triple_quoted_assignment_is_kept():
    src = 'sql = """SELECT * FROM t"""\nx = 1'
    assert remove_comments(src) == src


def test_triple_quoted_argument_is_kept():
    src = 'run("""SELECT 1""")'
    assert remove_comments(src) == src


def test_bare_fstring_is_kept():
    # A bare f-string can have side effects, so it is never removed.
    src = 'f"""{compute()}"""'
    assert remove_comments(src) == src


# --- remove_docstrings ------------------------------------------------------


def test_module_docstring_is_removed():
    src = '"""Module docstring."""\nimport os'
    assert remove_docstrings(src) == "\nimport os"


def test_function_docstring_is_removed():
    src = 'def f():\n    """doc"""\n    return 1'
    assert remove_docstrings(src) == "def f():\n\n    return 1"


def test_class_docstring_is_removed():
    src = 'class C:\n    """doc"""\n    x = 1'
    assert remove_docstrings(src) == "class C:\n\n    x = 1"


def test_multiline_docstring_is_removed():
    src = 'def g():\n    """\n    line one\n    line two\n    """\n    return 2'
    out = remove_docstrings(src)
    assert out == "def g():\n\n\n\n\n    return 2"
    assert _parses(out)


def test_docstring_only_function_gets_pass():
    src = 'def stub():\n    """Just docs."""'
    out = remove_docstrings(src)
    assert out == "def stub():\n    pass"
    assert _parses(out)


def test_single_line_docstring_only_function_gets_pass():
    src = 'def stub(): """docs"""'
    out = remove_docstrings(src)
    assert out == "def stub(): pass"
    assert _parses(out)


def test_remove_docstrings_keeps_comments():
    src = "x = 1  # keep me"
    assert remove_docstrings(src) == src


def test_remove_docstrings_keeps_non_docstring_block_string():
    src = 'x = 1\n"""not a docstring"""'
    assert remove_docstrings(src) == src


# --- remove_comments_and_docstrings -----------------------------------------


def test_combined_removes_everything():
    src = 'def f():\n    """doc"""\n    x = 1  # c\n    """note"""\n    return x'
    out = remove_comments_and_docstrings(src)
    kept = [line for line in out.splitlines() if line.strip()]
    assert kept == ["def f():", "    x = 1", "    return x"]
    assert _parses(out)


def test_combined_stub_gets_pass():
    src = 'def stub():\n    """docs"""  # trailing'
    out = remove_comments_and_docstrings(src)
    assert out == "def stub():\n    pass"
    assert _parses(out)


# --- non-ASCII text ---------------------------------------------------------
# ``ast`` reports columns as UTF-8 byte offsets while ``str`` is indexed by
# characters: cuts must land on the right character for 2-, 3- and 4-byte
# characters alike.


@pytest.mark.parametrize("ch", ["ñ", "€", "中", "🐍"])
def test_block_comment_after_non_ascii_on_same_line(ch):
    out = remove_comments(f'x = "{ch}"; """nota"""')
    assert out == f'x = "{ch}";'
    assert _parses(out)


@pytest.mark.parametrize("name", ["año", "π", "变量"])
def test_pass_after_non_ascii_identifier(name):
    out = remove_comments(f'if {name}: """nota"""')
    assert out == f"if {name}: pass"
    assert _parses(out)


def test_non_ascii_one_line_docstring_leaves_empty_line():
    src = 'def f():\n    """Función 🐍."""\n    return 1'
    assert remove_docstrings(src) == "def f():\n\n    return 1"


def test_non_ascii_on_docstring_closing_line():
    src = 'def f():\n    """Uno.\n    Más ñandú."""\n    return 1'
    assert remove_docstrings(src) == "def f():\n\n\n    return 1"


def test_comment_after_non_ascii_code():
    assert remove_comments('s = "ñandú 🐍"  # comentario') == 's = "ñandú 🐍"'


def test_combined_with_non_ascii():
    src = (
        "def f():\n"
        '    """Función."""  # comentario ñ\n'
        '    x = "é"; """nota"""\n'
        "    return x"
    )
    out = remove_comments_and_docstrings(src)
    assert out == 'def f():\n\n    x = "é";\n    return x'
    assert _parses(out)


# --- strings sharing a logical line (;) -------------------------------------


def test_block_comment_between_semicolons():
    out = remove_comments('a = 1; """nota"""; b = 2')
    assert out == "a = 1; b = 2"
    assert _parses(out)


def test_consecutive_block_comments_between_semicolons():
    assert remove_comments('a = 1; "x"; "y"; b = 2') == "a = 1; b = 2"


def test_trailing_semicolon_goes_with_the_string():
    assert remove_comments('a = 1; """nota""";') == "a = 1;"


def test_module_docstring_before_semicolon():
    assert remove_docstrings('"""doc"""; import os') == "import os"


def test_docstring_before_semicolon_keeps_next_statement_indented():
    out = remove_docstrings('def f():\n    """doc"""; return 1')
    assert out == "def f():\n    return 1"
    assert _parses(out)


def test_block_comment_after_header_before_semicolon():
    out = remove_comments('if x: """nota"""; y = 1')
    assert out == "if x: y = 1"
    assert _parses(out)


def test_multiline_string_before_semicolon_keeps_line_numbers():
    # The string's lines stay (empty), so ``b`` keeps its line number.
    out = remove_comments('a = 1\n"""uno\ndos"""; b = 2\nc = 3')
    assert out == "a = 1\n\nb = 2\nc = 3"
    assert [stmt.lineno for stmt in ast.parse(out).body] == [1, 3, 4]


def test_multiline_string_before_semicolon_with_tab_indentation():
    src = 'def f():\n\tk = 0\n\t"""uno\ndos"""; b = 2\n\treturn b\n'
    out = remove_comments(src)
    assert out == "def f():\n\tk = 0\n\n\tb = 2\n\treturn b\n"
    assert _parses(out)


def test_multiline_string_after_line_continuation_keeps_indentation():
    # The logical line starts at the ``\`` row, which sets its indentation;
    # ``c`` must stay inside ``f``.
    src = 'def f():\n    k = 0\n    \\\n"""uno\ndos"""; c = 1\n    return c\n'
    out = remove_comments(src)
    assert out == "def f():\n    k = 0\n    \\\n\\\nc = 1\n    return c\n"
    (func,) = ast.parse(out).body
    assert [stmt.lineno for stmt in func.body] == [2, 5, 6]


def test_line_continuation_after_removed_string_goes_too():
    # Left alone, the ``\`` would open a logical line at column 6, which
    # Python 3.11's tokenize rejects in a block indented with a tab (column 8).
    src = 'def f():\n\tif x: """uno\nd"""; \\\n\n\treturn 0\n'
    out = remove_comments(src)
    assert out == "def f():\n\tif x: pass\n\n\n\treturn 0\n"
    assert remove_comments(out) == out


@pytest.mark.parametrize("indent", ["    ", "\t"])
def test_multiline_string_after_column_0_continuation(indent):
    # After a ``\`` at column 0, the indentation is measured where the code
    # starts, so it must move down with ``c``.
    src = (
        f'def f():\n{indent}k = 0\n\\\n{indent}"""uno\ndos"""; c = 1\n'
        f"{indent}return c\n"
    )
    out = remove_comments(src)
    assert out == (
        f"def f():\n{indent}k = 0\n\\\n\\\n{indent}c = 1\n{indent}return c\n"
    )
    (func,) = ast.parse(out).body
    assert [stmt.lineno for stmt in func.body] == [2, 5, 6]


def test_multiline_string_in_header_keeps_statement_in_block():
    out = remove_comments('if x: """uno\ndos"""; y = 1\nz = 2')
    assert out == "if x: \\\ny = 1\nz = 2"
    if_stmt, z_stmt = ast.parse(out).body
    assert [stmt.lineno for stmt in if_stmt.body] == [2]  # ``y`` still in it
    assert z_stmt.lineno == 3


def test_combined_with_semicolons_and_comments():
    src = 'def f():\n    """doc"""; x = 1  # c\n    "nota"; return x'
    out = remove_comments_and_docstrings(src)
    assert out == "def f():\n    x = 1\n    return x"


# --- parenthesized strings and emptied blocks -------------------------------


def test_parenthesized_docstring_only_statement_gets_pass():
    out = remove_docstrings('def f():\n    ("""doc""")\n')
    assert out == "def f():\n    pass\n"
    assert _parses(out)


def test_parenthesized_multiline_docstring_is_removed_whole():
    src = 'def f():\n    ("uno "\n     "dos")\n    return 1'
    assert remove_docstrings(src) == "def f():\n\n\n    return 1"


def test_comment_inside_parenthesized_docstring_is_kept():
    src = 'def f():\n    ("uno "  # explicación\n     "dos")\n    return 1'
    out = remove_docstrings(src)
    assert out == "def f():\n" + " " * 13 + "# explicación\n\n    return 1"
    assert _parses(out)


def test_comment_inside_parenthesized_docstring_is_kept_next_to_pass():
    src = 'def f():\n    ("uno "  # explicación\n     "dos")\n'
    out = remove_docstrings(src)
    assert out == "def f():\n    pass     # explicación\n\n"
    assert _parses(out)


def test_block_emptied_by_several_strings_gets_pass():
    out = remove_comments('if x:\n    """a"""\n    """b"""\n')
    assert out == "if x:\n    pass\n\n"
    assert _parses(out)


def test_strings_sharing_a_line_in_emptied_block():
    assert remove_comments('if x: "a"; "b"') == "if x: pass"


def test_pass_never_overwrites_a_kept_comment():
    out = remove_docstrings('def f(): "" #c')
    assert out == "def f(): pass #c"
    assert _parses(out)


# --- general properties -----------------------------------------------------


def test_code_without_comments_is_unchanged():
    src = "def add(a, b):\n    return a + b"
    assert remove_comments(src) == src
    assert remove_docstrings(src) == src


def test_trailing_whitespace_inside_multiline_string_is_kept():
    # rstrip must not reach into a preserved string's content (an untouched
    # line stays byte-for-byte identical).
    src = 's = """a   \nb   """\n'
    assert remove_comments(src) == src
    assert remove_comments_and_docstrings(src) == src


def test_remove_comments_keeps_docstring_trailing_whitespace():
    src = 'def f():\n    """line   \n    more   """\n    return 1'
    assert remove_comments(src) == src


def test_touched_line_is_still_trimmed():
    # The line a comment was removed from is still cleaned up, including any
    # whitespace between the code and the comment.
    assert remove_comments("x = 1   # c") == "x = 1"
    assert remove_comments("x = 1  # c   ") == "x = 1"


def test_mid_line_removal_keeps_following_multiline_string():
    # A block comment removed mid-line must not let rstrip reach into a
    # preserved multi-line string that continues on the same physical line.
    src = 'a = 1\n"""note"""; x = """multi   \nend"""\n'
    out = remove_comments(src)
    assert out == 'a = 1\nx = """multi   \nend"""\n'
    assert _parses(out)


def test_remove_comments_is_idempotent():
    src = 'x = 1  # c\n"""block"""\ny = "keep # me"\n'
    once = remove_comments(src)
    assert remove_comments(once) == once


def test_composition_matches_combined():
    src = 'def f():\n    """doc"""\n    x = 1  # c\n    """note"""\n    return x'
    assert remove_comments(remove_docstrings(src)) == remove_comments_and_docstrings(
        src
    )


def test_readme_example():
    text = (
        '\nprint("First line")\n\n"""\n\nprint("Commented line.")\n\n'
        "'''\nprint(\"Commented line 2.\")\n\nprint(\"Commented line 3.\")\n\n"
        "# Single line comment 1.\n'''\n\n# Single line comment.\n"
        'print("Commented line 4.")\n\n"""\n\n# Single line comment 2.\n\n'
        'print("Commented line 5")\n'
    )
    out = remove_comments(text)
    kept = [line for line in out.splitlines() if line.strip()]
    assert kept == ['print("First line")', 'print("Commented line 5")']
