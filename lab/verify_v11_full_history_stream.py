#!/usr/bin/env python3
"""
Step 13 acceptance verification for v1.1 full history Service JSONL.
Single-pass streaming scan to avoid repeated full-file reads.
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
    warnings = []
    errors = []

    # 1. Metadata checks
    if not METADATA.exists():
        errors.append(f"Metadata file not found: {METADATA}")
        return {"passed": False, "checks": {}, "warnings": [], "errors": errors}

    with open(METADATA, encoding="utf-8") as f:
        meta = json.load(f)

    checks["metadata_record_count"] = meta.get("record_count")
    checks["metadata_symbols"] = meta.get("symbol_count")
    checks["metadata_first_date"] = meta.get("first_bar_dt")
    checks["metadata_last_date"] = meta.get("last_bar_dt")
    checks["metadata_rank_injected"] = meta.get("rank_injected")

    if meta.get("record_count") != EXPECTED_RECORDS:
        errors.append(f"Record count mismatch: expected {EXPECTED_RECORDS}, got {meta.get('record_count')}")

    if meta.get("symbol_count") != EXPECTED_SYMBOLS:
        errors.append(f"Symbol count mismatch: expected {EXPECTED_SYMBOLS}, got {meta.get('symbol_count')}")

    if meta.get("first_bar_dt") != EXPECTED_FIRST_DATE:
        errors.append(f"First date mismatch: expected {EXPECTED_FIRST_DATE}, got {meta.get('first_bar_dt')}")

    if meta.get("last_bar_dt") != EXPECTED_LAST_DATE:
        errors.append(f"Last date mismatch: expected {EXPECTED_LAST_DATE}, got {meta.get('last_bar_dt')}")

    if not meta.get("rank_injected"):
        errors.append("rank_injected is not True")

    # rank_pool structure
    rank_pool = meta.get("rank_pool")
    if rank_pool is None:
        errors.append("rank_pool is missing")
    elif isinstance(rank_pool, dict):
        for layer_name in ["small", "big"]:
            if layer_name in rank_pool and isinstance(rank_pool[layer_name], dict):
                for direction in ["UP", "DN"]:
                    count = rank_pool[layer_name].get(direction)
                    checks[f"rank_pool_{layer_name}_{direction}"] = count

    # 2. JSONL file checks
    if not JSONL.exists():
        errors.append(f"JSONL file not found: {JSONL}")
        return {"passed": False, "checks": checks, "warnings": warnings, "errors": errors}

    file_size_gb = JSONL.stat().st_size / (1024**3)
    checks["jsonl_size_gb"] = round(file_size_gb, 2)
    
    # v1.1 sanity check: 56-60 GB (not v1.0's 47-48 GB)
    if file_size_gb < 50 or file_size_gb > 65:
        warnings.append(f"JSONL size unusual: {file_size_gb:.2f} GB (v1.1 expected ~56-58 GB)")

    # 3. Single-pass streaming scan
    print("Single-pass scan of JSONL (may take ~10-30 min)...", file=sys.stderr)
    line_count = 0
    count_600519 = 0
    sample_600519_records = []
    first_symbol = None
    last_symbol = None
    schema_errors = []
    ordering_errors = []
    previous_order_key = None

    try:
        with open(JSONL, encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                line_count = line_num
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError as e:
                    errors.append(f"Line {line_num}: JSON decode error: {e}")
                    break

                # First/last symbol capture
                if first_symbol is None:
                    first_symbol = rec.get("symbol")
                last_symbol = rec.get("symbol")

                # Ordering check (sorted by symbol, timeframe, bar_dt, layer)
                order_key = (
                    rec.get("symbol"),
                    rec.get("timeframe"),
                    rec.get("bar_dt"),
                    0 if rec.get("layer") == "small" else 1,
                    rec.get("service_version"),
                )
                if previous_order_key is not None and order_key <= previous_order_key:
                    if len(ordering_errors) < 5:  # Keep first 5 errors
                        ordering_errors.append(f"Line {line_num}: out of order")
                previous_order_key = order_key

                # 600519.SH sample collection
                if rec.get("symbol") == "600519.SH":
                    count_600519 += 1
                    if len(sample_600519_records) < 5:
                        sample_600519_records.append(rec)

                # Progress indicator
                if line_num % 1_000_000 == 0:
                    print(f"  {line_num:,} records processed...", file=sys.stderr)

        checks["jsonl_lines"] = line_count
        if line_count != EXPECTED_RECORDS:
            errors.append(f"Line count mismatch: expected {EXPECTED_RECORDS}, got {line_count}")

    except Exception as e:
        errors.append(f"JSONL scan error: {e}")
        return {"passed": False, "checks": checks, "warnings": warnings, "errors": errors}

    # 4. First/last symbol validation
    checks["first_symbol"] = first_symbol
    checks["last_symbol"] = last_symbol

    if first_symbol != EXPECTED_FIRST_SYMBOL:
        errors.append(f"First symbol mismatch: expected {EXPECTED_FIRST_SYMBOL}, got {first_symbol}")

    if last_symbol != EXPECTED_LAST_SYMBOL:
        errors.append(f"Last symbol mismatch: expected {EXPECTED_LAST_SYMBOL}, got {last_symbol}")

    if ordering_errors:
        errors.append(f"Ordering violations: {len(ordering_errors)} detected")
        for err in ordering_errors:
            warnings.append(f"  {err}")

    # 5. 600519.SH validation
    checks["sample_600519_count"] = count_600519
    if count_600519 != EXPECTED_600519_COUNT:
        errors.append(f"600519.SH count mismatch: expected {EXPECTED_600519_COUNT}, got {count_600519}")

    # 6. Schema validation on samples
    if len(sample_600519_records) < 5:
        errors.append(f"Insufficient 600519.SH samples: {len(sample_600519_records)}")
    else:
        for idx, rec in enumerate(sample_600519_records):
            rec_keys = frozenset(rec.keys())
            if rec_keys != EXPECTED_SCHEMA_KEYS:
                missing = EXPECTED_SCHEMA_KEYS - rec_keys
                extra = rec_keys - EXPECTED_SCHEMA_KEYS
                if missing:
                    errors.append(f"Sample {idx}: missing keys {missing}")
                if extra:
                    errors.append(f"Sample {idx}: extra keys {extra}")
                break
        else:
            checks["sample_schema_valid"] = True
            checks["sample_schema_key_count"] = len(EXPECTED_SCHEMA_KEYS)

    # Final result
    passed = len(errors) == 0
    result = {
        "passed": passed,
        "checks": checks,
        "warnings": warnings,
        "errors": errors,
        "summary": {
            "build_success": True,
            "metadata_valid": len(errors) == 0 or all("metadata" not in e.lower() or "rank_pool" in e.lower() for e in errors),
            "jsonl_structure_valid": len([e for e in errors if "jsonl" in e.lower() or "line" in e.lower() or "symbol" in e.lower() or "order" in e.lower()]) == 0,
            "schema_valid": "sample_schema_valid" in checks,
        }
    }

    print(json.dumps(result, indent=2, ensure_ascii=False))
    return result


if __name__ == "__main__":
    result = main()
    sys.exit(0 if result["passed"] else 1)
