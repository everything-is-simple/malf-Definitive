# -*- coding: utf-8 -*-
"""v1.2 回填脚本：为现有 wave_positions.jsonl 添加 P32/P33/P34 三个派生字段。

用法：
    python lab/backfill_v12.py <input_dir> <output_dir>
    python lab/backfill_v12.py data/processed/o7_v11_full_r8_20261203 \
                               data/processed/o7_v12_backfill_20261214

逻辑（三字段全是派生，不调引擎）：
  P32 prior_dir       : system_state=="transition" → old_direction；其余 null
  P33 beyond_frame    : layer=="small" and layer_relation=="same" and wave_core_state=="alive"
                        → not small_below_big_high（若 small_below_big_high 本身非 null）；其余 null
  P34 box_type (甲口径): consolidation_span 非 null → ==1 时 "闪破"，否则 "盘整"；null → null

版本号升级：
  service_version  : malf-service-v1.1  → malf-service-v1.2
  schema_version   : wave-position-v1.1 → wave-position-v1.2

原子写出：写入 <output_dir>/wave_positions.jsonl.tmp，完成后 rename。
metadata 升级后写入 <output_dir>/run_metadata.json。

source_run_id：input 的 run_id（表明这是回填派生产物）。
run_id       ：由 --run-id 参数指定，默认 o7-v12-backfill-<date>。
"""
import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from malf.service import WAVE_POSITION_KEYS, SERVICE_VERSION, SCHEMA_VERSION

OLD_SCHEMA = "wave-position-v1.1"
OLD_SERVICE = "malf-service-v1.1"
NEW_SCHEMA = SCHEMA_VERSION       # wave-position-v1.2
NEW_SERVICE = SERVICE_VERSION     # malf-service-v1.2


def _derive(record):
    """In-place: add prior_dir / beyond_frame / box_type, bump version strings."""
    # P32 prior_dir
    if record.get("system_state") == "transition":
        record["prior_dir"] = record.get("old_direction")
    else:
        record["prior_dir"] = None

    # P33 beyond_frame
    if (record.get("layer") == "small"
            and record.get("layer_relation") == "same"
            and record.get("wave_core_state") == "alive"):
        below = record.get("small_below_big_high")
        record["beyond_frame"] = (not below) if below is not None else None
    else:
        record["beyond_frame"] = None

    # P34 box_type (甲口径)
    cs = record.get("consolidation_span")
    if cs is not None:
        record["box_type"] = "闪破" if cs == 1 else "盘整"
    else:
        record["box_type"] = None

    # Version bump
    record["service_version"] = NEW_SERVICE
    record["schema_version"] = NEW_SCHEMA

    return record


def _reorder(record):
    """Emit keys in WAVE_POSITION_KEYS order (new keys inserted in-place)."""
    return {k: record[k] for k in WAVE_POSITION_KEYS}


def backfill(input_dir, output_dir, run_id):
    input_jsonl = os.path.join(input_dir, "wave_positions.jsonl")
    input_meta = os.path.join(input_dir, "run_metadata.json")

    os.makedirs(output_dir, exist_ok=True)
    output_jsonl = os.path.join(output_dir, "wave_positions.jsonl")
    output_tmp = output_jsonl + ".tmp"
    output_meta = os.path.join(output_dir, "run_metadata.json")

    # Load source metadata
    with open(input_meta, encoding="utf-8") as fh:
        meta = json.load(fh)
    source_run_id = meta.get("run_id", "unknown")

    t0 = time.time()
    count = 0
    sym_count = 0
    prev_symbol = None

    with open(output_tmp, "w", encoding="utf-8", newline="\n") as out:
        with open(input_jsonl, encoding="utf-8") as inp:
            for line in inp:
                record = json.loads(line)
                # Sanity: old schema
                if record.get("schema_version") not in (OLD_SCHEMA, NEW_SCHEMA):
                    raise ValueError(
                        "unexpected schema_version %r on line %d"
                        % (record.get("schema_version"), count + 1))
                _derive(record)
                record["run_id"] = run_id
                record["source_run_id"] = source_run_id
                out.write(json.dumps(_reorder(record), ensure_ascii=False))
                out.write("\n")
                count += 1
                sym = record.get("symbol")
                if sym != prev_symbol:
                    sym_count += 1
                    prev_symbol = sym
                if count % 1_000_000 == 0:
                    elapsed = time.time() - t0
                    print("  %d records / %d symbols  (%.1fs)" % (count, sym_count, elapsed),
                          flush=True)

    # Atomic rename
    if os.path.exists(output_jsonl):
        os.remove(output_jsonl)
    os.rename(output_tmp, output_jsonl)

    elapsed = time.time() - t0
    print("Done: %d records / %d symbols in %.1fs" % (count, sym_count, elapsed))

    # Write upgraded metadata
    new_meta = dict(meta)
    new_meta["service_version"] = NEW_SERVICE
    new_meta["schema_version"] = NEW_SCHEMA
    new_meta["run_id"] = run_id
    new_meta["source_run_id"] = source_run_id
    new_meta["record_count"] = count
    new_meta["symbol_count"] = sym_count
    new_meta["backfill_source"] = input_dir
    new_meta["backfill_fields"] = ["prior_dir", "beyond_frame", "box_type"]
    new_meta["backfill_elapsed_s"] = round(elapsed, 1)
    with open(output_meta, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(new_meta, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print("Metadata written:", output_meta)


def main():
    parser = argparse.ArgumentParser(description="v1.2 backfill: add prior_dir/beyond_frame/box_type")
    parser.add_argument("input_dir", help="source run directory (wave_positions.jsonl)")
    parser.add_argument("output_dir", help="target directory for v1.2 output")
    parser.add_argument("--run-id", default=None,
                        help="run_id for new records (default: o7-v12-backfill-<YYYYMMDD>)")
    args = parser.parse_args()

    if args.run_id is None:
        from datetime import date
        args.run_id = "o7-v12-backfill-%s" % date.today().strftime("%Y%m%d")

    print("Backfill v1.1 → v1.2")
    print("  source :", args.input_dir)
    print("  output :", args.output_dir)
    print("  run_id :", args.run_id)
    backfill(args.input_dir, args.output_dir, args.run_id)


if __name__ == "__main__":
    main()
