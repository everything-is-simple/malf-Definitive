#!/usr/bin/env python3
"""
Step 13 acceptance verification for v1.1 full history Service JSONL.

T-71 reference: v1.0 had 36,743,068 records (18,371,534 bars × 2 layers),
5,913 symbols, dates 1990-12-19 to 2026-11-27.

v1.1 adds 4 守护点字段 + 双候选逻辑, same record count expected.
Schema: exactly 57 keys per record, extracted from malf.service.WAVE_POSITION_KEYS.
"""
import json
import sys
from pathlib import Path

RUN_DIR = Path("data/processed/o7_v11_full_history_20261201")
METADATA = RUN_DIR / "run_metadata.json"
JSONL = RUN_DIR / "wave_positions.jsonl"

EXPECTED_RECORDS = 36_743_068
EXPECTED_SYMBOLS = 5_913
EXPECTED_FIRST_DATE = "1990-12-19"
EXPECTED_LAST_DATE = "2026-11-27"
EXPECTED_FIRST_SYMBOL = "000001"
EXPECTED_LAST_SYMBOL = "920992.BJ"
EXPECTED_600519_COUNT = 12_104

# v1.1 schema: 57 keys
EXPECTED_SCHEMA_KEYS = frozenset({
    "symbol", "timeframe", "bar_dt", "layer", "wave_id",
    "system_state", "wave_core_state", "direction", "old_wave_id",
    "old_direction", "break_dt",
    "broken_guard_pivot_id", "broken_guard_price",
    "old_final_progress_extreme_pivot_id", "old_final_progress_extreme_price",
    "transition_boundary_high", "transition_boundary_low",
    "active_guard_pivot_id", "active_guard_price",
    "progress_extreme_pivot_id", "progress_extreme_price",
    "candidate_count",
    "up_candidate_guard_pivot_id", "up_candidate_pivot_price",
    "up_candidate_gate_price", "up_candidate_void_count",
    "down_candidate_guard_pivot_id", "down_candidate_pivot_price",
    "down_candidate_gate_price", "down_candidate_void_count",
    "birth_bar_id", "confirmed_wave_id",
    "new_count", "no_new_span", "wave_age", "transition_span",
    "update_rank", "stagnation_rank",
    "birth_type", "consolidation_span", "void_count",
    "hl_count", "phase", "layer_relation", "small_below_big_high",
    "gap_bars", "ambiguous_intraday_event",
    "core_rule_version", "lifespan_rule_version",
    "pivot_detection_rule_version", "core_event_ordering_version",
    "price_compare_policy", "sample_version", "service_version",
    "schema_version", "source_run_id", "run_id",
})


