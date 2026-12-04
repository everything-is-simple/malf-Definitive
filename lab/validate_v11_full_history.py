#!/usr/bin/env python3
"""Step 14 R1（2026-12-02）：补校验器后，对全历史 v1.1 产物做一遍逐条重校验。

只读：不改 JSONL / metadata；结果写 <output_dir>/step14_revalidation.json。
用法：python lab/validate_v11_full_history.py data/processed/o7_v11_full_history_20261201
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from malf.service import validate_wave_position, WAVE_POSITION_KEYS  # noqa: E402

CHECKPOINTS = (1_000_000, 2_000_000, 5_000_000, 10_000_000, 36_000_000)


def main():
    run_dir = Path(sys.argv[1])
    jsonl = run_dir / "wave_positions.jsonl"
    meta = json.loads((run_dir / "run_metadata.json").read_text(encoding="utf-8"))
    # 抽查点：记录 JSON 文本，供"旧校验器放行 / 新校验器拦截"的差分对照
    checkpoints = {}
    t0 = time.time()
    total = bad = 0
    errors = {}
    with open(jsonl, encoding="utf-8") as f:
        for line in f:
            n = total + 1
            if n in CHECKPOINTS:
                checkpoints[n] = line
            total = n
            try:
                validate_wave_position(json.loads(line))
            except ValueError as exc:
                bad += 1
                key = str(exc)
                errors[key] = errors.get(key, 0) + 1
                if errors[key] <= 3:
                    print("BAD line %d: %s" % (n, line[:300]), file=sys.stderr)
    out = dict(
        run_id=meta["run_id"], schema_version=meta["schema_version"],
        service_version=meta["service_version"],
        validator="malf/service.py validate_wave_position (%d keys)" % len(WAVE_POSITION_KEYS),
        lines=total, metadata_record_count=meta["record_count"],
        count_match=total == meta["record_count"],
        violations=bad, violation_kinds=errors,
        seconds=round(time.time() - t0, 1),
        passed=bad == 0 and total == meta["record_count"],
    )
    (run_dir / "step14_revalidation.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
