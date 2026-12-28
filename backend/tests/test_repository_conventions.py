"""A repository method returns a record, not a `dict[str, Any]` (#688, #690).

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

# Repositories not yet converted, as `module:class`. The list may only shrink:
# converting one means deleting its lines, and a line left behind fails
# `test_unconverted_list_has_no_stale_entries`.
#
# Leave the `# app/` headings in place when deleting. They keep the entries
# of two modules from being adjacent, so that branches converting different
# modules merge without a conflict. The last conversion deletes them all.
UNCONVERTED: frozenset[str] = frozenset(
    {
        # app/attendance
        "app.attendance.repository:AbstractAttendanceRepository",
        "app.attendance.repository:SqlAttendanceRepository",
        # app/auth: Auth Sessions
        "app.auth.auth_session_repository:AbstractAuthSessionRepository",
        "app.auth.auth_session_repository:SqlAuthSessionRepository",
        # app/auth: Invites
        "app.auth.invite_repository:AbstractInviteRepository",
        "app.auth.invite_repository:SqlInviteRepository",
        # app/auth: passkeys
        "app.auth.passkey_repository:AbstractPasskeyRepository",
        "app.auth.passkey_repository:SqlPasskeyRepository",
        # app/auth: recovery codes
        "app.auth.recovery_repository:AbstractRecoveryRepository",
        "app.auth.recovery_repository:SqlRecoveryRepository",
        # app/auth: admin recovery tokens
        "app.auth.recovery_repository:AbstractAdminTokenRepository",
        "app.auth.recovery_repository:SqlAdminTokenRepository",
        # app/federations
        "app.federations.repository:AbstractFederationRepository",
        "app.federations.repository:SqlFederationRepository",
        # app/grades
        "app.grades.repository:AbstractGradeRepository",
        "app.grades.repository:SqlGradeRepository",
        # app/members
        "app.members.repository:AbstractMemberRepository",
        "app.members.repository:SqlMemberRepository",
        # app/sessions: Session Types
        "app.sessions.repository:AbstractSessionTypeRepository",
        "app.sessions.repository:SqlSessionTypeRepository",
        # app/sessions: Session Templates
        "app.sessions.repository:AbstractSessionTemplateRepository",
        "app.sessions.repository:SqlSessionTemplateRepository",
        # app/sessions: Sessions
        "app.sessions.repository:AbstractSessionInstanceRepository",
        "app.sessions.repository:SqlSessionInstanceRepository",
    }
)


def _is_untyped_dict(annotation: ast.expr | None) -> bool:
    """Whether a return annotation holds a dict of `Any`, at any depth."""
    if annotation is None:
        return False
    return any(
        isinstance(node, ast.Subscript)
        and ast.unparse(node.value) in {"dict", "Mapping"}
        and isinstance(node.slice, ast.Tuple)
        and ast.unparse(node.slice.elts[-1]) in {"Any", "object"}
        for node in ast.walk(annotation)
    )


def _methods_returning_dicts() -> dict[str, list[str]]:
    """The offending methods of each repository class, keyed as in UNCONVERTED."""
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
    offenders = {
        name: methods
        for name, methods in _methods_returning_dicts().items()
        if name not in UNCONVERTED
    }
    assert not offenders, (
        f"These repository methods return dict[str, Any]: {offenders}. Return a "
        'record model instead; see "Repositories" in CODING_STANDARDS.md. Do not '
        "add to UNCONVERTED."
    )


def test_unconverted_list_has_no_stale_entries() -> None:
    stale = sorted(UNCONVERTED - _methods_returning_dicts().keys())
    assert not stale, f"Converted or gone, so delete from UNCONVERTED: {stale}"


@pytest.mark.parametrize(
    ("annotation", "untyped"),
    [
        ("dict[str, Any]", True),
        ("dict[str, Any] | None", True),
        ("builtins.list[dict[str, Any]]", True),
        ("dict[str, dict[str, Any]]", True),
        ("MemberFederationRecord | None", False),
        ("dict[str, MemberFederationRecord]", False),
        ("dict[str, int]", False),
        ("None", False),
    ],
)
def test_detects_an_untyped_dict_at_any_depth(annotation: str, untyped: bool) -> None:
    assert _is_untyped_dict(ast.parse(annotation, mode="eval").body) is untyped
