"""Assign a privileged role after an operator verifies the account and approval."""

import argparse
from datetime import datetime, timezone
from uuid import UUID

from backend.core.database import SessionLocal
from backend.models.db import RefreshToken, User, UserRole


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("user_id", type=UUID, help="Approved account ID")
    parser.add_argument("role", choices=(UserRole.educator.value, UserRole.admin.value))
    args = parser.parse_args()

    with SessionLocal.begin() as db:
        user = db.get(User, args.user_id, with_for_update=True)
        if user is None or not user.is_active or user.role != UserRole.student:
            parser.error("The account must be an active student.")
        user.role = UserRole(args.role)
        db.query(RefreshToken).filter(
            RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None)
        ).update({RefreshToken.revoked_at: datetime.now(timezone.utc).replace(tzinfo=None)})
    print(f"Assigned {args.role} to approved account {args.user_id}.")


if __name__ == "__main__":
    main()
