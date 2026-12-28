"""A repository method returns a record, not an untyped dict (#688, #690).

`Any` switches the type checker off: `record["first_nmae"]` passes `ty` and
fails at runtime. CODING_STANDARDS.md, "Repositories", describes the record
that goes in its place. What a method *takes* is not checked: a partial update
stays a dict, to keep "left out" and "null" distinct.

Static analysis only: the modules are parsed, never imported.
"""

import ast
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _is_untyped_dict(annotation: ast.expr | None) -> bool:
    """Whether a return annotation holds a dict of `Any`, at any depth.

    A bare `dict` counts: its values are `Any` too.
    """
    if annotation is None:
        return False
    subscripted = [n for n in ast.walk(annotation) if isinstance(n, ast.Subscript)]
    typed = {
        id(node.value)
        for node in subscripted
        if isinstance(node.slice, ast.Tuple)
        and ast.unparse(node.slice.elts[-1]) not in {"Any", "object"}
    }
    return any(
        ast.unparse(node) in {"dict", "Mapping"} and id(node) not in typed
        for node in ast.walk(annotation)
        if isinstance(node, ast.Name)
    )


def _methods_returning_dicts() -> dict[str, list[str]]:
    """The offending methods of each repository class, by `module:class`."""
    found: dict[str, list[str]] = {}
    for path in sorted((BACKEND_DIR / "app").rglob("*.py")):
        module = ".".join(path.relative_to(BACKEND_DIR).with_suffix("").parts)
        for cls in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(cls, ast.ClassDef):
                continue
            if not cls.name.endswith(("Repository", "Repo")):
                continue
            methods = [
                item.name
                for item in cls.body
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
                and _is_untyped_dict(item.returns)
            ]
            if methods:
                found[f"{module}:{cls.name}"] = methods
    return found


def test_repositories_return_records() -> None:
    offenders = _methods_returning_dicts()
    assert not offenders, (
        f"These repository methods return an untyped dict: {offenders}. Return a "
        'record instead; see "Repositories" in CODING_STANDARDS.md.'
    )


@pytest.mark.parametrize(
    ("annotation", "untyped"),
    [
        ("dict[str, Any]", True),
        ("dict[str, Any] | None", True),
        ("builtins.list[dict[str, Any]]", True),
        ("dict[str, dict[str, Any]]", True),
        ("dict", True),
        ("list[dict]", True),
        ("builtins.list[dict] | None", True),
        ("dict[str, dict]", True),
        ("Mapping", True),
        ("MemberFederationRecord | None", False),
        ("dict[str, MemberFederationRecord]", False),
        ("dict[str, int]", False),
        ("None", False),
    ],
)
def test_detects_an_untyped_dict_at_any_depth(annotation: str, untyped: bool) -> None:
    assert _is_untyped_dict(ast.parse(annotation, mode="eval").body) is untyped
