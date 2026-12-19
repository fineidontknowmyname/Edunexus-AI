from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend import main
from backend.services import source_archive


def test_readiness_distinguishes_liveness_and_worker_failure(monkeypatch):
    schema_available = True

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, statement):
            if not schema_available and "ingestion_jobs" in str(statement):
                raise RuntimeError("missing ingestion table")

    monkeypatch.setattr(main, "engine", SimpleNamespace(connect=Connection))
    monkeypatch.setattr(main.app.state, "embedding_model", object(), raising=False)
    monkeypatch.setattr(main.settings, "run_ingestion_in_process", True)
    monkeypatch.setattr(main.settings, "llm_provider", "ollama")
    monkeypatch.setattr(main.settings, "environment", "test")
    monkeypatch.setattr(main.ingestion_runner, "worker_running", lambda: False)
    client = TestClient(main.app)
    assert client.get("/api/ping").status_code == 200
    failed = client.get("/api/ready")
    assert failed.status_code == 503
    assert failed.json()["ingestion_worker"] == "unavailable"
    assert len(failed.headers["x-request-id"]) == 32
    monkeypatch.setattr(main.ingestion_runner, "worker_running", lambda: True)
    assert client.get("/api/ready").status_code == 200
    schema_available = False
    failed = client.get("/api/ready")
    assert failed.status_code == 503
    assert failed.json()["schema"] == "unavailable"


def test_scan_archive_worker_preserves_order_and_enforces_total_bytes(tmp_path):
    import pytest

    path = tmp_path / "scan.zip"
    path.write_bytes(source_archive.pack_scan([("b.png", "image/png", b"first"), ("a.png", "image/png", b"second")]))
    assert list(source_archive.read_scan(str(path), 2, 11)) == [("b.png", b"first"), ("a.png", b"second")]
    with pytest.raises(ValueError, match="size"):
        list(source_archive.read_scan(str(path), 2, 10))
