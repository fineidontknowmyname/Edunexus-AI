import os
from io import BytesIO
from zipfile import ZipFile
from datetime import datetime, timedelta
from uuid import uuid4

import bcrypt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from backend.core.cookies import ACCESS_COOKIE
from backend.core.config import get_settings
from backend.core.database import get_db
from backend.core.security import create_access_token, hash_password, verify_password
from backend.main import app
from backend.models.db import (
    Base, Category, Class, Document, DocumentFile, IngestionJob, IngestionJobStatus, LearningObjective, Misconception, PrerequisiteMap,
    Quiz, QuizAttempt, RefreshToken, Subject, SyllabusSubtopic, User, UserRole,
)
from backend.services import ingestion_jobs


def test_new_password_hash_distinguishes_long_unicode_suffixes():
    password = "é" * 40 + "abc"
    hashed = hash_password(password)
    assert verify_password(password, hashed)
    assert not verify_password("é" * 40 + "xyz", hashed)
    legacy = bcrypt.hashpw(b"legacy-password", bcrypt.gensalt(rounds=4)).decode()
    assert verify_password("legacy-password", legacy)
    assert not verify_password(password, legacy)


def test_public_registration_rejects_admin_role():
    response = TestClient(app).post("/api/v1/auth/register", json={
        "full_name": "Phase 1 student", "email": "candidate@example.com",
        "password": "test-password", "role": "admin",
    })
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "role"]


def test_public_registration_checks_educator_code_before_assigning_role(monkeypatch):
    from backend.services import auth_service

    submitted_roles = []

    def register_user(*, db, email, password, full_name, role):
        submitted_roles.append(role)
        return {
            "id": uuid4(), "email": email, "full_name": full_name,
            "role": role, "is_active": True, "created_at": datetime.utcnow(),
        }

    monkeypatch.setattr(auth_service, "register_user", register_user)
    code = "educator-code-for-test-only"
    settings = get_settings()
    payload = {"full_name": "Candidate", "email": "candidate@example.com", "password": "test-password"}
    path = "/api/v1/auth/register"
    client = TestClient(app, client=("198.51.100.5", 50600))

    monkeypatch.setattr(settings, "educator_signup_code", SecretStr(""))
    assert client.post(path, json={**payload, "role": "educator"}, headers={"X-Educator-Signup-Code": code}).status_code == 403
    monkeypatch.setattr(settings, "educator_signup_code", SecretStr(code))
    assert client.post(path, json={**payload, "role": "educator"}).status_code == 403
    assert client.post(path, json={**payload, "role": "educator"}, headers={"X-Educator-Signup-Code": "wrong"}).status_code == 403
    assert client.post(path, json={**payload, "role": "educator"}, headers={"X-Educator-Signup-Code": code}).json()["role"] == "educator"
    assert client.post(path, json=payload).json()["role"] == "student"
    assert submitted_roles == [UserRole.educator, UserRole.student]


@pytest.fixture(scope="module")
def security_engine():
    raw_url = os.environ.get("EDUNEXUS_PHASE1_TEST_DATABASE_URL")
    if not raw_url:
        pytest.skip("Set EDUNEXUS_PHASE1_TEST_DATABASE_URL for isolated PostgreSQL checks.")
    url = make_url(raw_url)
    if url.get_backend_name() != "postgresql" or "test" not in (url.database or ""):
        pytest.fail("Phase 1 checks require a dedicated PostgreSQL test database.")
    schema = f"phase1_{uuid4().hex}"
    admin = create_engine(url)
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    tables = (
        User, RefreshToken, Category, Subject, Class, Document,
        PrerequisiteMap, SyllabusSubtopic, LearningObjective,
        Quiz, QuizAttempt, Misconception, IngestionJob, DocumentFile,
    )
    schema_created = False
    try:
        with admin.begin() as connection:
            connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
        schema_created = True
        Base.metadata.create_all(engine, tables=[model.__table__ for model in tables])
        yield engine
    finally:
        engine.dispose()
        if schema_created:
            with admin.begin() as connection:
                connection.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