def main():
    checks = {}
    passed = True

    # 1. Metadata checks
    if not METADATA.exists():
        print(f"❌ Metadata file not found: {METADATA}", file=sys.stderr)
        return {"passed": False, "error": "metadata_missing"}

    with open(METADATA, encoding="utf-8") as f:
        meta = json.load(f)

    checks["metadata_record_count"] = meta.get("record_count")
    checks["metadata_symbols"] = meta.get("symbol_count")
    checks["metadata_first_date"] = meta.get("first_bar_dt")
    checks["metadata_last_date"] = meta.get("last_bar_dt")
    checks["metadata_rank_injected"] = meta.get("rank_injected")

    if meta.get("record_count") != EXPECTED_RECORDS:
        print(f"⚠️  Record count mismatch: expected {EXPECTED_RECORDS}, got {meta.get('record_count')}")
        passed = False

    if meta.get("symbol_count") != EXPECTED_SYMBOLS:
        print(f"⚠️  Symbol count mismatch: expected {EXPECTED_SYMBOLS}, got {meta.get('symbol_count')}")
        passed = False

    if meta.get("first_bar_dt") != EXPECTED_FIRST_DATE:
        print(f"⚠️  First date mismatch: expected {EXPECTED_FIRST_DATE}, got {meta.get('first_bar_dt')}")
        passed = False

    if meta.get("last_bar_dt") != EXPECTED_LAST_DATE:
        print(f"⚠️  Last date mismatch: expected {EXPECTED_LAST_DATE}, got {meta.get('last_bar_dt')}")
        passed = False

    if not meta.get("rank_injected"):
        print("⚠️  rank_injected is not True")
        passed = False

    # Check rank_pool structure: {small: {UP: n, DN: n}, big: {UP: n, DN: n}}
    rank_pool = meta.get("rank_pool")
    if rank_pool is None:
        print("⚠️  rank_pool is missing")
        passed = False
    elif not isinstance(rank_pool, dict):
        print(f"⚠️  rank_pool is not a dict: {type(rank_pool)}")
        passed = False
    else:
        for layer_name in ["small", "big"]:
            if layer_name not in rank_pool:
                print(f"⚠️  rank_pool missing layer: {layer_name}")
                passed = False
            else:
                layer_data = rank_pool[layer_name]
                if not isinstance(layer_data, dict):
                    print(f"⚠️  rank_pool[{layer_name}] is not a dict")
                    passed = False
                else:
                    for direction in ["UP", "DN"]:
                        if direction not in layer_data:
                            print(f"⚠️  rank_pool[{layer_name}] missing direction: {direction}")
                            passed = False
                        else:
                            count = layer_data[direction]
                            checks[f"rank_pool_{layer_name}_{direction}"] = count

    # 2. JSONL structural checks
    if not JSONL.exists():
        print(f"❌ JSONL file not found: {JSONL}", file=sys.stderr)
        return {"passed": False, "error": "jsonl_missing"}

    file_size_gb = JSONL.stat().st_size / (1024**3)
    checks["jsonl_size_gb"] = round(file_size_gb, 2)

    if file_size_gb < 46 or file_size_gb > 50:
        print(f"⚠️  JSONL size unusual: {file_size_gb:.2f} GB (expected ~47-48 GB)")
        passed = False

    # Count lines
    print("Counting JSONL lines (may take ~1 min)...", file=sys.stderr)
    with open(JSONL, "rb") as f:
        line_count = sum(1 for _ in f)
    checks["jsonl_lines"] = line_count

    if line_count != EXPECTED_RECORDS:
        print(f"⚠️  Line count mismatch: expected {EXPECTED_RECORDS}, got {line_count}")
        passed = False

    # First/last line symbols and ordering
    with open(JSONL, encoding="utf-8") as f:
        first_line = f.readline()
        first_rec = json.loads(first_line)
        checks["first_symbol"] = first_rec["symbol"]

    with open(JSONL, "rb") as f:
        f.seek(0, 2)
        file_size = f.tell()
        f.seek(max(0, file_size - 4096))
        lines = f.read().decode("utf-8").splitlines()
        last_line = lines[-1]
        last_rec = json.loads(last_line)
        checks["last_symbol"] = last_rec["symbol"]

    # Strict symbol checks
    if first_rec["symbol"] != EXPECTED_FIRST_SYMBOL:
        print(f"⚠️  First symbol mismatch: expected {EXPECTED_FIRST_SYMBOL}, got {first_rec['symbol']}")
        passed = False

    if last_rec["symbol"] != EXPECTED_LAST_SYMBOL:
        print(f"⚠️  Last symbol mismatch: expected {EXPECTED_LAST_SYMBOL}, got {last_rec['symbol']}")
        passed = False

    # 3. Sample 600519.SH count
    print("Counting 600519.SH records (may take ~2 min)...", file=sys.stderr)
    count_600519 = 0
    sample_600519_records = []
    with open(JSONL, encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            if rec["symbol"] == "600519.SH":
                count_600519 += 1
                if len(sample_600519_records) < 5:
                    sample_600519_records.append(rec)

    checks["sample_600519_count"] = count_600519
    if count_600519 != EXPECTED_600519_COUNT:
        print(f"⚠️  600519.SH count mismatch: expected {EXPECTED_600519_COUNT}, got {count_600519}")
        passed = False

    # 4. Schema validation: all samples must have exactly the expected key set
    if len(sample_600519_records) < 5:
        print(f"⚠️  Insufficient 600519.SH samples: {len(sample_600519_records)}")
        passed = False
    else:
        for idx, rec in enumerate(sample_600519_records):
            rec_keys = frozenset(rec.keys())
            if rec_keys != EXPECTED_SCHEMA_KEYS:
                missing = EXPECTED_SCHEMA_KEYS - rec_keys
                extra = rec_keys - EXPECTED_SCHEMA_KEYS
                if missing:
                    print(f"⚠️  Sample record {idx} missing keys: {missing}")
                    passed = False
                if extra:
                    print(f"⚠️  Sample record {idx} has unexpected keys: {extra}")
                    passed = False
                break
        else:
            checks["sample_schema_valid"] = True
            checks["sample_schema_key_count"] = len(EXPECTED_SCHEMA_KEYS)

    # 5. Output summary
    result = {
        "passed": passed,
        "checks": checks
    }

    print(json.dumps(result, indent=2, ensure_ascii=False))
    return result


if __name__ == "__main__":
    result = main()
    sys.exit(0 if result["passed"] else 1)
