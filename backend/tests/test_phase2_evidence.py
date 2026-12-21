import asyncio
import hashlib
import io
import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZipFile

import pytest
import httpx
from fastapi import BackgroundTasks, HTTPException

from backend.api import quizzes
from backend.llm.base import reported_tokens
from backend.llm.model_pool import ModelCapacityError, ModelPool
from backend.models.db import QuestionDifficulty, Quiz, QuizQuestion, ReviewStatus
from backend.models.schemas import QuizAttemptCreate
from backend.services import cache_service, quiz_service, source_archive, verification_service


def test_scan_archive_preserves_order_and_original_bytes():
    originals = [("scan.png", "image/png", b"first"), ("scan.png", "image/png", b"second")]
    archive_bytes = source_archive.pack_scan(originals)
    with ZipFile(io.BytesIO(archive_bytes)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert [page["page"] for page in manifest] == [1, 2]
        assert manifest[0]["path"] != manifest[1]["path"]
        for page, (filename, mime_type, original) in zip(manifest, originals):
            assert page["filename"] == filename
            assert page["mime_type"] == mime_type
            assert page["size_bytes"] == len(original)
            assert archive.read(page["path"]) == original
            assert page["sha256"] == hashlib.sha256(original).hexdigest()


def test_grade_uses_snapshot_after_educator_edit():
    quiz = Quiz(id=uuid4(), class_id=uuid4(), title="Original quiz", passing_percentage=70)
    question = QuizQuestion(
        id=uuid4(), question_text="Stored question", options='["one","two"]', correct_answer="two",
        question_type="single_choice", explanation="Original explanation", points=2.0,
        topic="Computing", difficulty=QuestionDifficulty.easy, status=ReviewStatus.approved,
        question_order=1, version=1,
    )
    frozen = quizzes._snapshot_quiz(quiz, [question])
    question.correct_answer = "one"
    question.explanation = "New explanation"
    quiz.passing_percentage = 99
    original = quizzes._scoring_questions(frozen)[0]
    assert quiz_service.evaluate_question_answer(original, "two") == (True, 1.0)
    assert quiz_service.evaluate_question_answer(question, "two") == (False, 0.0)
    assert original.explanation == "Original explanation"
    assert frozen["passing_percentage"] == 70
    assert frozen["assistance"] == "unknown"


def test_expired_controlled_attempt_never_reaches_scoring(monkeypatch):
    actor = SimpleNamespace(id=uuid4())
    quiz = SimpleNamespace(id=uuid4(), status=ReviewStatus.approved)
    attempt = SimpleNamespace(
        student_id=actor.id, quiz_id=quiz.id, completed=False,
        deadline_at=datetime.utcnow() - timedelta(minutes=1),
    )
    monkeypatch.setattr(quizzes.access, "enrolled_quiz", lambda *_: quiz)
    db = SimpleNamespace(
        query=lambda *_: SimpleNamespace(filter=lambda *_: SimpleNamespace(
            with_for_update=lambda: SimpleNamespace(one=lambda: (actor.id,)))),
        refresh=lambda *_, **__: None,
        get=lambda *_, **__: attempt,
    )
    payload = QuizAttemptCreate(attempt_id=uuid4(), answers={"question": "answer"})
    with pytest.raises(HTTPException) as error:
        asyncio.run(quizzes.submit_attempt(str(quiz.id), payload, db, actor, None, BackgroundTasks()))
    assert error.value.status_code == 410


@pytest.mark.parametrize(("raw", "expected"), [
    ('{"status":"supported","evidence":[{"source_index":1,"quote":"relevant evidence"}]}', "supported"),
    ('{"status":"supported","evidence":[{"source_index":1,"quote":"invented evidence"}]}', "unknown"),
    ('{"status":"supported","evidence":[{"source_index":8,"quote":"relevant evidence"}]}', "unknown"),
    ('{"status":"unsupported","evidence":[]}', "unsupported"),
    ("Grounded: Yes", "unknown"),
    (TimeoutError(), "unknown"),
])
def test_grounding_requires_valid_evidence_and_fails_closed(monkeypatch, raw, expected):
    async def generate(prompt, **options):
        assert options["system"] and options["json_object"]
        assert json.loads(prompt)["answer"].endswith("end of full answer")
        if isinstance(raw, Exception):
            raise raw
        return raw

    monkeypatch.setattr(verification_service.model_pool, "get_provider",
                        lambda _: (SimpleNamespace(generate=generate), 0))
    answer = "a" * 2500 + "end of full answer"
    assert asyncio.run(verification_service.verify("Question", answer, ["relevant evidence"])) == expected


def test_verified_cache_is_specific_to_request_sources_and_policy():
    sources = {"chunk": ("doc", 1, "hash", "chunk hash")}
    key = cache_service.evidence_key("Question", "Instructions", sources, "tutor")
    assert key != cache_service.evidence_key("Different question", "Instructions", sources, "tutor")
    assert key != cache_service.evidence_key("Question", "Changed instructions", sources, "tutor")
    assert key != cache_service.evidence_key("Question", "Instructions", {}, "tutor")
    assert key != cache_service.evidence_key("Question", "Instructions", sources, "complex_tutor")


def test_capacity_is_reserved_and_reconciled_with_provider_usage():
    pool = ModelPool()
    pool.max_concurrent = 1
    with pool.reserve(0, "tutor", "Question", "", 8):
        with pytest.raises(ModelCapacityError):
            with pool.reserve(0, "tutor", "Second question", "", 8):
                pytest.fail("Concurrent request exceeded the configured limit.")
        reported_tokens.set(7)
    assert pool.in_flight == 0
    assert pool.reserved[0] == 0
    assert pool.usage[0] == 7
    with pytest.raises(ModelCapacityError, match="5 seconds"):
        with pool.reserve(0, "tutor", "Question", "", 8):
            raise TimeoutError()
    assert pool.in_flight == 0 and pool.reserved[0] == 0


def test_provider_rate_limit_falls_back_without_charging_rejected_request():
    pool = ModelPool()
    pool.wait_seconds = 0
    calls = []

    class Provider:
        def __init__(self, limited):
            self.limited = limited

        async def generate(self, *_args, **_kwargs):
            calls.append(self.limited)
            if self.limited:
                request = httpx.Request("POST", "https://example.invalid")
                response = httpx.Response(429, headers={"Retry-After": "56"}, request=request)
                response.raise_for_status()
            reported_tokens.set(12)
            return "answer"

    pool.providers = [Provider(True), Provider(False)]
    pool.limits = [8000, 8000]
    pool.usage = [0, 0]
    pool.reserved = [0, 0]
    pool.blocked_until = [0.0, 0.0]
    pool.history = [pool.history[0], type(pool.history[0])()]
    provider, _ = pool.get_provider("assessment_draft")
    assert asyncio.run(provider.generate("Question", 100)) == "answer"
    assert calls == [True, False]
    assert provider.last_model_index == 1
    assert pool.usage == [0, 12]
    assert pool.pending == pool.in_flight == 0


def test_capacity_wait_resumes_when_concurrency_slot_opens():
    pool = ModelPool()
    pool.max_concurrent = 1
    pool.wait_seconds = 1
    pool.providers[0] = SimpleNamespace(generate=_answer)

    async def run():
        provider, _ = pool.get_provider()
        with pool.reserve(0, "tutor", "Held", "", 8):
            next_task = asyncio.create_task(provider.generate("Question", 8))
            await asyncio.sleep(0.02)
            assert not next_task.done()
        assert await next_task == "answer"
        assert pool.pending == pool.in_flight == 0

    asyncio.run(run())


async def _answer(*_args, **_kwargs):
    return "answer"


@pytest.mark.parametrize("emitted", [False, True])
def test_stream_retries_only_before_first_token(emitted):
    pool = ModelPool()
    pool.wait_seconds = 0

    async def flakey(*_args, **_kwargs):
        if emitted:
            yield "original"
        raise TimeoutError()

    async def fallback(*_args, **_kwargs):
        yield "fallback"

    pool.providers = [SimpleNamespace(stream=flakey), SimpleNamespace(stream=fallback)]
    pool.limits = [None, None]
    pool.usage = [0, 0]
    pool.reserved = [0, 0]
    pool.blocked_until = [0.0, 0.0]
    pool.history = [pool.history[0], type(pool.history[0])()]

    async def run():
        provider, _ = pool.get_provider()
        stream = provider.stream("Question", 30)
        if emitted:
            assert await anext(stream) == "original"
            with pytest.raises(ModelCapacityError):
                await anext(stream)
        else:
            assert [token async for token in stream] == ["fallback"]
        assert pool.pending == pool.in_flight == 0

    asyncio.run(run())