@pytest.fixture
def security_client(security_engine):
    def isolated_db():
        with Session(security_engine) as db:
            yield db

    app.dependency_overrides[get_db] = isolated_db
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_session_revocation_after_refresh_password_change_and_logout(security_client):
    api = security_client
    auth = "/api/v1/auth"
    email = f"{uuid4().hex}@example.com"
    initial = "test-password-one"
    assert api.post(f"{auth}/register", json={
        "full_name": "Phase 1 student", "email": email, "password": initial,
    }).json()["role"] == "student"
    assert api.post(f"{auth}/login", json={"email": email, "password": initial}).status_code == 200
    first_access = api.cookies.get(ACCESS_COOKIE)
    headers = {"X-CSRF-Token": api.cookies.get("edunexus_csrf")}
    assert api.post(f"{auth}/refresh", headers=headers).status_code == 200
    other_device = TestClient(app)
    assert other_device.post(f"{auth}/login", json={"email": email, "password": initial}).status_code == 200
    latest = api.cookies.get(ACCESS_COOKIE)
    bearer = TestClient(app)
    assert bearer.get(f"{auth}/me", headers={"Authorization": f"Bearer {first_access}"}).status_code == 401
    assert bearer.get(f"{auth}/me", headers={"Authorization": f"Bearer {latest}"}).status_code == 200
    assert api.patch(f"{auth}/me", headers={"Authorization": f"Bearer {latest}"}, json={
        "full_name": "CSRF check",
    }).status_code == 403
    assert api.patch(f"{auth}/me", headers={
        "X-CSRF-Token": api.cookies.get("edunexus_csrf"), "Origin": "https://outside.example",
    }, json={"full_name": "Origin check"}).status_code == 403
    assert api.post(f"{auth}/change-password", headers={"X-CSRF-Token": api.cookies.get("edunexus_csrf")}, json={
        "current_password": initial, "new_password": "test-password-two",
    }).status_code == 200
    assert other_device.get(f"{auth}/me").status_code == 401
    assert bearer.get(f"{auth}/me", headers={"Authorization": f"Bearer {latest}"}).status_code == 401
    changed_access = api.cookies.get(ACCESS_COOKIE)
    assert api.get(f"{auth}/me").status_code == 200
    assert api.post(f"{auth}/logout", headers={"X-CSRF-Token": api.cookies.get("edunexus_csrf")}).status_code == 200
    assert bearer.get(f"{auth}/me", headers={"Authorization": f"Bearer {changed_access}"}).status_code == 401


def test_curriculum_edits_and_uploads_follow_class_and_subject_ownership(security_client, security_engine):
    with Session(security_engine, expire_on_commit=False) as db:
        owner, outsider = [
            User(email=f"{uuid4().hex}@example.com", full_name="Educator", hashed_password="unused",
                 role=UserRole.educator) for _ in range(2)
        ]
        db.add_all([owner, outsider])
        db.flush()
        category = Category(name="Computing", created_by=owner.id)
        db.add(category)
        db.flush()
        subject = Subject(name="Databases", created_by=owner.id, category_id=category.id)
        db.add(subject)
        db.flush()
        classroom = Class(name="Test class", subject_id=subject.id, subject=subject.name,
                          join_code=uuid4().hex[:10], educator_id=owner.id)
        db.add(classroom)
        db.flush()
        document = Document(title="Syllabus", filename="syllabus.pdf", class_id=classroom.id,
                            subject_id=subject.id, uploaded_by_id=owner.id)
        db.add(document)
        db.flush()
        topic = PrerequisiteMap(topic="Indexes", subject_id=subject.id, source_document_id=document.id)
        db.add(topic)
        db.flush()
        subtopic = SyllabusSubtopic(name="B-trees", topic_id=topic.id, source_document_id=document.id)
        objective = LearningObjective(statement="Explain indexes", topic_id=topic.id,
                                      source_document_id=document.id)
        db.add_all([subtopic, objective])
        db.commit()

    owner_headers = {"Authorization": f"Bearer {create_access_token(owner.id, owner.role.value)}"}
    outsider_headers = {"Authorization": f"Bearer {create_access_token(outsider.id, outsider.role.value)}"}
    base = "/api/v1/documents"
    cases = [
        ("topics", topic.id, {"topic": "Database indexes"}),
        ("subtopics", subtopic.id, {"name": "Balanced trees"}),
        ("objectives", objective.id, {"statement": "Compare index types"}),
    ]
    for item, item_id, update in cases:
        path = f"{base}/curriculum/{item}"
        assert security_client.put(f"{path}/{item_id}", headers=outsider_headers, json=update).status_code == 404
        assert security_client.put(f"{path}/invalid", headers=owner_headers, json=update).status_code == 404
        assert security_client.put(f"{path}/{item_id}", headers=owner_headers, json=update).status_code == 200

    data = {"class_id": str(classroom.id), "subject_id": str(uuid4()), "title": "Notes"}
    for route, field in (("upload", "file"), ("syllabus-upload", "files")):
        response = security_client.post(
            f"{base}/{route}", headers=owner_headers, data=data,
            files={field: ("test.pdf", b"unread document", "application/pdf")},
        )
        assert response.status_code == 400


