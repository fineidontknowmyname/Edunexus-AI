from datetime import datetime, timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.core.config import get_settings
from backend.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from backend.core.time_utils import capture_client_timezone
from backend.models.db import RefreshToken, User, UserRole

settings = get_settings()


def register_user(
    db: Session,
    email: str,
    password: str,
    full_name: str,
    *,
    role: UserRole = UserRole.student,
) -> dict:

    existing = db.query(User).filter(User.email == email.lower()).first()
    if existing:
        print(f"[AUTH ERROR] Register rejected — email already registered")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="An account with that email already exists.",
        )

    hashed = hash_password(password)

    user = User(
        email=email.lower(),
        hashed_password=hashed,
        full_name=full_name,
        role=role,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="An account with that email already exists.") from None
    db.refresh(user)

    print(f"[AUTH SUCCESS] Registered user {user.id} (role={user.role.value})")

    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role.value,
        "is_active": user.is_active,
        "created_at": user.created_at.isoformat(),
    }


def _create_refresh_token(db: Session, user_id: UUID) -> tuple[str, UUID]:
    raw = generate_refresh_token()
    session_id = uuid4()
    db.add(
        RefreshToken(
            id=session_id,
            token_hash=hash_refresh_token(raw),
            expires_at=datetime.utcnow() + timedelta(days=settings.refresh_token_expire_days),
            user_id=user_id,
        )
    )
    return raw, session_id


def _revoke_all_for_user(db: Session, user_id: UUID) -> None:
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None)
    ).update({RefreshToken.revoked_at: datetime.utcnow()})


def login_user(db: Session, email: str, password: str, client_timezone: str | None = None) -> dict:

    user: User | None = db.query(User).filter(User.email == email.lower()).with_for_update().first()

    if user is None or not verify_password(password, user.hashed_password):
        print(f"[AUTH ERROR] Login rejected — invalid credentials")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active:
        print(f"[AUTH ERROR] Login rejected — account deactivated: user_id={user.id}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is deactivated. Contact support.",
        )

    if client_timezone:
        capture_client_timezone(user, client_timezone)

    access_token, refresh_token = issue_session(db, user)
    print(f"[AUTH SUCCESS] Login OK for user {user.id} (role={user.role.value})")

    return {
        "user": user,
        "access_token": access_token,
        "refresh_token": refresh_token,
    }


def rotate_refresh_token(db: Session, raw_token: str) -> tuple[User, str, str]:
    token_hash = hash_refresh_token(raw_token)
    owner = db.query(RefreshToken.user_id).filter(RefreshToken.token_hash == token_hash).first()
    if owner is None:
        raise HTTPException(status_code=401, detail="Invalid or expired session.")
    user = db.get(User, owner.user_id, with_for_update=True)
    row: RefreshToken | None = (
        db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).with_for_update().first()
    )

    if row is None or row.expires_at < datetime.utcnow():
        db.rollback()
        print("[AUTH ERROR] Refresh rejected — token missing or expired")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session.")

    if row.revoked_at is not None:
        print(f"[AUTH ERROR] Refresh token reuse detected for user {row.user_id} — revoking all sessions")
        _revoke_all_for_user(db, row.user_id)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session invalidated, please log in again.",
        )

    if user is None or not user.is_active:
        db.rollback()
        print(f"[AUTH ERROR] Refresh rejected — user {row.user_id} not found or inactive")
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session.")

    row.revoked_at = datetime.utcnow()
    new_access, new_raw = issue_session(db, user)
    print(f"[AUTH SUCCESS] Refresh OK for user {user.id}")
    return user, new_access, new_raw


def revoke_refresh_token(db: Session, raw_token: str) -> None:
    token_hash = hash_refresh_token(raw_token)
    row: RefreshToken | None = (
        db.query(RefreshToken).filter(RefreshToken.token_hash == token_hash).with_for_update().first()
    )
    if row is not None and row.revoked_at is None:
        row.revoked_at = datetime.utcnow()
        db.commit()
        print(f"[AUTH] Refresh token revoked for user {row.user_id} (logout)")


def update_profile(db: Session, user: User, full_name: str) -> User:
    print(f"[AUTH] Profile update: user={user.id}")
    user.full_name = full_name
    db.commit()
    db.refresh(user)
    print(f"[AUTH SUCCESS] Profile updated for user {user.id}")
    return user


def change_password(db: Session, user: User, current_password: str, new_password: str) -> tuple[str, str]:
    print(f"[AUTH] Change-password attempt: user={user.id}")
    user = db.get(User, user.id, populate_existing=True, with_for_update=True)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="User not found or deactivated.")

    if not verify_password(current_password, user.hashed_password):
        print(f"[AUTH ERROR] Change-password rejected — current password incorrect: user={user.id}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    user.hashed_password = hash_password(new_password)
    _revoke_all_for_user(db, user.id)
    return issue_session(db, user)


def issue_session(db: Session, user: User) -> tuple[str, str]:
    refresh_token, session_id = _create_refresh_token(db, user.id)
    access_token = create_access_token(user_id=user.id, role=user.role.value, session_id=session_id)
    db.commit()
    return access_token, refresh_token


def get_user_by_id(db: Session, user_id: UUID) -> User:
    user = db.get(User, user_id)
    if user is None:
        print(f"[AUTH ERROR] get_user_by_id — user not found: {user_id}")
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )
    return user
