# Phase 5 pilot and model evaluation

## Readiness and cohort

Complete the release gate before enrollment. Rehearse the learner and educator journeys with synthetic accounts on phone and desktop, including keyboard navigation, reconnection, practice recovery and review. Record the failing step, device and resolution. Confirm the migration, production-like restore, staging capacity, privacy workflow and protected assessments before inviting learners.

Before enrollment, record the subject, dates, invited and planned cohort sizes, teacher capacity, participation and consent process, retention window and abort criteria. Assign an owner for staging, a facilitator, and a reviewer who does not know each learner’s assigned arm where feasible. Keep consent and any ID mapping separately from analysis files. Use opaque IDs and record a row for every enrolled participant, including those who miss every assessment.

## Learning comparison

| Step | Evidence |
|---|---|
| Baseline | Independently scored work on prerequisite concepts before assignment. |
| Assignment | If comparing arms, randomly assign within baseline bands. Keep materials, allotted time and assessment conditions comparable. Adaptive uses the current routing rules. Baseline uses a fixed syllabus order without adaptive recommendations. |
| Transfer | Use a reviewed, unseen question family on the same objectives immediately after the learning period. Score with the same rubric. |
| Retention | Use a second unseen form seven days later. Declare the permitted time window and assistance rules before recruitment. |

Keep assessment forms and scoring keys outside tutor uploads, question generation, practice and learner-accessible resources. Check for near duplicates across forms. Have reviewers assess comparable difficulty and record disagreements before the pilot. Record assistance and protocol deviations separately, and apply the prespecified eligibility rule to independently scored outcomes. Record unavailable outcomes as null and preserve the original assignment. Track usability, participation, review time and cost separately. The script shows observed and missing counts, raw means and paired changes. For an effectiveness study, predefine the baseline-adjusted comparison, uncertainty intervals, target sample size and attrition sensitivity analysis before enrollment. Use the script's output for feasibility reporting.

## Model comparison

Freeze the prompt, retrieval scope, generation budget and reviewer rubric. Compare the current model configuration with any candidate on the same held-out case IDs and question families. Keep failures and timeouts in the data. Review source grounding, scope, instructional quality and refusals without seeing the model identity where feasible. Record wall-clock latency and cost per run, including retries. For a local option also record hardware, sustained concurrency, privacy constraints, energy and operating cost. Decide acceptance limits before seeing results.

Keep the existing generator until comparable measurements justify another choice. Consider training only for a documented bottleneck, with consented and labeled data, a held-out evaluation by learner and item family, and a maintenance owner.

## Produce the result summary

From the repository root, run `python -m backend.scripts.score_pilot pilot <private-results.json>` or `python -m backend.scripts.score_pilot models <private-results.json>`. Use one JSON array per run.

| Input | Fields |
|---|---|
| Pilot | `participant` is an opaque ID, `arm` is `adaptive` or `baseline`, and `baseline`, `transfer` and `retention` are fractions from 0 to 1, or null when missing. |
| Models | `case`, `model`, `status` (`pass`, `fail` or `error`), `latency_ms` and `cost_usd`. Use null for unmeasured latency or cost and include failed runs. |

Run paired model comparisons only when settings and held-out case IDs can be reproduced. Retain the private inputs outside version control. Review aggregated output for small groups before sharing. Publish dates, denominators, missingness, deviations and limitations alongside results.