def test_educator_review_requires_class_ownership_and_keeps_rationale(security_client, security_engine):
    with Session(security_engine, expire_on_commit=False) as db:
        owner, outsider, learner = [
            User(email=f"{uuid4().hex}@example.com", full_name="Test user",
                 hashed_password="unused", role=role)
            for role in (UserRole.educator, UserRole.educator, UserRole.student)
        ]
        db.add_all([owner, outsider, learner])
        db.flush()
        classroom = Class(name="Review class", join_code=uuid4().hex[:10], educator_id=owner.id)
        db.add(classroom)
        db.flush()
        item = Misconception(student_id=learner.id, class_id=classroom.id, topic="Indexes",
                             description="Confuses indexing with sorting")
        db.add(item)
        db.commit()

    owner_headers = {"Authorization": f"Bearer {create_access_token(owner.id, owner.role.value)}"}
    outsider_headers = {"Authorization": f"Bearer {create_access_token(outsider.id, outsider.role.value)}"}
    url = f"/api/v1/insights/class/{classroom.id}/misconception-review"
    assert security_client.get(url, headers=outsider_headers).status_code == 404
    assert security_client.get(url, headers=owner_headers).json()[0]["id"] == str(item.id)
    rationale = {"rationale": "The learner demonstrated the difference in class."}
    assert security_client.post(f"{url}/{item.id}", json=rationale, headers=outsider_headers).status_code == 404
    assert security_client.post(f"{url}/{item.id}", json=rationale, headers=owner_headers).status_code == 200
    assert security_client.get(url, headers=owner_headers).json() == []
    with Session(security_engine) as db:
        reviewed = db.get(Misconception, item.id)
        assert reviewed.reviewed_by_id == owner.id
        assert reviewed.review_note == rationale["rationale"]
        assert reviewed.reviewed_at is not None


def test_expired_ingestion_claim_cannot_publish_after_reassignment(security_engine):
    with Session(security_engine) as db:
        educator = User(email=f"{uuid4().hex}@example.com", full_name="Teacher", hashed_password="unused",
                        role=UserRole.educator)
        db.add(educator)
        db.flush()
        classroom = Class(name="Processing class", join_code=uuid4().hex[:10], educator_id=educator.id)
        db.add(classroom)
        db.flush()
        document = Document(title="Notes", filename="notes.txt", class_id=classroom.id, uploaded_by_id=educator.id)
        db.add(document)
        db.flush()
        job_id = str(ingestion_jobs.enqueue(db, document.id).id)
        db.commit()
        job = ingestion_jobs.claim_next(db)
        old_attempt = job.attempts
        job.claimed_at = datetime.utcnow() - timedelta(seconds=ingestion_jobs.STALE_AFTER_SECONDS + 1)
        db.commit()
        assert ingestion_jobs.sweep_stale(db) == 1
        assert ingestion_jobs.claim_next(db) is None
        job.available_at = datetime.utcnow() - timedelta(seconds=1)
        db.commit()
        replacement = ingestion_jobs.claim_next(db)
        assert replacement.attempts == old_attempt + 1
        with pytest.raises(ingestion_jobs.ClaimLost):
            ingestion_jobs._lock_claim(db, job_id, old_attempt)
        assert ingestion_jobs._lock_claim(db, job_id, replacement.attempts).status == IngestionJobStatus.processing
        replacement.status = IngestionJobStatus.done
        db.commit()


def test_scans_queue_without_ocr_and_retries_reuse_the_archive(security_client, security_engine, monkeypatch):
    from PIL import Image

    def unexpected_ocr(*_args, **_kwargs):
        pytest.fail("OCR ran in the upload handler.")

    monkeypatch.setattr("backend.pipeline.parser._parse_image_page", unexpected_ocr)
    with Session(security_engine, expire_on_commit=False) as db:
        educator = User(email=f"{uuid4().hex}@example.com", full_name="Teacher", hashed_password="unused",
                        role=UserRole.educator)
        db.add(educator)
        db.flush()
        classroom = Class(name="Scan class", join_code=uuid4().hex[:10], educator_id=educator.id)
        db.add(classroom)
        db.commit()
    pages = []
    for color in ("white", "blue"):
        image = BytesIO()
        Image.new("RGB", (200, 200), color).save(image, format="PNG")
        pages.append(image.getvalue())
    headers = {"Authorization": f"Bearer {create_access_token(educator.id, educator.role.value)}"}
    prefix = "/api/v1/documents"
    upload = security_client.post(
        f"{prefix}/syllabus-upload", headers=headers, data={"class_id": str(classroom.id)},
        files=[("files", (f"{n}.png", page, "image/png")) for n, page in enumerate(pages)],
    )
    assert upload.status_code == 202, upload.text
    job_id, document_id = upload.json()["job_id"], upload.json()["document_id"]
    with Session(security_engine) as db:
        job = db.get(IngestionJob, job_id)
        assert job.status == IngestionJobStatus.queued
        job.status = IngestionJobStatus.failed
        db.commit()
    original = security_client.get(f"{prefix}/{document_id}/file", headers=headers)
    assert original.status_code == 200
    with ZipFile(BytesIO(original.content)) as archive:
        assert [archive.read(name) for name in archive.namelist() if name.startswith("pages/")] == pages
    retry_url = f"{prefix}/status/{job_id}/retry"
    restart = security_client.post(retry_url, headers=headers)
    assert restart.status_code == 202
    again = security_client.post(retry_url, headers=headers)
    assert again.json()["job_id"] == restart.json()["job_id"]
