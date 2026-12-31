"""Existing Invites are linked to the Member who redeemed them (#711).

A redeemed Invite that matches no current Member is deleted: most likely its
Member was erased before erasure covered Invites, and it still names them.
"""

import uuid

import pytest

from tests.migration_support import downgrade, sql, upgrade

_BEFORE = "b8c9d0e1f2a4"
_AFTER = "c3d4e5f6a7b9"


def member(member_id: str, email: str | None) -> str:
    email_sql = f"'{email}'" if email else "NULL"
    return f"""INSERT INTO members (id, email, first_name, surname, join_date,
        membership_status, is_coach, is_first_aider)
        VALUES ('{member_id}', {email_sql}, 'Ai', 'Sato', '2026-01-01', 'active',
                false, false)"""


def invite(email: str, *, redeemed: bool) -> str:
    return f"""INSERT INTO invites (id, email, first_name, surname, token_hash,
        expires_at, redeemed_at, created_at)
        VALUES ('{uuid.uuid4()}', '{email}', 'Ai', 'Sato', '{uuid.uuid4().hex}',
                now(), {"now()" if redeemed else "NULL"}, now())"""


async def _links(url: str) -> dict[str, str | None]:
    """The Member each Invite is linked to, by the Invite's email."""
    rows = await sql(url, "SELECT email, member_id FROM invites")
    return {email: str(m) if m else None for email, m in rows}


# The app stores every email in lowercase, but only `members` has a constraint
# that says so: a mixed-case Invite is still the Member's.
@pytest.mark.parametrize("invited", ["ai@dojo.test", "Ai@dojo.test"])
async def test_upgrade_links_a_redeemed_invite_to_the_member_with_its_email(
    scratch_db, invited
):
    await upgrade(scratch_db, _BEFORE)
    member_id = str(uuid.uuid4())
    await sql(
        scratch_db,
        member(member_id, "ai@dojo.test"),
        invite(invited, redeemed=True),
    )

    await upgrade(scratch_db, _AFTER)

    assert await _links(scratch_db) == {invited: member_id}


async def test_upgrade_deletes_only_redeemed_invites_that_match_no_member(scratch_db):
    await upgrade(scratch_db, _BEFORE)
    ai, erased = str(uuid.uuid4()), str(uuid.uuid4())
    await sql(
        scratch_db,
        member(ai, "ai@dojo.test"),
        member(erased, None),
        invite("ai@dojo.test", redeemed=True),
        invite("erased@dojo.test", redeemed=True),
        invite("not-yet@dojo.test", redeemed=False),
    )

    await upgrade(scratch_db, _AFTER)

    assert await _links(scratch_db) == {"ai@dojo.test": ai, "not-yet@dojo.test": None}


async def test_an_unredeemed_invite_to_a_member_stays_unlinked(scratch_db):
    # Only redemption links: until then erasure finds it by the current email.
    await upgrade(scratch_db, _BEFORE)
    await sql(
        scratch_db,
        member(str(uuid.uuid4()), "ai@dojo.test"),
        invite("ai@dojo.test", redeemed=False),
    )

    await upgrade(scratch_db, _AFTER)

    assert await _links(scratch_db) == {"ai@dojo.test": None}


async def test_downgrade_drops_the_link_and_keeps_the_invites(scratch_db):
    await upgrade(scratch_db, _AFTER)
    await sql(scratch_db, invite("ai@dojo.test", redeemed=False))

    await downgrade(scratch_db, _BEFORE)

    assert await sql(scratch_db, "SELECT email FROM invites") == [("ai@dojo.test",)]
