---
description: Use when researching, extending, validating, or documenting MALF rules, data, outputs, or A-share observations in this repository; follow the 19-step lifecycle and keep personal trading-system work separate.
---

# MALF Research

1. Read `docs/00-流程/00-固定工作流与证据链规范.md`, then the current authority at `docs/05-权威/MALF增强版v3.1A股权威定义-2026-12-03.md` and relevant materials under `docs/01-来源/` through `docs/07-证据/`.
2. Treat the signed v3.1+C27 authority as the sole rule source. Do not turn an observation, candidate, or personal trading objective into a MALF rule.
3. For a research task, use the 19-step lifecycle. Mark inapplicable steps `NA` with a reason; retain real implementation, test, and validation work. A small code-only change within existing rules uses the engineering path in the workflow specification.
4. Keep evidence levels E1-E4 explicit. Do not claim a source was fully searched when only excerpts or keyword searches were reviewed. Record commands, data version, sample universe, denominator, as-of time, run path, and tolerances for numerical claims.
5. Freeze definitions, data boundaries, test cases, validation samples, and acceptance thresholds before measuring. Distinguish contemporaneously knowable readings from hindsight statistics; never use future data in a real-time reading.
6. Report structural facts and limits only. Do not infer trades, positions, probabilities, or returns from MALF readings.
7. Keep the user's personal quantitative-system goal separate from MALF. Do not assume any specific trading school, pattern, or strategy unless the user starts and selects it as a separate project.
8. Before changing authority, engine, outputs, or validation contracts, identify the affected workflow gates and obtain explicit user approval for rule changes. Update callers, tests, evidence indexes, and execution records together.
9. Leave `docs/archive/` read-only. Keep raw data immutable. Put generated runs under `data/processed/<run-name>/` with logs and reproducible commands.
10. Do not edit generated print/reading artifacts by hand. Rebuild them using the scripts in `lab/` after an authorized authority-document change; report missing local prerequisites instead of silently skipping a derived artifact.
