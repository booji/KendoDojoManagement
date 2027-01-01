"""Updating and erasing a Member, over in-memory repositories (#711).

The rules: who may be barred from signing in, what barring ends, and who may
be erased. What erasure removes is up to PostgreSQL, so `test_erasure.py`
covers that.
"""

from __future__ import annotations

import pytest

from app.auth.auth_sessions import resolve_auth_session
from app.auth.schemas import AccountClaims
from app.members.lifecycle import (
    ErasureRefused,
    LastAdmin,
    MemberLifecycle,
    MemberNotFound,
)
from tests.fake_repositories import (
    InMemoryAccountRepository,
    InMemoryAdminDirectory,
    InMemoryAuthSessionRepository,
    InMemoryGradeRepository,
    InMemoryInviteRepository,
    InMemoryMemberFederationRepository,
    InMemoryMemberRepository,
)

_BARRED = pytest.mark.parametrize("status", ["archived", "suspended"])


@pytest.fixture()
def members() -> InMemoryMemberRepository:
    return InMemoryMemberRepository()


@pytest.fixture()
def admins(members) -> InMemoryAdminDirectory:
    return InMemoryAdminDirectory(members)


@pytest.fixture()
def auth_sessions() -> InMemoryAuthSessionRepository:
    return InMemoryAuthSessionRepository()


@pytest.fixture()
def lifecycle(members, admins, auth_sessions) -> MemberLifecycle:
    return MemberLifecycle(
        members=members,
        admins=admins,
        auth_sessions=auth_sessions,
        accounts=InMemoryAccountRepository(),
        invites=InMemoryInviteRepository(),
        grades=InMemoryGradeRepository(),
        federations=InMemoryMemberFederationRepository(),
    )


@_BARRED
async def test_the_last_admin_cannot_be_barred(
    lifecycle, members, admins, status
) -> None:
    admin = members.seed(user_id="only-admin")
    admins.appoint("only-admin")

    with pytest.raises(LastAdmin, match="Cannot archive or suspend the last admin"):
        await lifecycle.update(admin.id, {"membership_status": status})

    assert await members.get(admin.id) == admin


@_BARRED
async def test_an_admin_already_barred_does_not_count_as_another(
    lifecycle, members, admins, status
) -> None:
    admin = members.seed(user_id="only-admin")
    members.seed(user_id="barred-admin", membership_status="suspended")
    admins.appoint("only-admin", "barred-admin")

    with pytest.raises(LastAdmin):
        await lifecycle.update(admin.id, {"membership_status": status})


@_BARRED
async def test_an_admin_can_be_barred_while_another_may_sign_in(
    lifecycle, members, admins, status
) -> None:
    admin = members.seed(user_id="first-admin")
    members.seed(user_id="second-admin")
    admins.appoint("first-admin", "second-admin")

    updated = await lifecycle.update(admin.id, {"membership_status": status})

    assert updated.member.membership_status == status


async def test_the_last_admin_can_be_deactivated(lifecycle, members, admins) -> None:
    """An inactive Member may still sign in."""
    admin = members.seed(user_id="only-admin")
    admins.appoint("only-admin")

    updated = await lifecycle.update(admin.id, {"membership_status": "inactive"})

    assert updated.member.membership_status == "inactive"


@pytest.mark.parametrize(
    ("changes", "still_signed_in"),
    [
        ({"membership_status": "archived"}, False),
        ({"membership_status": "suspended"}, False),
        ({"membership_status": "inactive"}, True),
        ({"surname": "Sato"}, True),
    ],
)
async def test_only_barring_ends_the_members_auth_sessions(
    lifecycle, members, auth_sessions, changes, still_signed_in
) -> None:
    """The rows go: a refusal alone would lapse on reinstatement (#484)."""
    member = members.seed(user_id="account-1")
    cookies = {
        account: auth_sessions.sign_in(
            AccountClaims(sub=account, email=f"{account}@dojo.test", role="member")
        )
        for account in ("account-1", "someone-else")
    }

    await lifecycle.update(member.id, changes)

    signed_in = {
        account
        for account, cookie in cookies.items()
        if await resolve_auth_session(auth_sessions, cookie)
    }
    assert ("account-1" in signed_in) is still_signed_in
    assert "someone-else" in signed_in


async def test_an_update_names_only_the_fields_that_changed(lifecycle, members) -> None:
    member = members.seed(first_name="Ai", surname="Mori")

    updated = await lifecycle.update(member.id, {"first_name": "Ai", "surname": "Sato"})

    assert updated.changed_fields == ["surname"]
    assert updated.member == await members.get(member.id)


async def test_an_unknown_member_is_neither_updated_nor_erased(lifecycle) -> None:
    with pytest.raises(MemberNotFound):
        await lifecycle.update("nobody", {"surname": "Sato"})
    with pytest.raises(MemberNotFound):
        await lifecycle.erase("nobody", actor_id="admin")


@pytest.mark.parametrize("status", ["active", "inactive", "suspended"])
async def test_only_an_archived_member_can_be_erased(
    lifecycle, members, status
) -> None:
    member = members.seed(membership_status=status)

    with pytest.raises(ErasureRefused, match="Member must be archived before erasure"):
        await lifecycle.erase(member.id, actor_id="admin")

    assert await members.get(member.id) == member


async def test_nobody_can_erase_themselves(lifecycle, members) -> None:
    member = members.seed(membership_status="archived", user_id="admin")

    with pytest.raises(ErasureRefused, match="You cannot erase yourself"):
        await lifecycle.erase(member.id, actor_id="admin")

    assert await members.get(member.id) == member


async def test_erasing_a_member_with_no_account(lifecycle, members) -> None:
    """Most Members never sign in (ADR-0006)."""
    member = members.seed(membership_status="archived", email="ai@dojo.test")

    erased = await lifecycle.erase(member.id, actor_id="admin")

    assert (erased.first_name, erased.surname, erased.email) == (
        "Deleted",
        "member",
        None,
    )
    assert erased.anonymised_by == "admin"
