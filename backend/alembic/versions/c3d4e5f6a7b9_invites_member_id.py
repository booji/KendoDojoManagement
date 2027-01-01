"""link a redeemed Invite to its Member, and delete the ones that have none

Issue #711. An Invite holds the invited person's name and email, but only its
email said whose it was, so erasure left it behind. `invites.member_id` is set
when an Invite is redeemed; erasure deletes the Member's Invites by it, and by
their current email for the ones not redeemed. ON DELETE CASCADE: an Invite
must not outlive its Member.

Invites already redeemed are linked to the Member with the same email. The app
stores both in lowercase, but only `members` has a constraint that says so,
hence the `lower()`.

THIS THEN PERMANENTLY DELETES every redeemed Invite that matched no Member.
Those are what erasures before this fix left behind, and they still name the
person. It also deletes old Invites of current Members whose email an Admin
has changed since, which cannot be told apart from them. That is accepted: a
redeemed Invite grants nothing, and the Member and their Account are untouched.
Unredeemed Invites are kept.

Downgrade drops the column. It cannot restore the deleted Invites.

Revision ID: c3d4e5f6a7b9
Revises: b8c9d0e1f2a4
Create Date: 2026-12-31
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

from alembic import op

revision = "c3d4e5f6a7b9"
down_revision = "b8c9d0e1f2a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("invites", sa.Column("member_id", PG_UUID(as_uuid=False)))
    op.create_foreign_key(
        "fk_invites_member_id",
        "invites",
        "members",
        ["member_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_invites_member_id", "invites", ["member_id"])
    op.execute(
        "UPDATE invites SET member_id = members.id FROM members "
        "WHERE invites.redeemed_at IS NOT NULL "
        "AND members.email = lower(invites.email)"
    )
    op.execute(
        "DELETE FROM invites WHERE redeemed_at IS NOT NULL AND member_id IS NULL"
    )


def downgrade() -> None:
    op.drop_index("ix_invites_member_id", table_name="invites")
    op.drop_constraint("fk_invites_member_id", "invites", type_="foreignkey")
    op.drop_column("invites", "member_id")
