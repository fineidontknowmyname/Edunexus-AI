import pytest

from backend.scripts.score_pilot import summarize_models, summarize_pilot


def test_missing_outcome_remains_visible_and_does_not_count_as_zero():
    rows = [
        dict(participant="p1", arm="adaptive", baseline=0.5, transfer=0.75, retention=None),
        dict(participant="p2", arm="adaptive", baseline=0.9, transfer=None, retention=None),
    ]
    result = summarize_pilot(rows)["arms"]["adaptive"]
    assert result["outcomes"]["transfer"] == {"observed": 1, "missing": 1, "mean": 0.75}
    assert result["transfer_from_baseline"] == {"paired": 1, "mean_change": 0.25}
    assert result["retention_from_baseline"]["mean_change"] is None
    with pytest.raises(ValueError, match="unique"):
        summarize_pilot(rows + [rows[0]])


def test_model_comparison_counts_errors_and_excludes_unmatched_cases():
    rows = [
        dict(case="common", model="current", status="pass", latency_ms=150, cost_usd=0.01),
        dict(case="common", model="candidate", status="error", latency_ms=2000, cost_usd=None),
        dict(case="extra", model="candidate", status="pass", latency_ms=50, cost_usd=0),
    ]
    result = summarize_models(rows)
    assert result["matched_cases"] == 1
    candidate = result["models"]["candidate"]
    assert candidate["unmatched_cases"] == 1
    assert candidate["errors"] == 1 and candidate["passed"] == 0
    assert candidate["p95_latency_ms"] == 2000 and candidate["total_cost_usd"] is None
