import ast
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
DIRECTORIES = ("nodes", "translation", "mutation", "lifting", "testing")
SKIPPED = {"node_modules", "vendor", "_upstream", "__pycache__"}
FILES = sorted(p for d in DIRECTORIES for p in (ROOT / d).rglob("*.py")
               if not SKIPPED & set(p.parts) and (ROOT / "testing" / "data") not in p.parents)


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_comments_or_docstrings(path):
    with tokenize.open(path) as handle:
        comments = [t.start[0] for t in tokenize.generate_tokens(handle.readline)
                    if t.type == tokenize.COMMENT]
    assert not comments, f"comments on lines {comments}"
    scopes = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
    tree = ast.parse(path.read_bytes())
    documented = [getattr(n, "name", "module") for n in ast.walk(tree)
                  if isinstance(n, scopes) and ast.get_docstring(n, clean=False) is not None]
    assert not documented, f"docstrings on {documented}"
