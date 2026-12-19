"""Aggregate de-identified pilot data without using providers or production storage."""

import argparse
import json
import math
from pathlib import Path
from statistics import mean


def _mean(values):
    return round(mean(values), 4) if values else None


def _score(value):
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError("Scores must be finite fractions between 0 and 1, or null.")
    return value


def summarize_pilot(rows: list[dict]) -> dict:
    groups = {}
    seen = set()
    stages = ("baseline", "transfer", "retention")
    required = {"participant", "arm", *stages}
    for row in rows:
        if not isinstance(row, dict) or set(row) != required:
            raise ValueError("Each pilot row must contain only participant, arm, baseline, transfer and retention.")
        participant = row["participant"]
        if not isinstance(participant, str) or not participant.strip() or participant in seen:
            raise ValueError("Use one unique opaque participant ID per enrolled learner.")
        if row["arm"] not in ("adaptive", "baseline"):
            raise ValueError("Arm must be adaptive or baseline.")
        seen.add(participant)
        groups.setdefault(row["arm"], []).append({stage: _score(row[stage]) for stage in stages})

    results = {}
    for arm, members in sorted(groups.items()):
        results[arm] = {"enrolled": len(members), "outcomes": {}}
        for stage in stages:
            scores = [row[stage] for row in members if row[stage] is not None]
            results[arm]["outcomes"][stage] = {
                "observed": len(scores), "missing": len(members) - len(scores), "mean": _mean(scores),
            }
        for stage in ("transfer", "retention"):
            paired = [
                row[stage] - row["baseline"] for row in members
                if row[stage] is not None and row["baseline"] is not None
            ]
            results[arm][f"{stage}_from_baseline"] = {"paired": len(paired), "mean_change": _mean(paired)}
    return {"interpretation": "Descriptive feasibility results only", "arms": results}


def summarize_models(rows: list[dict]) -> dict:
    groups = {}
    seen = set()
    required = {"case", "model", "status", "latency_ms", "cost_usd"}
    for row in rows:
        if not isinstance(row, dict) or set(row) != required:
            raise ValueError("Each model row must contain only case, model, status, latency_ms and cost_usd.")
        case, model = row["case"], row["model"]
        if not all(isinstance(value, str) and value.strip() for value in (case, model)):
            raise ValueError("Case and model must be non-empty strings.")
        if (case, model) in seen or row["status"] not in ("pass", "fail", "error"):
            raise ValueError("Use one pass, fail or error per case and model.")
        for field in ("latency_ms", "cost_usd"):
            value = row[field]
            if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < 0):
                raise ValueError(f"{field} must be nonnegative and finite, or null.")
        seen.add((case, model))
        groups.setdefault(model, {})[case] = row

    matched = set.intersection(*(set(cases) for cases in groups.values())) if groups else set()
    results = {}
    for model, cases in sorted(groups.items()):
        comparable = [cases[case] for case in sorted(matched)]
        times = sorted(row["latency_ms"] for row in comparable if row["latency_ms"] is not None)
        costs = [row["cost_usd"] for row in comparable if row["cost_usd"] is not None]
        results[model] = {
            "unmatched_cases": len(cases) - len(matched),
            "passed": sum(row["status"] == "pass" for row in comparable),
            "failed": sum(row["status"] == "fail" for row in comparable),
            "errors": sum(row["status"] == "error" for row in comparable),
            "latency_samples": len(times),
            "p95_latency_ms": times[math.ceil(len(times) * 0.95) - 1] if times else None,
            "cost_samples": len(costs),
            "total_cost_usd": round(sum(costs), 6) if costs else None,
        }
    return {"matched_cases": len(matched), "models": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("pilot", "models"))
    parser.add_argument("input", type=Path, help="Private JSON array of reviewed results")
    args = parser.parse_args()
    try:
        rows = json.loads(args.input.read_text(encoding="utf-8-sig"))
        if not isinstance(rows, list) or not rows:
            raise ValueError("Input must be a non-empty JSON array.")
        report = summarize_pilot(rows) if args.kind == "pilot" else summarize_models(rows)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
