from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, EmailStr, Field, SecretStr
from sqlalchemy.orm import Session

from backend.api.dependencies import RequireAdmin
from backend.core.database import get_db
from backend.core.rate_limit import rate_limit
from backend.models.db import User, UserRole
from backend.models.schemas import UserRead
from backend.services.auth_service import register_user

AccountRole = Literal["educator", "student"]
router = APIRouter(prefix="/admin/accounts", tags=["admin"], dependencies=[RequireAdmin])
DbDep = Annotated[Session, Depends(get_db)]


class AccountCreate(BaseModel):
    role: AccountRole
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=255, pattern=r"\S")
    password: SecretStr


@router.get("", response_model=list[UserRead])
def list_accounts(
    db: DbDep, response: Response, role: AccountRole,
    offset: int = Query(0, ge=0),
):
    response.headers["Cache-Control"] = "no-store"
    return db.query(User).filter(User.role == UserRole(role)).order_by(
        User.full_name, User.id,
    ).offset(offset).limit(51).all()


@router.post("", response_model=UserRead, status_code=201, dependencies=[
    Depends(rate_limit("admin-create-account", max_requests=20, window_seconds=60)),
])
def create_account(payload: AccountCreate, db: DbDep, response: Response):
    response.headers["Cache-Control"] = "no-store"
    password = payload.password.get_secret_value()
    if not 8 <= len(password) <= 72:
        raise HTTPException(status_code=422, detail="Use a password between 8 and 72 characters.")
    return register_user(
        db, payload.email, password, payload.full_name.strip(),
        role=UserRole(payload.role),
    )
