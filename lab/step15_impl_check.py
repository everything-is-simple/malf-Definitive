#!/usr/bin/env python3
"""Step 15（2026-12-02）：v1.1 实现语义对照——在一份 JSONL 抽样上逐对核对。

只读。用法：
    head -n 400000 <run>/wave_positions.jsonl > <sample.jsonl>
    python lab/step15_impl_check.py <sample.jsonl> <out.json>
"""
import json
import sys
from collections import Counter

CHECKS = Counter()


def main(sample_path, out_path):
    prev_small = None
    with open(sample_path, encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            layer = r["layer"]
            alive = r["system_state"] in ("up_alive", "down_alive")
            # 候选只在非活记录
            if alive and r["candidate_count"]:
                CHECKS["BAD_alive_with_candidate"] += 1
            # 候选平铺成组：count = 实有；活/非活一致
            n = sum(r[p + "_candidate_guard_pivot_id"] is not None for p in ("up", "down"))
            CHECKS["BAD_candidate_count"] += n != r["candidate_count"]
            CHECKS["cand_0"] += r["candidate_count"] == 0
            CHECKS["cand_1"] += r["candidate_count"] == 1
            CHECKS["cand_2"] += r["candidate_count"] == 2
            # rank 只在活记录；非活必 null
            CHECKS["BAD_nonalive_rank"] += (not alive) and r["update_rank"] is not None
            CHECKS["rank_pair_mismatch"] += (r["update_rank"] is None) != (r["stagnation_rank"] is None)
            # 过渡：方向 = 旧波方向；六件套同在
            if r["system_state"] == "transition":
                CHECKS["BAD_trans_dir"] += r["direction"] != r["old_direction"]
                six = (r["broken_guard_pivot_id"], r["broken_guard_price"],
                       r["old_final_progress_extreme_pivot_id"], r["old_final_progress_extreme_price"],
                       r["transition_boundary_high"], r["transition_boundary_low"])
                CHECKS["BAD_trans_six"] += any(v is None for v in six)
                CHECKS["BAD_trans_bound"] += (r["transition_boundary_high"] != max(
                    r["broken_guard_price"], r["old_final_progress_extreme_price"]))
            # 大小两层同根：两层关系、候选四对字段原样
            if layer == "small":
                prev_small = r
                continue
            if prev_small is None or prev_small["bar_dt"] != r["bar_dt"]:
                CHECKS["BAD_pairing"] += 1
                continue
            CHECKS["pairs"] += 1
            s = prev_small
            CHECKS["BAD_rel"] += (s["layer_relation"], s["small_below_big_high"]) != (
                r["layer_relation"], r["small_below_big_high"])
            CHECKS["pair_both_alive"] += alive and s["system_state"] in ("up_alive", "down_alive")
            CHECKS["pair_small_alive_big_trans"] += (not alive) and s["system_state"] in (
                "up_alive", "down_alive")
            # 候选镜像：大层候选 = 小层候选原样，只在大层非活时成立（设计稿 §3.2 末段：
            # 大层活着时 candidate_count=0，即使小层正发着候选）
            if not alive:
                for p in ("up", "down"):
                    for fld in ("guard_pivot_id", "pivot_price", "gate_price", "void_count"):
                        CHECKS["BAD_mirror"] += s[p + "_candidate_" + fld] != r[p + "_candidate_" + fld]
            else:
                CHECKS["big_alive_small_nonalive"] += s["system_state"] not in (
                    "up_alive", "down_alive")
                CHECKS["big_alive_with_candidates"] += r["candidate_count"] != 0
    bad = {k: v for k, v in CHECKS.items()
           if k.startswith("BAD") or k == "big_alive_with_candidates"}
    out = dict(sample=sample_path, pairs=CHECKS["pairs"], candidate_count=dict(
        c0=CHECKS["cand_0"], c1=CHECKS["cand_1"], c2=CHECKS["cand_2"]),
        violations=bad, passed=not any(bad.values()),
        notes=dict(pair_both_alive=CHECKS["pair_both_alive"],
                   pair_small_alive_big_trans=CHECKS["pair_small_alive_big_trans"],
                   big_alive_small_nonalive=CHECKS["big_alive_small_nonalive"],
                   rank_pair_mismatch=CHECKS["rank_pair_mismatch"]))
    with open(out_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
