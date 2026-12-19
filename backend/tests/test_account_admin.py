from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from backend.core.database import get_db
from backend.core.security import create_access_token, verify_password
from backend.main import app
from backend.models.db import User, UserRole


def test_admin_creates_and_lists_accounts_by_role():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    User.__table__.create(engine)

    def isolated_db():
        with Session(engine) as db:
            yield db

    with Session(engine) as db:
        admin = User(email="admin@example.com", full_name="Admin", hashed_password="unused", role=UserRole.admin)
        db.add(admin)
        db.commit()
        admin_headers = {"Authorization": f"Bearer {create_access_token(admin.id, admin.role)}"}

    app.dependency_overrides[get_db] = isolated_db
    try:
        client = TestClient(app)
        path = "/api/v1/admin/accounts"
        assert client.get(path, params={"role": "student"}).status_code == 401
        password = "test-account-password"
        for role in ("educator", "student"):
            response = client.post(path, headers=admin_headers, json={
                "role": role, "email": f"{role}@example.com", "full_name": role, "password": password,
            })
            assert response.status_code == 201
            assert response.json()["role"] == role
            assert "password" not in response.text

        for role in ("educator", "student"):
            response = client.get(path, params={"role": role}, headers=admin_headers)
            assert response.status_code == 200
            assert [account["email"] for account in response.json()] == [f"{role}@example.com"]

        with Session(engine) as db:
            student = db.scalar(select(User).where(User.email == "student@example.com"))
            assert student.hashed_password != password
            assert verify_password(password, student.hashed_password)
            student_headers = {"Authorization": f"Bearer {create_access_token(student.id, student.role)}"}

        assert client.get(path, params={"role": "student"}, headers=student_headers).status_code == 403
        assert client.post(path, headers=student_headers, json={
            "role": "educator", "email": "another@example.com", "full_name": "Teacher", "password": password,
        }).status_code == 403
        rejected = client.post(path, headers=admin_headers, json={
            "role": "student", "email": "another@example.com", "full_name": "Student", "password": "abc123",
        })
        assert rejected.status_code == 422
        assert "abc123" not in rejected.text
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
