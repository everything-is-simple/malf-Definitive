#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MALF 日报生成器（核心模块）

调用方：
  - lab/daily_state.py         每日增量跑完后自动调用
  - lab/malf_query.py          按需索要

目录结构：
  reports/YYYY/MM/WXX/YYYY-MM-DD/
    00_全市场横切.md
    01_大波段_行业.md
    02_小波段_行业.md
    03_指数.md
    04_异动个股_竖切.md
    05_按需_个股.md     （malf_query 写入）

口径与禁忌：
  - 表只描述，不排序、不打分、不产生动作
  - 表头全中文，括号内注字段名和来源（state_<日期>.csv 或 breadth_daily.csv）
  - 大波段字段前缀 big_，小波段前缀 small_，来源必须分层
  - 分位字段 big_pct_cnt / big_pct_span 是纵向历史分位（已死同类波段池），
    不是当日横截面排位；每次出现必须注明
  - 阈值筛选竖切（04）：只报状态事实，不排序、不打分、不推断方向；
    各节是阈值筛（换向 / 分位≥0.90），节内按代码升序，不是按分位高低
  - 代码写法沿用底账 bars_all_history.csv，不归一化：沪市 .SH、北交所 .BJ、深市 6 位裸码
"""

import argparse
import csv
import io
import statistics
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).parent.parent
STATE_DIR   = ROOT / "data/processed/history/daily"
BREADTH_CSV = ROOT / "data/processed/history/breadth/breadth_daily.csv"
# 2026-12-06：breadth_daily.csv 是 37 列历史底账，11-27 后未再追加。
# state_*.csv 能算出同一口径（UP只数/有成交只数），补齐行只写两列落在这里，不动底账。
BREADTH_STATE_CSV = ROOT / "data/processed/history/breadth/breadth_state.csv"
IND_STATE   = ROOT / "data/processed/history/industry_index/last_state.csv"


# ════════════════════════════════════════════════════════════
# 目录路由
# ════════════════════════════════════════════════════════════

def report_dir(date_str: str, out_root=None) -> Path:
    """返回 reports/YYYY/MM/WXX/YYYY-MM-DD/，自动创建。out_root 指定则写到该根目录下。"""
    d = date.fromisoformat(date_str)
    iso_week = d.isocalendar()[1]
    base = Path(out_root) if out_root else ROOT / "reports"
    p = (base
         / f"{d.year}"
         / f"{d.month:02d}"
         / f"W{iso_week:02d}"
         / date_str)
    p.mkdir(parents=True, exist_ok=True)
    return p


# ════════════════════════════════════════════════════════════
# 数据加载
# ════════════════════════════════════════════════════════════

def _read_csv(path: Path):
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def available_state_dates() -> list:
    return sorted(
        p.name[len("state_"):-len(".csv")]
        for p in STATE_DIR.glob("state_*.csv")
    )


def load_state(date_str: str) -> list:
    p = STATE_DIR / f"state_{date_str}.csv"
    if not p.exists():
        return []
    rows = _read_csv(p)
    fresh = [r for r in rows if r['stale'] == '0' and r['processed'] == '1' and r.get('date') == date_str]
    if date_str < CLS_DATE:
        for row in fresh:
            row.update(name='', ind1='', ind2='')
    return fresh


def _breadth_row_from_state(date_str: str):
    """用当日 state 行算 big_up_sh（UP只数 / 有成交只数），与手册 §2.3 同口径。"""
    rows = load_state(date_str)
    if not rows:
        return None
    up = sum(1 for r in rows if r["big_dir"] == "UP" and r["big_phase"] != "")
    return {"date": date_str, "big_up_sh": f"{up / len(rows):.6f}"}


def load_breadth_history(asof: str) -> list:
    """底账 breadth_daily.csv + 补齐 breadth_state.csv + 缺失 state 日现算。

    补齐规则：凡有 state_*.csv 而底账没有的日期，按同一口径补一行；
    只补 date / big_up_sh，不改 37 列底账。补出来的行落 breadth_state.csv，
    下次直接读，保证连续两天跑时 run_len / 段长不因缺日而断。
    """
    rows = []
    if BREADTH_CSV.exists():
        with open(BREADTH_CSV, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r['date'] <= asof and r.get("big_up_sh", "").strip():
                    rows.append({"date": r["date"], "big_up_sh": r["big_up_sh"]})

    have = {r["date"] for r in rows}
    if BREADTH_STATE_CSV.exists():
        with open(BREADTH_STATE_CSV, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("date") and r['date'] <= asof and r.get("big_up_sh", "").strip() and r["date"] not in have:
                    rows.append({"date": r["date"], "big_up_sh": r["big_up_sh"]})
                    have.add(r["date"])

    added = []
    for d in available_state_dates():
        if d > asof or d in have:
            continue
        row = _breadth_row_from_state(d)
        if row:
            rows.append(row)
            added.append(row)

    if added:
        new_file = not BREADTH_STATE_CSV.exists()
        BREADTH_STATE_CSV.parent.mkdir(parents=True, exist_ok=True)
        with open(BREADTH_STATE_CSV, "a", encoding="utf-8", newline="") as f:
            if new_file:
                f.write("date,big_up_sh\n")
            for r in added:
                f.write(f"{r['date']},{r['big_up_sh']}\n")

    return sorted(rows, key=lambda x: x["date"])


def load_index_state(asof: str) -> list:
    if not IND_STATE.exists():
        return []
    return [r for r in _read_csv(IND_STATE) if r.get('date') == asof]


def load_diff_csv(date_str: str) -> list:
    p = STATE_DIR / f"diff_{date_str}.csv"
    if not p.exists():
        return []
    return _read_csv(p)


DEAD_POOLS_PATH = ROOT / "data/state/snapshots/dead_pools.json"

def load_dead_pool_freq(asof: str) -> dict:
    """
    从 dead_pools.json 建截至报告日已结算的频次表（v2 格式含 hl）。

    返回：
      {
        "small": {
          "UP": {"n": {1:条数, 2:条数, ...}, "hl": {1:条数, ...}},
          "DN": {"n": {...}, "hl": {...}},
        },
        "big": {
          "UP": {"n": {1:条数, ...}},   # big 用 cnt 字段，映射到 n key
          "DN": {"n": {...}},
        },
        "pool_date": str | None,   # dead_pools 对应的末根日期参考
        "ok": bool,                # False = 读取失败或格式不符
      }
    """
    import json as _json
    empty = {"small": {"UP": {"n": {}, "hl": {}}, "DN": {"n": {}, "hl": {}}},
             "big":   {"UP": {"n": {}},            "DN": {"n": {}}},
             "pool_date": None, "ok": False}
    if not DEAD_POOLS_PATH.exists():
        return empty
    try:
        with open(DEAD_POOLS_PATH, encoding="utf-8") as f:
            store = _json.load(f)
    except Exception:
        return empty

    fmt = store.get("pool_format", "")
    v2 = (fmt == "dead-pool-v2")
    # v1 也能用（只是没有 hl）
    if fmt not in ("dead-pool-v1", "dead-pool-v2"):
        return empty

    result = {"small": {"UP": {"n": {}, "hl": {}}, "DN": {"n": {}, "hl": {}}},
              "big":   {"UP": {"n": {}},            "DN": {"n": {}}},
              "pool_date": None, "ok": True}

    result['asof'] = asof
    for _sym, entry in store.get("symbols", {}).items():
        last = entry.get('last_bar_dt')
        if last:
            result['pool_date'] = max(result['pool_date'] or '', min(last, asof))
        # small
        for rec in entry.get("small") or []:
            if not rec[1] or rec[1] > asof:
                continue
            if v2:
                d_dir, _dd, _fs, n_val, hl_val = rec[0], rec[1], rec[2], rec[3], rec[4]
            else:
                d_dir, _dd, _fs, n_val, hl_val = rec[0], rec[1], rec[2], rec[3], None
            g = result["small"].get(d_dir)
            if g is None:
                continue
            g["n"][n_val] = g["n"].get(n_val, 0) + 1
            if hl_val is not None:
                g["hl"][hl_val] = g["hl"].get(hl_val, 0) + 1
        # big
        for rec in entry.get("big") or []:
            if not rec[1] or rec[1] > asof:
                continue
            d_dir, _dd, _fs, cnt_val = rec[0], rec[1], rec[2], rec[3]
            g = result["big"].get(d_dir)
            if g is None:
                continue
            g["n"][cnt_val] = g["n"].get(cnt_val, 0) + 1

    return result


# ════════════════════════════════════════════════════════════
# 格式工具
# ════════════════════════════════════════════════════════════

def _f(v, default="—"):
    """空字符串转破折号。"""
    s = str(v).strip() if v is not None else ""
    return s if s else default


def _pct(v, digits=1):
    try:
        return f"{float(v) * 100:.{digits}f}%"
    except (TypeError, ValueError):
        return "—"


def _pct2(num, den):
    if not den:
        return "—"
    return f"{num / den * 100:.1f}%"

def _pct2_raw(num, den) -> float:
    """返回 0.0–100.0 百分比浮点数，分母为0返回0.0。"""
    return num / den * 100.0 if den else 0.0


def _rank(s):
    """把 0-1 分位显示为 xx.x%，空返回 —（带口径说明：纵向历史分位）。"""
    try:
        return f"{float(s) * 100:.1f}%"
    except (TypeError, ValueError):
        return "—"
def _dir_zh(v: str) -> str:
    """UP/DN/空 → 中文方向。"""
    return {"UP": "向上", "DN": "向下"}.get(str(v).strip(), "—" if not str(v).strip() else str(v).strip())

def _phase_zh(v: str) -> str:
    """advance/raised/wait/空 → 中文三态。"""
    return {"advance": "进攻", "raised": "守护抬升", "wait": "停顿"}.get(str(v).strip(), "—" if not str(v).strip() else str(v).strip())

def _rel_zh(v: str) -> str:
    """rel 枚举 → 中文。"""
    return {"same": "同向", "counter": "逆向", "small_gap": "小波段缺位", "none": "双缺", "small_only": "小在大空（异常）"}.get(str(v).strip(), "—" if not str(v).strip() else str(v).strip())


def _safe_float(s) -> float | None:
    try:
        return float(str(s).strip())
    except (TypeError, ValueError):
        return None


def _median(vals):
    if not vals:
        return None
    return statistics.median(vals)


def _header_note(text: str) -> str:
    """在节标题下附来源注释行。"""
    return f"> {text}\n"


# 申万分类快照文件名（名称 / 行业由 lab/daily_state.py 查这张表写入 state_*.csv）
# 2026-12-07 换表（T-115）：由官网两份 xls 生成，生成脚本 lab/build_sw_classification.py
CLS_SOURCE = "申万行业分类2021-当前分类-由官网两份xls生成-截至20261204.xlsx"
CLS_DATE = '2026-12-04'


def _meta_stats(rows: list) -> dict:
    """名称/行业覆盖与缺口构成。分母 = 传入的行（调用方已筛 stale=0 且 processed=1）。

    返回 {"total", "missing", "by": {".BJ", "SZ", ".SH"}}；缺 = name 或 ind1 任一为空。
    """
    miss = [r for r in rows
            if not str(r.get("name") or "").strip()
            or not str(r.get("ind1") or "").strip()]
    by = defaultdict(int)
    for r in miss:
        s = r["sym"]
        by[".BJ" if s.endswith(".BJ") else (".SH" if s.endswith(".SH") else "SZ")] += 1
    return {"total": len(rows), "missing": len(miss), "by": by}


def _meta_parts(st: dict) -> str:
    """缺口构成：北交所 a + 深市 b + 沪市 c（只列非零项）。"""
    names = [(".BJ", "北交所"), ("SZ", "深市"), (".SH", "沪市")]
    return " + ".join(f"{n} {st['by'][k]:,}" for k, n in names if st["by"][k])


# 字段中文映射（字段名 → 中文 + 来源）
FIELD_ZH = {
    "sym":           ("代码",         "state_*.csv · sym"),
    "name":          ("名称",          "state_*.csv · name"),
    "ind1":          ("申万一级行业",   "state_*.csv · ind1"),
    "big_dir":       ("大波段方向",     "state_*.csv · big_dir：UP=向上 / DN=向下 / 空=缺位"),
    "big_phase":     ("大波段三态",     "state_*.csv · big_phase：advance=刚刷极值 / raised=守护点抬 / wait=停顿"),
    "big_cnt":       ("大波段推进只数", "state_*.csv · big_cnt：累计刷新大波段极值的 K 线根数"),
    "big_nsw":       ("大波段停滞根数", "state_*.csv · big_nsw：当前连续未推进根数（no_new_span）"),
    "big_age":       ("大波段波龄",     "state_*.csv · big_age：本波段出生至今根数（含停牌）"),
    "big_pct_cnt":   ("大波段推进历史分位", "state_*.csv · big_pct_cnt：big_cnt 在已死同类波段池中的排位（0–1，纵向）"),
    "big_pct_span":  ("大波段停滞历史分位", "state_*.csv · big_pct_span：big_nsw 在已死同类波段池中的排位（0–1，纵向）"),
    "small_dir":     ("小波段方向",     "state_*.csv · small_dir"),
    "small_phase":   ("小波段三态",     "state_*.csv · small_phase"),
    "small_n":       ("小波段推进只数", "state_*.csv · small_n"),
    "small_nsw":     ("小波段停滞根数", "state_*.csv · small_nsw"),
    "small_age":     ("小波段波龄",     "state_*.csv · small_age"),
    "small_pct_n":   ("小波段推进历史分位", "state_*.csv · small_pct_n（纵向）"),
    "small_pct_span":("小波段停滞历史分位", "state_*.csv · small_pct_span（纵向）"),
    "rel":           ("两层关系",       "state_*.csv · rel：same=同向 / counter=小逆大 / small_gap=小空大在 / none=都空"),
    "big_up_sh":     ("大波段UP宽度",   "breadth_daily.csv · big_up_sh：UP只数/当日有K线只数"),
}


def _zh(field: str) -> str:
    return FIELD_ZH.get(field, (field, ""))[0]


# ════════════════════════════════════════════════════════════
# 00 全市场横切
# ════════════════════════════════════════════════════════════

TIER_DEF = [
    ("深跌 <15%",   lambda v: v < 0.15),
    ("中低 15–50%", lambda v: 0.15 <= v < 0.50),
    ("中高 50–70%", lambda v: 0.50 <= v < 0.70),
    ("强势 ≥70%",   lambda v: v >= 0.70),
]


def _tier(v: float) -> str:
    for name, fn in TIER_DEF:
        if fn(v):
            return name
    return "未知"


def render_market(date_str: str, rows: list, breadth_rows: list) -> str:
    buf = io.StringIO()
    w = buf.write

    w(f"# 全市场横切截面 · {date_str}\n\n")
    w(freshness_banner(date_str))
    w(_header_note(f"数据来源：`state_{date_str}.csv`；有成交非停牌标的（stale=0 且 processed=1）"))
    w(_header_note("口径：只数统计，不含任何收益、仓位或买卖判断。"))

    # 元数据覆盖（分母 = 有成交）
    st = _meta_stats(rows)
    tot, miss, have = st["total"], st["missing"], st["total"] - st["missing"]
    w(_header_note(
        f"**元数据覆盖**：{have:,}/{tot:,} 只（{_pct2(have, tot)}）有名称与申万一级行业（name / ind1）；"
        f"{miss:,} 只（{_pct2(miss, tot)}）名称为空、行业计入「（未分类）」"
        + (f"，构成：{_meta_parts(st)}" if miss else "")
        + f"。名称/行业来自申万分类快照 `{CLS_SOURCE}`，"
          "早于快照日期或缺少当时分类时留空；不据此认定历史行业成员。"
    ))
    w(_header_note(
        "**代码格式**：沿用底账 `bars_all_history.csv` 的写法，未归一化——"
        "沪市带 `.SH`、北交所带 `.BJ`、深市为 6 位裸码（不带 `.SZ`）；本目录各表代码列均按此显示。"
        "按需查询（`lab/malf_query.py --symbols`）用 6 位裸码或带后缀写法都能匹配。"
    ))
    w("\n")

    # ── 1. 大波段层 ─────────────────────────────
    w("## 一、大波段层（来源：state_*.csv · big_ 前缀字段）\n\n")

    alive_b  = [r for r in rows if r["big_phase"] != ""]
    up_b     = [r for r in alive_b if r["big_dir"] == "UP"]
    dn_b     = [r for r in alive_b if r["big_dir"] == "DN"]
    absent_b = [r for r in rows if r["big_phase"] == ""]

    def _phases(grp):
        return (
            sum(1 for r in grp if r["big_phase"] == "advance"),
            sum(1 for r in grp if r["big_phase"] == "raised"),
            sum(1 for r in grp if r["big_phase"] == "wait"),
        )

    up_adv, up_rai, up_wait = _phases(up_b)
    dn_adv, dn_rai, dn_wait = _phases(dn_b)

    n  = len(rows)
    nb = len(alive_b)
    nu = len(up_b)
    nd = len(dn_b)

    w("| 指标（字段名） | 只数 | 占比（分母） |\n")
    w("|---|---|---|\n")
    w(f"| 有成交（总分母） | {n:,} | 100% |\n")
    w(f"| 活大波段（big_phase 非空） | {nb:,} | {_pct2(nb, n)}（÷有成交） |\n")
    w(f"| ├ 向上 UP（big_dir=UP） | {nu:,} | {_pct2(nu, nb)}（÷活大波段） |\n")
    w(f"| │ ├ advance（big_phase=advance） | {up_adv:,} | {_pct2(up_adv, nu)}（÷UP） |\n")
    w(f"| │ ├ raised（big_phase=raised） | {up_rai:,} | {_pct2(up_rai, nu)}（÷UP） |\n")
    w(f"| │ └ wait（big_phase=wait） | {up_wait:,} | {_pct2(up_wait, nu)}（÷UP） |\n")
    w(f"| └ 向下 DN（big_dir=DN） | {nd:,} | {_pct2(nd, nb)}（÷活大波段） |\n")
    w(f"|   ├ advance（big_phase=advance） | {dn_adv:,} | {_pct2(dn_adv, nd)}（÷DN） |\n")
    w(f"|   ├ raised（big_phase=raised） | {dn_rai:,} | {_pct2(dn_rai, nd)}（÷DN） |\n")
    w(f"|   └ wait（big_phase=wait） | {dn_wait:,} | {_pct2(dn_wait, nd)}（÷DN） |\n")
    w(f"| 大波段缺位（过渡区） | {len(absent_b):,} | {_pct2(len(absent_b), n)}（÷有成交） |\n")
    # 大波段 UP/DN 饼图
    w("```mermaid\n")
    w("pie title 大波段方向分布（大波段层，big_dir，来源 state_*.csv）\n")
    w(f'    "向上" : {nu}\n')
    w(f'    "向下" : {nd}\n')
    w(f'    "缺位（过渡区）" : {len(absent_b)}\n')
    w("```\n\n")
    # 大波段三态条形图（UP vs DN 各自三态占比对比）
    w("```mermaid\n")
    w("xychart-beta horizontal\n")
    w('    title "大波段三态占比：UP组 vs DN组（÷各自方向，来源 state_*.csv · big_phase）"\n')
    w('    x-axis ["向上-进攻", "向上-守护抬升", "向上-停顿", "向下-进攻", "向下-守护抬升", "向下-停顿"]\n')
    w(f'    bar [{round(up_adv/nu*100,1) if nu else 0}, {round(up_rai/nu*100,1) if nu else 0}, {round(up_wait/nu*100,1) if nu else 0}, {round(dn_adv/nd*100,1) if nd else 0}, {round(dn_rai/nd*100,1) if nd else 0}, {round(dn_wait/nd*100,1) if nd else 0}]\n')
    w("```\n\n")

    # ── 2. 小波段层 ─────────────────────────────
    w("## 二、小波段层（来源：state_*.csv · small_ 前缀字段）\n\n")

    alive_s  = [r for r in rows if r["small_phase"] != ""]
    up_s     = [r for r in alive_s if r["small_dir"] == "UP"]
    dn_s     = [r for r in alive_s if r["small_dir"] == "DN"]

    def _sphases(grp):
        return (
            sum(1 for r in grp if r["small_phase"] == "advance"),
            sum(1 for r in grp if r["small_phase"] == "raised"),
            sum(1 for r in grp if r["small_phase"] == "wait"),
        )

    sup_adv, sup_rai, sup_wait = _sphases(up_s)
    sdn_adv, sdn_rai, sdn_wait = _sphases(dn_s)

    ns  = len(alive_s)
    nus = len(up_s)
    nds = len(dn_s)

    w("| 指标（字段名） | 只数 | 占比（分母） |\n")
    w("|---|---|---|\n")
    w(f"| 活小波段（small_phase 非空） | {ns:,} | {_pct2(ns, n)}（÷有成交） |\n")
    w(f"| ├ 向上 UP（small_dir=UP） | {nus:,} | {_pct2(nus, ns)}（÷活小波段） |\n")
    w(f"| │ ├ advance（small_phase=advance） | {sup_adv:,} | {_pct2(sup_adv, nus)}（÷UP） |\n")
    w(f"| │ ├ raised（small_phase=raised） | {sup_rai:,} | {_pct2(sup_rai, nus)}（÷UP） |\n")
    w(f"| │ └ wait（small_phase=wait） | {sup_wait:,} | {_pct2(sup_wait, nus)}（÷UP） |\n")
    w(f"| └ 向下 DN（small_dir=DN） | {nds:,} | {_pct2(nds, ns)}（÷活小波段） |\n")
    w(f"|   ├ advance（small_phase=advance） | {sdn_adv:,} | {_pct2(sdn_adv, nds)}（÷DN） |\n")
    w(f"|   ├ raised（small_phase=raised） | {sdn_rai:,} | {_pct2(sdn_rai, nds)}（÷DN） |\n")
    w(f"|   └ wait（small_phase=wait） | {sdn_wait:,} | {_pct2(sdn_wait, nds)}（÷DN） |\n")
    w(f"| 小波段缺位（过渡区） | {n - ns:,} | {_pct2(n - ns, n)}（÷有成交） |\n")
    # 小波段 UP/DN 饼图
    w("```mermaid\n")
    w("pie title 小波段方向分布（small_dir，来源 state_*.csv）\n")
    w(f'    "向上" : {nus}\n')
    w(f'    "向下" : {nds}\n')
    w(f'    "缺位（过渡区）" : {n - ns}\n')
    w("```\n\n")
    # 小波段三态对比图
    w("```mermaid\n")
    w("xychart-beta horizontal\n")
    w('    title "小波段三态占比：UP组 vs DN组（÷各自方向，来源 state_*.csv · small_phase）"\n')
    w('    x-axis ["向上-进攻", "向上-守护抬升", "向上-停顿", "向下-进攻", "向下-守护抬升", "向下-停顿"]\n')
    w(f'    bar [{round(sup_adv/nus*100,1) if nus else 0}, {round(sup_rai/nus*100,1) if nus else 0}, {round(sup_wait/nus*100,1) if nus else 0}, {round(sdn_adv/nds*100,1) if nds else 0}, {round(sdn_rai/nds*100,1) if nds else 0}, {round(sdn_wait/nds*100,1) if nds else 0}]\n')
    w("```\n\n")

    # ── 3. 两层关系四格（细分） ───────────────────
    w("## 三、两层关系四格（来源：state_*.csv · rel / big_dir / small_dir 字段）\n\n")
    w("> 分母：有成交（stale=0 且 processed=1）；'多'=大层UP，'空'=大层DN，'盘整'=大层缺位。\n\n")

    # 按 (big_dir, small_dir) 精确计数
    _cnt = defaultdict(int)
    for r in rows:
        bd = r["big_dir"].strip()   # UP / DN / ""
        sd = r["small_dir"].strip() # UP / DN / ""
        bp = r["big_phase"].strip()
        sp = r["small_phase"].strip()
        b_alive = bp != ""
        s_alive = sp != ""
        if b_alive and s_alive:
            # same / counter 均有大层方向
            _cnt[(bd, sd)] += 1
        elif b_alive and not s_alive:
            _cnt[(bd, "gap")] += 1
        elif not b_alive and not s_alive:
            _cnt[("none", "none")] += 1
        else:
            _cnt[("small_only", "")] += 1

    # 大层 UP（多）
    up_up   = _cnt[("UP", "UP")]    # 同向多
    up_dn   = _cnt[("UP", "DN")]    # 大多小空（逆）
    up_gap  = _cnt[("UP", "gap")]   # 大多小缺
    # 大层 DN（空）
    dn_dn   = _cnt[("DN", "DN")]    # 同向空
    dn_up   = _cnt[("DN", "UP")]    # 大空小多（逆）
    dn_gap  = _cnt[("DN", "gap")]   # 大空小缺
    # 大层缺位
    none_n  = _cnt[("none", "none")]
    so      = _cnt[("small_only", "")]

    same_tot    = up_up + dn_dn
    counter_tot = up_dn + dn_up
    gap_tot     = up_gap + dn_gap

    w("| 大类 | 细分（big_dir × small_dir） | 中文释义 | 只数 | 占有成交 |\n")
    w("|---|---|---|---|---|\n")
    w(f"| **同向**（same） | UP × UP | 大多小多 | {up_up:,} | {_pct2(up_up, n)} |\n")
    w(f"| | DN × DN | 大空小空 | {dn_dn:,} | {_pct2(dn_dn, n)} |\n")
    w(f"| | 小计 | | {same_tot:,} | {_pct2(same_tot, n)} |\n")
    w(f"| **逆向**（counter） | UP × DN | 大多小空 | {up_dn:,} | {_pct2(up_dn, n)} |\n")
    w(f"| | DN × UP | 大空小多 | {dn_up:,} | {_pct2(dn_up, n)} |\n")
    w(f"| | 小计 | | {counter_tot:,} | {_pct2(counter_tot, n)} |\n")
    w(f"| **小盘整**（small_gap） | UP × 缺 | 大多小缺位 | {up_gap:,} | {_pct2(up_gap, n)} |\n")
    w(f"| | DN × 缺 | 大空小缺位 | {dn_gap:,} | {_pct2(dn_gap, n)} |\n")
    w(f"| | 小计 | | {gap_tot:,} | {_pct2(gap_tot, n)} |\n")
    w(f"| **双缺**（none） | 缺 × 缺 | 两层均缺位 | {none_n:,} | {_pct2(none_n, n)} |\n")
    if so:
        w(f"| **自检异常** | small_only | 小在大空（应为0） | {so:,} | {_pct2(so, n)} |\n")
    w("\n")
    # 四格分布图
    w("```mermaid\n")
    w("pie title 两层关系四格占比（来源 state_*.csv · rel/big_dir/small_dir）\n")
    w(f'    "同向(same)" : {same_tot}\n')
    w(f'    "逆向(counter)" : {counter_tot}\n')
    w(f'    "小盘整(small_gap)" : {gap_tot}\n')
    w(f'    "双缺(none)" : {none_n}\n')
    w("```\n\n")


    # ── 4. 竖切档位锚点 ───────────────────────────
    w("## 四、竖切档位锚点（来源：breadth_daily.csv · big_up_sh）\n\n")
    w("> big_up_sh = 当日大波段方向UP只数 / 当日有K线只数（全宽度口径）\n")
    w("> 档位定义来自手册 §2.3，不作买卖依据。\n\n")

    today_bh = [r for r in breadth_rows if r["date"] == date_str]
    if not today_bh:
        # 从当日 state 推算
        fresh_n = len(rows)
        up_n = len(up_b)
        ratio = up_n / fresh_n if fresh_n else 0
        breadth_rows = breadth_rows + [{"date": date_str, "big_up_sh": str(ratio)}]
        breadth_rows.sort(key=lambda x: x["date"])
        today_bh = [{"date": date_str, "big_up_sh": str(ratio)}]

    cur_ratio = float(today_bh[0]["big_up_sh"])
    cur_tier  = _tier(cur_ratio)

    # 连续段长度
    sorted_bh = sorted((r for r in breadth_rows if r['date'] <= date_str), key=lambda x: x["date"])
    today_idx = next((i for i, r in enumerate(sorted_bh) if r["date"] == date_str), None)
    run_len = 0
    if today_idx is not None:
        for i in range(today_idx, -1, -1):
            if _tier(float(sorted_bh[i]["big_up_sh"])) == cur_tier:
                run_len += 1
            else:
                break

    # 该档历史段长分布
    segs, seg_tier, seg_len = [], None, 0
    for r in sorted_bh:
        t = _tier(float(r["big_up_sh"]))
        if t == seg_tier:
            seg_len += 1
        else:
            if seg_tier:
                segs.append((seg_tier, seg_len))
            seg_tier, seg_len = t, 1
    if seg_tier:
        segs.append((seg_tier, seg_len))
    same_lens = [l for t, l in segs if t == cur_tier]
    tier_med  = int(statistics.median(same_lens)) if len(same_lens) >= 3 else None
    tier_days = sum(same_lens)

    w("| 指标 | 读数 |\n")
    w("|---|---|\n")
    w(f"| 当日大波段UP宽度（big_up_sh） | {_pct(cur_ratio)}（{cur_tier}） |\n")
    w(f"| 已连续处于该档（根） | {run_len} |\n")
    w(f"| 该档历史段长中位（根） | {tier_med if tier_med else '—（样本<3段）'} |\n")
    w(f"| 该档历史累计天数 | {tier_days}（占全历史 {_pct2(tier_days, len(sorted_bh))}） |\n")
    w("\n")

    # 近20日序列
    w("### 近20日宽度序列\n\n")
    w("| 日期 | 大波段UP宽度（big_up_sh） | 档位 |\n")
    w("|---|---|---|\n")
    tail = sorted_bh[max(0, today_idx - 19): today_idx + 1] if today_idx is not None else []
    for r in tail:
        v = float(r["big_up_sh"])
        w(f"| {r['date']} | {_pct(v)} | {_tier(v)} |\n")
    w("\n")
    # 近20日宽度折线图
    if tail:
        w("```mermaid\n")
        w("xychart-beta\n")
        w('    title "近20日大波段UP宽度走势（big_up_sh，来源 breadth_daily.csv）"\n')
        w('    x-axis [' + ', '.join(f'"{r["date"][-5:]}"' for r in tail) + ']\n')
        w('    line [' + ', '.join(f'{float(r["big_up_sh"])*100:.1f}' for r in tail) + ']\n')
        w("```\n\n")


    # ── 5. 大波段历史分位截面 ─────────────────────
    w("## 五、大波段历史分位截面（来源：state_*.csv · big_pct_cnt / big_pct_span）\n\n")
    w("> **口径**：每个分位值是'该股当前波段值在已死同类波段历史池中的排位(0-1)'，\n")
    w("> 是纵向自比，不是当日股票间横向比较。\n\n")

    for layer, grp, pct_cnt_f, pct_span_f in [
        ("大波段UP", up_b, "big_pct_cnt", "big_pct_span"),
        ("大波段DN", dn_b, "big_pct_cnt", "big_pct_span"),
    ]:
        cnt_vals  = [float(r[pct_cnt_f])  for r in grp if r[pct_cnt_f].strip()]
        span_vals = [float(r[pct_span_f]) for r in grp if r[pct_span_f].strip()]

        def _ps(vals):
            if not vals:
                return "—", "—", "—", "—", "—", 0
            s = sorted(vals)
            nn = len(s)
            def p(q): return f"{s[min(int(q * nn), nn-1)]:.3f}"
            return p(0.10), p(0.25), p(0.50), p(0.75), p(0.90), sum(1 for v in vals if v >= 0.9)

        w(f"**{layer}（n={len(grp):,}）**\n\n")
        w("| 分位字段 | 空值 | P10 | P25 | P50 | P75 | P90 | ≥0.9只数 |\n")
        w("|---|---|---|---|---|---|---|---|\n")
        p10, p25, p50, p75, p90, hi = _ps(cnt_vals)
        w(f"| 推进历史分位（big_pct_cnt） | {len(grp) - len(cnt_vals)} | {p10} | {p25} | {p50} | {p75} | {p90} | {hi} |\n")
        p10, p25, p50, p75, p90, hi = _ps(span_vals)
        w(f"| 停滞历史分位（big_pct_span） | {len(grp) - len(span_vals)} | {p10} | {p25} | {p50} | {p75} | {p90} | {hi} |\n")
        w("\n")
        # 分位分布图（推进分位）
        if cnt_vals:
            s = sorted(cnt_vals)
            nn = len(s)
            def _pp(q): return s[min(int(q*nn), nn-1)]
            p10, p25, p50, p75, p90 = _pp(0.10), _pp(0.25), _pp(0.50), _pp(0.75), _pp(0.90)
            w("```mermaid\n")
            w("xychart-beta\n")
            w(f'    title "{layer} 推进历史分位分布（{pct_cnt_f}，来源 state_*.csv）"\n')
            w('    x-axis ["P10", "P25", "P50", "P75", "P90"]\n')
            w(f'    bar [{p10*100:.1f}, {p25*100:.1f}, {p50*100:.1f}, {p75*100:.1f}, {p90*100:.1f}]\n')
            w("```\n\n")

    w("---\n\n*本文件只描述结构，不产生买卖信号。*\n")
    return buf.getvalue()


# ════════════════════════════════════════════════════════════
# 01 / 02 大/小波段行业层
# ════════════════════════════════════════════════════════════

def render_industry(date_str: str, rows: list, layer: str = "big") -> str:
    """
    layer: "big" 或 "small"
    """
    buf = io.StringIO()
    w = buf.write
    layer_zh = "大波段" if layer == "big" else "小波段"
    phase_f  = f"{layer}_phase"
    dir_f    = f"{layer}_dir"

    w(f"# {layer_zh}行业截面 · {date_str}\n\n")
    w(_header_note(f"数据来源：`state_{date_str}.csv`；{layer}_ 前缀字段。"))
    w(_header_note(
        "UP占比分母=该行业活"+ layer_zh +"只数（"+ phase_f +"非空）；"
        "小波段缺位率分母=该行业有成交只数。"
    ))
    w("\n")

    # 按行业聚合
    ind_total = defaultdict(int)   # 有成交
    ind_alive = defaultdict(int)   # 活波段
    ind_up    = defaultdict(int)
    ind_dn    = defaultdict(int)
    ind_adv   = defaultdict(int)
    ind_rai   = defaultdict(int)
    ind_wait  = defaultdict(int)
    ind_absent_s = defaultdict(int)  # 小波段缺位（固定统计，不管 layer）

    for r in rows:
        ind = r.get("ind1") or "（未分类）"
        ind_total[ind] += 1
        if r["small_phase"] == "":
            ind_absent_s[ind] += 1
        if r[phase_f] != "":
            ind_alive[ind] += 1
            if r[dir_f] == "UP":
                ind_up[ind] += 1
            elif r[dir_f] == "DN":
                ind_dn[ind] += 1
            if r[phase_f] == "advance":
                ind_adv[ind] += 1
            elif r[phase_f] == "raised":
                ind_rai[ind] += 1
            elif r[phase_f] == "wait":
                ind_wait[ind] += 1

    inds = sorted(ind_total.keys(), key=lambda x: (x == "（未分类）", -ind_total[x]))

    w(f"| 申万一级行业（ind1） | 有成交（只） | 活{layer_zh}（只） | 向上UP（只） | UP占比 | 向下DN（只） | advance（只） | raised（只） | wait（只） | 小波段缺位率 |\n")
    w("|---|---|---|---|---|---|---|---|---|---|\n")
    for ind in inds:
        tot   = ind_total[ind]
        alive = ind_alive[ind]
        up    = ind_up[ind]
        dn    = ind_dn[ind]
        adv   = ind_adv[ind]
        rai   = ind_rai[ind]
        wait  = ind_wait[ind]
        abs_s = ind_absent_s[ind]
        w(f"| {ind} | {tot} | {alive} | {up} | {_pct2(up, alive)} "
          f"| {dn} | {adv} | {rai} | {wait} | {_pct2(abs_s, tot)} |\n")
    w("\n")

    # 「（未分类）」说明：是分类快照里没有这些代码，不是漏统计
    st = _meta_stats(rows)
    if st["missing"]:
        w(_header_note(
            f"**说明**：「（未分类）」{st['missing']:,} 只（占有成交 {_pct2(st['missing'], st['total'])}）"
            f"= {_meta_parts(st)}。这些股票已计入上面「有成交（只）」列，"
            f"分类快照 `{CLS_SOURCE}` 未覆盖或缺少当时分类，无法确认行业归属。"
        ))
        w("\n")

    # 行业UP占比条形图（只选前12个有活波段的行业，按UP占比降序）
    ind_data = [(ind, ind_alive[ind], ind_up[ind], _pct2_raw(ind_up[ind], ind_alive[ind]))
                for ind in inds if ind_alive[ind] > 0]
    ind_data.sort(key=lambda x: x[3], reverse=True)
    top_inds = ind_data[:12]
    if top_inds:
        w("```mermaid\n")
        w("xychart-beta horizontal\n")
        w(f'    title "{layer_zh}行业UP占比 TOP12（÷活{layer_zh}，来源 state_*.csv · {dir_f}）"\n')
        w('    x-axis [' + ', '.join(f'"{i[0]}"' for i in top_inds) + ']\n')
        w('    bar [' + ', '.join(f'{i[3]:.1f}' for i in top_inds) + ']\n')
        w("```\n\n")
    # 行业三态堆叠对比表（只选前8个行业按活波段降序）
    ind_phase = [(ind, ind_alive[ind], ind_adv[ind], ind_rai[ind], ind_wait[ind])
                 for ind in inds if ind_alive[ind] > 0]
    ind_phase.sort(key=lambda x: x[1], reverse=True)
    top8_phase = ind_phase[:8]
    if top8_phase:
        w("**行业三态分布对比（TOP8 活波段规模）**\n\n")
        w("| 行业 | 活波段 | advance | raised | wait |\n")
        w("|---|---|---|---|---|\n")
        for item in top8_phase:
            ind_, alv, adv_, rai_, wait_ = item
            w(f"| {ind_} | {alv} | {adv_} ({_pct2(adv_, alv)}) | {rai_} ({_pct2(rai_, alv)}) | {wait_} ({_pct2(wait_, alv)}) |\n")
        w("\n")

    w("\n")
    w("**字段说明**\n\n")
    w(f"| 列名 | 字段来源 | 释义 |\n")
    w("|---|---|---|\n")
    w(f"| 活{layer_zh} | {phase_f} 非空 | 该行业当日有活{layer_zh}的只数 |\n")
    w(f"| 向上UP | {dir_f}=UP | 活{layer_zh}中方向向上 |\n")
    w(f"| advance | {phase_f}=advance | 当日刚刷新极值 |\n")
    w(f"| raised | {phase_f}=raised | 守护点已上抬 |\n")
    w(f"| wait | {phase_f}=wait | 停顿中 |\n")
    w(f"| 小波段缺位率 | small_phase=空 / 有成交 | 无活小波段的比例（固定统计，与 layer 无关） |\n")
    w("\n---\n\n*本文件只描述结构，不产生买卖信号。*\n")
    return buf.getvalue()


# ════════════════════════════════════════════════════════════
# 03 指数
# ════════════════════════════════════════════════════════════

def render_index(date_str: str) -> str:
    buf = io.StringIO()
    w = buf.write
    idx_rows = load_index_state(date_str)

    w(f"# 行业指数结构截面 · {date_str}\n\n")
    w(_header_note(
        "数据来源：`data/processed/history/industry_index/last_state.csv`；"
        "同花顺一级行业指数（881xxx.TI），90个。"
    ))
    w(_header_note(
        "口径：指数日线跑同一套 MALF 规则；"
        "分位字段是纵向历史分位（已死同类波段池），不是当日横截面排位。"
    ))
    if not idx_rows:
        w(_header_note("当日指数截面缺失，未使用其他日期代替。"))
        return buf.getvalue()
    w("\n")

    # 大波段层
    w("## 一、大波段层（来源：last_state.csv · big_ 前缀字段）\n\n")
    w("| 代码（thscode） | 名称（name） | 数据日期（date） | 大波段方向（big_dir） | 大波段三态（big_phase） | 推进只数（big_cnt） | 停滞根数（big_nsw） | 波龄根数（big_age） | 推进历史分位（pct_cnt） | 停滞历史分位（pct_span） |\n")
    w("|---|---|---|---|---|---|---|---|---|---|\n")
    for r in idx_rows:
        w(f"| {r['thscode']} | {r['name']} | {r['date']} "
          f"| {_dir_zh(r['big_dir'])} | {_phase_zh(r['big_phase'])} "
          f"| {_f(r['big_cnt'])} | {_f(r['big_nsw'])} | {_f(r['big_age'])} "
          f"| {_rank(r.get('pct_cnt',''))} | {_rank(r.get('pct_span',''))} |\n")
    w("\n")
    # 指数大波段UP/DN汇总 + 饼图
    idx_up = [r for r in idx_rows if r.get("big_dir") == "UP"]
    idx_dn = [r for r in idx_rows if r.get("big_dir") == "DN"]
    idx_absent = [r for r in idx_rows if not r.get("big_dir", "").strip()]
    w("**汇总**\n\n")
    w("| 大波段方向 | 只数 | 占比 |\n")
    w("|---|---|---|\n")
    w(f"| 向上 UP（big_dir=UP） | {len(idx_up)} | {_pct2(len(idx_up), len(idx_rows))} |\n")
    w(f"| 向下 DN（big_dir=DN） | {len(idx_dn)} | {_pct2(len(idx_dn), len(idx_rows))} |\n")
    w(f"| 缺位（过渡区） | {len(idx_absent)} | {_pct2(len(idx_absent), len(idx_rows))} |\n")
    w(f"| 合计 | {len(idx_rows)} | 100% |\n")
    w("\n")
    if idx_rows:
        w("```mermaid\n")
        w("pie title 行业指数大波段方向分布（来源 last_state.csv · big_dir）\n")
        w(f'  "向上" : {len(idx_up)}\n')
        w(f'  "向下" : {len(idx_dn)}\n')
        if idx_absent:
            w(f'  "缺位" : {len(idx_absent)}\n')
        w("```\n\n")


    # 小波段层
    w("## 二、小波段层（来源：last_state.csv · small_ 前缀字段）\n\n")
    w("| 代码（thscode） | 名称（name） | 数据日期（date） | 小波段方向（small_dir） | 小波段三态（small_phase） | 推进只数（small_n） | 停滞根数（small_nsw） | 波龄根数（small_age） | 两层关系（rel） |\n")
    w("|---|---|---|---|---|---|---|---|---|\n")
    for r in idx_rows:
        w(f"| {r['thscode']} | {r['name']} | {r['date']} "
          f"| {_dir_zh(r['small_dir'])} | {_phase_zh(r.get('small_phase', r.get('small_dir','')))} "
          f"| {_f(r.get('small_n',''))} | {_f(r.get('small_nsw',''))} "
          f"| {_f(r.get('small_age',''))} | {_rel_zh(r.get('rel',''))} |\n")
    # 两层关系饼图
    rel_counts = {}
    for r in idx_rows:
        rv = r.get("rel", "").strip() or "none"
        rel_counts[rv] = rel_counts.get(rv, 0) + 1
    if rel_counts:
        w("```mermaid\n")
        w("pie title 行业指数两层关系分布（来源 last_state.csv · rel）\n")
        rel_zh = {"same": "同向(same)", "counter": "逆向(counter)",
                  "small_gap": "小缺位(small_gap)", "none": "双缺(none)", "small_only": "小在大空(small_only)"}
        for k, v in sorted(rel_counts.items(), key=lambda x: -x[1]):
            w(f'  "{rel_zh.get(k, k)}" : {v}\n')
        w("```\n\n")
    w("---\n\n*本文件只描述结构，不产生买卖信号。*\n")
    return buf.getvalue()


# ════════════════════════════════════════════════════════════
# 04 阈值筛选个股竖切面（文件名沿用 04_异动个股_竖切.md，不改名以免动引用）
# ════════════════════════════════════════════════════════════

def render_wave_freq_table(layer: str, direction: str,
                           cur_n: int | None, cur_hl: int | None,
                           freq: dict) -> str:
    """
    渲染单层（big/small）当前波段的 HH/HL 历史频次分布表。

    layer     : "big" 或 "small"
    direction : "UP"（多头，HH/HL）或 "DN"（空头，LL/LH）
    cur_n     : 当前波段推进次数（big_cnt / small_n）
    cur_hl    : 当前波段 HL/LH 确认次数（仅 small 有）；None 则不渲染 HL 行
    freq      : load_dead_pool_freq() 返回的子字典，如 freq["small"]["UP"]

    输出：一段 Markdown，包含频次表 + 历史分位说明 + mermaid 条形图。
    """
    buf = io.StringIO()
    w = buf.write

    up = (direction == "UP")
    hh_label = "HH（新高次）" if up else "LL（新低次）"
    hl_label = "HL（守护抬）" if up else "LH（守护降）"
    layer_zh  = "大波段" if layer == "big" else "小波段"
    dir_zh    = "向上（多头）" if up else "向下（空头）"

    n_freq  = freq.get("n", {})
    hl_freq = freq.get("hl", {})   # small only，big 为空 {}

    # ── 推进次数（HH/LL）频次表 ────────────────
    if n_freq:
        n_total = sum(n_freq.values())
        n_max   = max(n_freq.keys())
        w(f"*{layer_zh}{dir_zh} · {hh_label}历史频次（来源 dead_pools.json · n / cnt 字段，全市场已死同向波段池）*\n\n")
        if cur_n is None:
            w(f"> 本节是全市场分布（不标当前）；历史池共 **{n_total:,}** 条同向已死波段；最大值 {hh_label[0:2]}({n_max})。\n")
        else:
            w(f"> 当前波段：**{hh_label[0:2]}({cur_n})**；历史池共 **{n_total:,}** 条同向已死波段；最大值 {hh_label[0:2]}({n_max})。\n")
        if cur_n is not None and n_total > 0:
            # 分位：池内严格小于 cur_n 的条数 / 总条数
            cnt_lt = sum(v for k, v in n_freq.items() if k < cur_n)
            pct_rank = cnt_lt / n_total * 100
            w(f"> 历史分位：{pct_rank:.1f}%（有 {cnt_lt:,} 条波段推进次数 < {cur_n}，即当前排在历史 **{pct_rank:.0f}%** 位置）。\n")
        w("\n")
        # 表格：每行一个 n 值，标注当前值
        w(f"| {hh_label[0:2]}(次) | 历史出现条数 | 累计占比 | 当前 |\n")
        w("|---|---|---|---|\n")
        cum = 0
        for k in sorted(n_freq.keys()):
            cnt = n_freq[k]
            cum += cnt
            marker = " ◀ 当前" if k == cur_n else ""
            w(f"| {hh_label[0:2]}({k}) | {cnt:,} | {cum/n_total*100:.1f}% |{marker} |\n")
        w("\n")
        # 条形图（前20个桶，超出截断）
        display_keys = sorted(n_freq.keys())[:20]
        if display_keys:
            w("```mermaid\n")
            w("xychart-beta\n")
            w(f'    title "{layer_zh}{dir_zh} {hh_label[0:2]} 推进次数历史频次（dead_pools.json · 全市场同向已死波段）"\n')
            w('    x-axis [' + ', '.join(f'"{hh_label[0:2]}({k})"' for k in display_keys) + ']\n')
            w('    bar [' + ', '.join(str(n_freq[k]) for k in display_keys) + ']\n')
            w("```\n\n")

    # ── HL/LH 次数频次表（仅 small；cur_hl=None 时出全量分布，不标当前）──
    if hl_freq and layer == "small":
        hl_total = sum(hl_freq.values())
        hl_max   = max(hl_freq.keys())
        w(f"*{layer_zh}{dir_zh} · {hl_label}历史频次（来源 dead_pools.json · hl 字段，dead-pool-v2）*\n\n")
        if cur_hl is not None:
            w(f"> 当前波段：**{hl_label[0:2]}({cur_hl})**；历史池共 **{hl_total:,}** 条；最大值 {hl_label[0:2]}({hl_max})。\n")
            cnt_lt_hl = sum(v for k, v in hl_freq.items() if k < cur_hl)
            pct_hl = cnt_lt_hl / hl_total * 100
            w(f"> 历史分位：{pct_hl:.1f}%（有 {cnt_lt_hl:,} 条波段 {hl_label[0:2]} < {cur_hl}，当前排在历史 **{pct_hl:.0f}%** 位置）。\n")
        else:
            w(f"> 历史池共 **{hl_total:,}** 条；最大值 {hl_label[0:2]}({hl_max})。当前活波段 {hl_label[0:2]} 计数暂不可读（state CSV 无此字段），以下为全量历史分布。\n")
        w("\n")
        w(f"| {hl_label[0:2]}(次) | 历史出现条数 | 累计占比 | 当前 |\n")
        w("|---|---|---|---|\n")
        cum = 0
        for k in sorted(hl_freq.keys()):
            cnt = hl_freq[k]
            cum += cnt
            marker = " ◀ 当前" if (cur_hl is not None and k == cur_hl) else ""
            w(f"| {hl_label[0:2]}({k}) | {cnt:,} | {cum/hl_total*100:.1f}% |{marker} |\n")
        w("\n")
        # 条形图（前20桶）
        display_keys_hl = sorted(hl_freq.keys())[:20]
        if display_keys_hl:
            w("```mermaid\n")
            w("xychart-beta\n")
            w(f'    title "{layer_zh}{dir_zh} {hl_label[0:2]} 守护确认历史频次（dead_pools.json · 全市场同向已死波段）"\n')
            w('    x-axis [' + ', '.join(f'"{hl_label[0:2]}({k})"' for k in display_keys_hl) + ']\n')
            w('    bar [' + ', '.join(str(hl_freq[k]) for k in display_keys_hl) + ']\n')
            w("```\n\n")

    return buf.getvalue()


def _freq_rows(layer: str, direction: str,
               cur_n: int | None, cur_hl: int | None,
               freq: dict) -> list:
    """压缩版的表行：只给当前值在池中的位置，不出全量分布（04 每只股票用）。"""
    up = (direction == "UP")
    hh_label = "HH" if up else "LL"
    hl_label = "HL" if up else "LH"
    layer_zh = "大波段" if layer == "big" else "小波段"

    n_freq  = freq.get("n", {})
    hl_freq = freq.get("hl", {}) if layer == "small" else {}

    rows = []
    if n_freq and cur_n is not None:
        total = sum(n_freq.values())
        lt = sum(v for k, v in n_freq.items() if k < cur_n)
        rows.append((f"{layer_zh} {hh_label}", f"{hh_label}({cur_n})",
                     f"{total:,}", f"{lt / total * 100:.1f}%", f"{lt:,}",
                     f"{hh_label}({max(n_freq)})"))
    if hl_freq:
        total = sum(hl_freq.values())
        if cur_hl is not None:
            lt = sum(v for k, v in hl_freq.items() if k < cur_hl)
            rows.append((f"{layer_zh} {hl_label}", f"{hl_label}({cur_hl})",
                         f"{total:,}", f"{lt / total * 100:.1f}%", f"{lt:,}",
                         f"{hl_label}({max(hl_freq)})"))
        else:
            rows.append((f"{layer_zh} {hl_label}", "—（state 无此字段）",
                         f"{total:,}", "—", "—",
                         f"{hl_label}({max(hl_freq)})"))
    return rows


# 异动筛选规则（五类，只报事实，不预测）
MOTION_RULES = {
    "大波段换向_转UP":    lambda r, prev: prev.get(r["sym"], {}).get("big_dir","") != "UP" and r["big_dir"] == "UP",
    "大波段换向_转DN":    lambda r, prev: prev.get(r["sym"], {}).get("big_dir","") not in ("DN","") and r["big_dir"] == "DN",
    "大波段换向_进过渡":  lambda r, prev: prev.get(r["sym"], {}).get("big_dir","") != "" and r["big_dir"] == "",
    "大波段推进分位高位": lambda r, prev: (r["big_dir"] == "UP"
                                           and _safe_float(r["big_pct_cnt"]) is not None
                                           and _safe_float(r["big_pct_cnt"]) >= 0.90),
    "大波段停滞分位高位": lambda r, prev: (_safe_float(r["big_pct_span"]) is not None
                                           and _safe_float(r["big_pct_span"]) >= 0.90),
}

MOTION_ZH = {
    "大波段换向_转UP":    "大波段方向转UP（由DN或过渡区转为UP）",
    "大波段换向_转DN":    "大波段方向转DN（由UP或过渡区转为DN）",
    "大波段换向_进过渡":  "大波段进入过渡区（方向由非空变空）",
    "大波段推进分位高位": "大波段UP且推进历史分位≥90%（big_pct_cnt≥0.90）",
    "大波段停滞分位高位": "大波段停滞历史分位≥90%（big_pct_span≥0.90）",
}


def _build_prev_map(prev_rows: list) -> dict:
    """返回 {sym: row_dict}。"""
    return {r["sym"]: r for r in prev_rows}


def _get_time_series(sym: str, all_dates: list) -> list:
    """
    返回 [{date, big_dir, big_phase, big_cnt, big_nsw, big_age,
            big_pct_cnt, big_pct_span, small_dir, small_phase,
            small_n, small_nsw, small_age}]，按日期升序。
    只含存在的日期，缺失日期跳过。
    """
    series = []
    for d in all_dates:
        p = STATE_DIR / f"state_{d}.csv"
        if not p.exists():
            continue
        with open(p, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if row.get('date') != d or row.get('stale') != '0' or row.get('processed') != '1':
                    continue
                if row["sym"] == sym or row["sym"].split(".")[0] == sym:
                    series.append({
                        "date":           d,
                        "big_dir":        row["big_dir"],
                        "big_phase":      row["big_phase"],
                        "big_cnt":        row["big_cnt"],
                        "big_nsw":        row["big_nsw"],
                        "big_age":        row["big_age"],
                        "big_pct_cnt":    row["big_pct_cnt"],
                        "big_pct_span":   row["big_pct_span"],
                        "small_dir":      row["small_dir"],
                        "small_phase":    row["small_phase"],
                        "small_n":        row["small_n"],
                        "small_nsw":      row["small_nsw"],
                        "small_age":      row["small_age"],
                        "small_pct_n":    row.get("small_pct_n", ""),
                        "small_pct_span": row.get("small_pct_span", ""),
                    })
                    break
    return series


def render_time_series_table(sym: str, name: str, series: list,
                              pool_freq: dict | None = None,
                              freq_mode: str = "full") -> str:
    """单只股票的跨日序列表：先出并排快照，再出完整序列，最后出频次位置。

    freq_mode="full"（05 按需，单只）出完整序列 + 完整分布；
    "compact"（04 批量）只给今昨对比 + 频次位置，不出完整序列（04 瘦身用）。
    """
    buf = io.StringIO()
    w = buf.write

    w(f"**{sym} {name}**\n\n")

    # 并排快照（最近两日）
    if len(series) >= 2:
        today_s, yest_s = series[-1], series[-2]
        w("*今昨对比快照（大小波段并排，来源 state_*.csv）*\n\n")
        w("| 维度 | 昨日（" + yest_s['date'] + "） | 今日（" + today_s['date'] + "） |\n")
        w("|---|---|---|\n")
        _field_zh = {
            "big_dir": _dir_zh, "small_dir": _dir_zh,
            "big_phase": _phase_zh, "small_phase": _phase_zh,
        }
        def _chg(a, b, field):
            fn = _field_zh.get(field, _f)
            va, vb = fn(a.get(field, "")), fn(b.get(field, ""))
            return f"**{vb}** ✦" if va != vb else vb
        w(f"| 大波段方向（big_dir） | {_dir_zh(yest_s['big_dir'])} | {_chg(yest_s, today_s, 'big_dir')} |\n")
        w(f"| 大波段三态（big_phase） | {_phase_zh(yest_s['big_phase'])} | {_chg(yest_s, today_s, 'big_phase')} |\n")
        w(f"| 大波段推进（big_cnt） | {_f(yest_s['big_cnt'])} | {_chg(yest_s, today_s, 'big_cnt')} |\n")
        w(f"| 大波段停滞（big_nsw） | {_f(yest_s['big_nsw'])} | {_chg(yest_s, today_s, 'big_nsw')} |\n")
        w(f"| 大波段波龄（big_age） | {_f(yest_s['big_age'])} | {_chg(yest_s, today_s, 'big_age')} |\n")
        w(f"| 大波段推进分位（big_pct_cnt） | {_rank(yest_s['big_pct_cnt'])} | {_rank(today_s['big_pct_cnt'])} |\n")
        w(f"| 大波段停滞分位（big_pct_span） | {_rank(yest_s['big_pct_span'])} | {_rank(today_s['big_pct_span'])} |\n")
        w(f"| 小波段方向（small_dir） | {_dir_zh(yest_s['small_dir'])} | {_chg(yest_s, today_s, 'small_dir')} |\n")
        w(f"| 小波段三态（small_phase） | {_phase_zh(yest_s['small_phase'])} | {_chg(yest_s, today_s, 'small_phase')} |\n")
        w(f"| 小波段推进（small_n） | {_f(yest_s['small_n'])} | {_chg(yest_s, today_s, 'small_n')} |\n")
        w(f"| 小波段停滞（small_nsw） | {_f(yest_s['small_nsw'])} | {_chg(yest_s, today_s, 'small_nsw')} |\n")
        w(f"| 小波段波龄（small_age） | {_f(yest_s['small_age'])} | {_chg(yest_s, today_s, 'small_age')} |\n")
        w("\n> ✦ 标记表示该字段今日与昨日不同。\n\n")
    elif len(series) == 1:
        today_s = series[-1]
        w(f"> 仅有今日数据，无法对比。\n\n")

    # 完整序列：只在 05 按需（full）出；04 compact 模式不出（瘦身）
    if freq_mode != "compact":
        # 大波段完整序列
        w("*大波段（big_ 字段）*\n\n")
        w("| 日期（date） | 方向（big_dir） | 三态（big_phase） | 推进只数（big_cnt） | 停滞根数（big_nsw） | 波龄（big_age） | 推进历史分位（big_pct_cnt） | 停滞历史分位（big_pct_span） |\n")
        w("|---|---|---|---|---|---|---|---|\n")
        for s in series:
          w(f"| {s['date']} | {_dir_zh(s['big_dir'])} | {_phase_zh(s['big_phase'])} "
            f"| {_f(s['big_cnt'])} | {_f(s['big_nsw'])} | {_f(s['big_age'])} "
            f"| {_rank(s['big_pct_cnt'])} | {_rank(s['big_pct_span'])} |\n")
        w("\n")

        # 小波段完整序列
        w("*小波段（small_ 字段）*\n\n")
        w("| 日期（date） | 方向（small_dir） | 三态（small_phase） | 推进只数（small_n） | 停滞根数（small_nsw） | 波龄（small_age） |\n")
        w("|---|---|---|---|---|---|\n")
        for s in series:
          w(f"| {s['date']} | {_dir_zh(s['small_dir'])} | {_phase_zh(s['small_phase'])} "
            f"| {_f(s['small_n'])} | {_f(s['small_nsw'])} | {_f(s['small_age'])} |\n")
        w("\n")

    # ── HH/HL（多头）/ LL/LH（空头）频次分布（需 pool_freq）──────────────
    if pool_freq and pool_freq.get("ok") and series:
        last = series[-1]
        big_dir = last.get("big_dir", "")
        big_n   = _safe_float(last.get("big_cnt", ""))
        small_dir = last.get("small_dir", "")
        small_n   = _safe_float(last.get("small_n", ""))
        # small_hl：活波段 HL/LH 计数 state CSV 暂无此字段，cur_hl 传 None；
        # 频次仍出分布，待 Service 输出后自动启用。
        small_hl     = _safe_float(last.get("small_hl", ""))
        small_hl_int = int(small_hl) if small_hl is not None else None

        if freq_mode == "compact":
            # 04 用：全市场分布已在文件开头印过一次，这里只给位置（大小层合并一张表）
            rows = []
            if big_dir in ("UP", "DN") and big_n is not None:
                rows += _freq_rows("big", big_dir, int(big_n), None,
                                   pool_freq.get("big", {}).get(big_dir, {}))
            if small_dir in ("UP", "DN") and small_n is not None:
                rows += _freq_rows("small", small_dir, int(small_n), small_hl_int,
                                   pool_freq.get("small", {}).get(small_dir, {}))
            if rows:
                w("**历史频次位置（全市场同向已死波段池；分布见本文件开头）**\n\n")
                w("| 层·指标 | 当前值 | 历史池（条） | 历史分位 | 池内低于当前 | 池最大值 |\n")
                w("|---|---|---|---|---|---|\n")
                for a, b, c, d, e, f in rows:
                    w(f"| {a} | {b} | {c} | {d} | {e} | {f} |\n")
                w("\n")
        else:
            # 05 按需看单只：出完整分布，方便对照
            if big_dir in ("UP", "DN") and big_n is not None:
                big_n_int = int(big_n)
                hh_or_ll  = "HH" if big_dir == "UP" else "LL"
                w(f"### 大波段 {hh_or_ll} 历史频次（当前实际 {hh_or_ll}={big_n_int}）\n\n")
                w(render_wave_freq_table(
                    "big", big_dir, big_n_int, None,
                    pool_freq.get("big", {}).get(big_dir, {})
                ))
            if small_dir in ("UP", "DN") and small_n is not None:
                small_n_int = int(small_n)
                hh_or_ll_s  = "HH" if small_dir == "UP" else "LL"
                hl_or_lh_s  = "HL" if small_dir == "UP" else "LH"
                w(f"### 小波段 {hh_or_ll_s}/{hl_or_lh_s} 历史频次（当前实际 {hh_or_ll_s}={small_n_int}；{hl_or_lh_s} 来自已死波段全量分布）\n\n")
                w(render_wave_freq_table(
                    "small", small_dir, small_n_int, small_hl_int,
                    pool_freq.get("small", {}).get(small_dir, {})
                ))

    return buf.getvalue()


def render_motion(date_str: str, rows: list, prev_rows: list,
                  pool_freq: dict | None = None) -> str:
    buf = io.StringIO()
    w = buf.write

    w(f"# 阈值筛选个股竖切面（非排序） · {date_str}\n\n")
    w(_header_note(
        "数据来源：`state_*.csv` 多日对比；"
        "各节是阈值筛（换向 / 分位≥0.90），不是排序、不是打分；"
        "节内按代码升序列出，不是按分位高低取前 N 名。"
    ))
    w(_header_note(
        "每只只出「今昨对比快照」和「历史频次位置」两张表，不再附完整多日序列；"
        "今 = 报告日，昨 = 此前最近一个有效观察日。完整序列看 05 按需报告"
        "（`lab/malf_query.py --symbols`）。"
    ))
    w(_header_note(
        "分位字段（big_pct_cnt / big_pct_span）：纵向历史分位（0–1），"
        "不是当日横截面排位。"
    ))
    w("\n")

    all_dates = [d for d in available_state_dates() if d <= date_str]
    _check_frequency_date(pool_freq, date_str, w)
    prev_map  = _build_prev_map(prev_rows)

    # ── 历史频次背景：全市场分布只印一次，个股块不再重复 ─────────
    if pool_freq and pool_freq.get("ok"):
        w("## 〇、历史频次背景（全市场同向已死波段池，只印一次）\n\n")
        w(_header_note("个股块只给当前值在池中的位置；完整分布见本节，避免同一张表重复几百遍。"))
        w("\n")
        for layer, dir_, title in [
            ("big",   "UP", "大波段 · 向上（多头）"),
            ("big",   "DN", "大波段 · 向下（空头）"),
            ("small", "UP", "小波段 · 向上（多头）"),
            ("small", "DN", "小波段 · 向下（空头）"),
        ]:
            w(f"### {title}\n\n")
            w(render_wave_freq_table(
                layer, dir_, None, None,
                pool_freq.get(layer, {}).get(dir_, {})
            ))
        w("---\n\n")

    for rule_key, rule_fn in MOTION_RULES.items():
        matched = [r for r in rows if rule_fn(r, prev_map)]
        n_all = len(matched)
        if not matched:
            w(f"## {MOTION_ZH[rule_key]}（0 只｜阈值筛，代码升序）\n\n")
            w("（今日无此类）\n\n")
            continue

        # 只数上限：换向类全出，分位类最多50只（按代码升序，不是按分位高低）
        is_rank_rule = "分位" in rule_key
        limit_note = ""
        if is_rank_rule and len(matched) > 50:
            limit_note = f"，按代码升序只列前 50 只"
            w(f"> 共 {len(matched)} 只，按代码升序只列前 50 只（不是按分位高低取名次）；"
              f"完整名单见 `state_{date_str}.csv`。\n\n")
            matched = sorted(matched, key=lambda r: r["sym"])[:50]
        else:
            matched = sorted(matched, key=lambda r: r["sym"])
        w(f"## {MOTION_ZH[rule_key]}（{n_all} 只｜阈值筛，代码升序{limit_note}）\n\n")

        for r in matched:
            sym  = r["sym"]
            name = r.get("name", "")
            series = _get_time_series(sym.split(".")[0], all_dates)
            w(render_time_series_table(sym, name, series,
                                       pool_freq=pool_freq, freq_mode="compact"))

    w("---\n\n*本文件只描述结构，不产生买卖信号。*\n")
    return buf.getvalue()


# ════════════════════════════════════════════════════════════
# 05 按需个股（供 malf_query 调用写入同目录）
# ════════════════════════════════════════════════════════════

def _check_frequency_date(freq, asof, write):
    if not freq or not freq.get('ok'):
        write('> 当日结算池不可用，历史频次缺失。\n\n')
        return
    if freq.get('asof') != asof:
        raise ValueError('frequency pool cutoff mismatch')
    if freq.get('pool_date') != asof:
        write(f"> 结算池仅覆盖至 {freq.get('pool_date') or '未知日期'}，当日频次不完整。\n\n")


def render_on_demand(date_str: str, rows: list,
                     symbols=None, industry_names=None, index_tokens=None,
                     pool_freq: dict | None = None) -> str:
    """
    生成按需报告内容。任一参数为 None 或空则跳过该节。
    """
    buf = io.StringIO()
    w = buf.write
    all_dates = [d for d in available_state_dates() if d <= date_str]

    w(f"# 按需查询报告 · {date_str}\n\n")
    w(_header_note(f"数据来源：`state_{date_str}.csv`；按需触发，非自动生成。"))
    w("\n")

    # ── 个股 ──
    if symbols:
        _check_frequency_date(pool_freq, date_str, w)
        sym_set = set(symbols)
        matched = [r for r in rows
                   if r["sym"].split(".")[0] in sym_set
                   or r["sym"] in sym_set
                   or (r.get("name") and r["name"] in sym_set)]
        not_found = [s for s in sym_set
                     if not any(r["sym"].split(".")[0] == s or r["sym"] == s
                                or (r.get("name") and r["name"] == s)
                                for r in matched)]

        w("## 个股快照\n\n")
        w(_header_note("字段来源：state_*.csv；分位字段为纵向历史分位。"))
        w("\n")

        # 表格
        w("| 代码（sym） | 名称（name） | 行业（ind1） "
          "| 大波段方向（big_dir） | 大波段三态（big_phase） "
          "| 推进只数（big_cnt） | 停滞根数（big_nsw） | 波龄（big_age） "
          "| 推进历史分位（big_pct_cnt） | 停滞历史分位（big_pct_span） "
          "| 小波段方向（small_dir） | 小波段三态（small_phase） "
          "| 小波段推进（small_n） | 小波段停滞（small_nsw） |\n")
        w("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n")
        for r in sorted(matched, key=lambda x: x["sym"]):
            w(f"| {r['sym']} | {_f(r.get('name'))} | {_f(r.get('ind1'))} "
              f"| {_dir_zh(r['big_dir'])} | {_phase_zh(r['big_phase'])} "
              f"| {_f(r['big_cnt'])} | {_f(r['big_nsw'])} | {_f(r['big_age'])} "
              f"| {_rank(r['big_pct_cnt'])} | {_rank(r['big_pct_span'])} "
              f"| {_dir_zh(r['small_dir'])} | {_phase_zh(r['small_phase'])} "
              f"| {_f(r['small_n'])} | {_f(r['small_nsw'])} |\n")
        w("\n")

        if not_found:
            w(f"> 未找到：{', '.join(sorted(not_found))}\n\n")

        # 竖切序列（每只）
        w("### 个股竖切序列\n\n")
        for r in sorted(matched, key=lambda x: x["sym"]):
            sym    = r["sym"]
            series = _get_time_series(sym.split(".")[0], all_dates)
            w(render_time_series_table(sym, r.get("name", ""), series,
                                       pool_freq=pool_freq))

    # ── 行业 ──
    if industry_names:
        for ind_query in industry_names:
            matched_rows = [r for r in rows
                            if ind_query in (r.get("ind1") or "")]
            if not matched_rows:
                w(f"\n> 行业 '{ind_query}' 未找到（检查 ind1 字段全名）\n")
                continue

            ind_name = matched_rows[0].get("ind1", ind_query)
            w(f"\n## 行业：{ind_name}\n\n")

            alive = [r for r in matched_rows if r["big_phase"] != ""]
            up    = [r for r in alive if r["big_dir"] == "UP"]
            dn    = [r for r in alive if r["big_dir"] == "DN"]

            w("| 指标 | 只数 |\n|---|---|\n")
            w(f"| 有成交 | {len(matched_rows)} |\n")
            w(f"| 活大波段（big_phase非空） | {len(alive)} |\n")
            w(f"| 向上UP | {len(up)}（{_pct2(len(up), len(alive))}） |\n")
            w(f"| 向下DN | {len(dn)}（{_pct2(len(dn), len(alive))}） |\n")
            w("\n")

            w("| 代码（sym） | 名称（name） | 大波段方向（big_dir） | 大波段三态（big_phase） "
              "| 推进只数（big_cnt） | 停滞根数（big_nsw） | 波龄（big_age） "
              "| 推进历史分位（big_pct_cnt） | 停滞历史分位（big_pct_span） "
              "| 小波段方向（small_dir） | 小波段三态（small_phase） |\n")
            w("|---|---|---|---|---|---|---|---|---|---|---|\n")
            for r in sorted(up, key=lambda x: x["sym"]) + sorted(dn, key=lambda x: x["sym"]):
                w(f"| {r['sym']} | {_f(r.get('name'))} "
                  f"| {_dir_zh(r['big_dir'])} | {_phase_zh(r['big_phase'])} "
                  f"| {_f(r['big_cnt'])} | {_f(r['big_nsw'])} | {_f(r['big_age'])} "
                  f"| {_rank(r['big_pct_cnt'])} | {_rank(r['big_pct_span'])} "
                  f"| {_dir_zh(r['small_dir'])} | {_phase_zh(r['small_phase'])} |\n")
            w("\n")

    # ── 指数 ──
    if index_tokens:
        idx_rows = load_index_state(date_str)
        matched_idx = [r for r in idx_rows
                       if any(t in r["thscode"] or t in r["name"]
                              for t in index_tokens)]
        if matched_idx:
            w("\n## 行业指数快照\n\n")
            w(_header_note(
                "来源：industry_index/last_state.csv；"
                "指数与个股层口径不同，不可直接比较数值。"
            ))
            w("\n")
            w("| 代码（thscode） | 名称（name） | 数据日期（date） "
              "| 大波段方向（big_dir） | 大波段三态（big_phase） "
              "| 推进只数（big_cnt） | 停滞根数（big_nsw） | 波龄（big_age） "
              "| 推进历史分位（pct_cnt） | 停滞历史分位（pct_span） "
              "| 小波段方向（small_dir） |\n")
            w("|---|---|---|---|---|---|---|---|---|---|---|\n")
            for r in matched_idx:
                w(f"| {r['thscode']} | {r['name']} | {r['date']} "
                  f"| {_dir_zh(r['big_dir'])} | {_phase_zh(r['big_phase'])} "
                  f"| {_f(r['big_cnt'])} | {_f(r['big_nsw'])} | {_f(r['big_age'])} "
                  f"| {_rank(r.get('pct_cnt',''))} | {_rank(r.get('pct_span',''))} "
                  f"| {_dir_zh(r['small_dir'])} |\n")
            w("\n")
        else:
            w(f"\n> 当日指数缺失或未找到：{index_tokens}（检查 industry_index/last_state.csv）\n")

    w("---\n\n*本文件只描述结构，不产生买卖信号。*\n")
    return buf.getvalue()

# ════════════════════════════════════════════════════════════
# 数据鲜度
# ════════════════════════════════════════════════════════════

def _tdx_latest_date() -> str | None:
    """
    从通达信上证指数日线（sh/000001.day）读最新根日期。
    返回 'YYYY-MM-DD'，读不到返回 None。
    """
    import struct
    vip = ROOT / "../.." / "new_tdx64" / "vipdoc"   # 相对路径兜底；绝对路径见下
    _ABS = Path(r"D:\new_tdx64\vipdoc")
    path = (_ABS if _ABS.exists() else vip) / "sh" / "lday" / "sh000001.day"
    if not path.exists():
        return None
    try:
        b = open(path, "rb").read()
        if len(b) < 32:
            return None
        d, *_ = struct.unpack_from("<i", b, len(b) - 32)
        if d < 19900101:
            return None
        return f"{d // 10000:04d}-{(d // 100) % 100:02d}-{d % 100:02d}"
    except Exception:
        return None


def data_freshness() -> dict:
    """
    返回数据鲜度摘要：
      state_date  — 最新 state_*.csv 对应的交易日
      tdx_date    — 通达信上证指数最新根日期（即市场最新可用交易日）
      lag_days    — state 比 tdx 落后几个日历日（0=最新，正数=落后）
      status      — 'current'（已是最新） / 'stale'（落后） / 'unknown'（无法判断）
    """
    dates = available_state_dates()
    state_date = dates[-1] if dates else None
    tdx_date   = _tdx_latest_date()

    if not state_date:
        return dict(state_date=None, tdx_date=tdx_date, lag_days=None, status="unknown")
    if not tdx_date:
        return dict(state_date=state_date, tdx_date=None, lag_days=None, status="unknown")

    from datetime import date as _date
    try:
        s = _date.fromisoformat(state_date)
        t = _date.fromisoformat(tdx_date)
        lag = (t - s).days
        return dict(
            state_date=state_date,
            tdx_date=tdx_date,
            lag_days=lag,
            status="current" if lag == 0 else "stale",
        )
    except Exception:
        return dict(state_date=state_date, tdx_date=tdx_date, lag_days=None, status="unknown")


def freshness_banner(date_str: str) -> str:
    """
    生成报告头部的数据鲜度横幅（Markdown 注释块）。
    current → 一行绿色提示；stale → 醒目警告行；unknown → 灰色说明。
    """
    today_iso = __import__("datetime").date.today().isoformat()
    if date_str < today_iso:
        return f'> **历史观察**：截至 {date_str}，实际首次发布时间未核验。\n\n'
    fr = data_freshness()

    lines = [f"> **数据鲜度**（查询时间：{today_iso}）"]
    if fr["status"] == "current":
        lines.append(f"> ✅ 数据已是最新交易日（{fr['state_date']}），与市场末根一致。")
    elif fr["status"] == "stale":
        lines.append(
            f"> ⚠️ 数据落后 **{fr['lag_days']} 个日历日**："
            f"state 末根 {fr['state_date']}，"
            f"市场末根 {fr['tdx_date']}。"
            f"请先运行 `python lab/daily_state.py` 更新后再看报告。"
        )
    else:
        lines.append(
            f"> ℹ️ 无法读取通达信日线，鲜度未知；state 末根 {fr.get('state_date', '—')}。"
        )
    return "\n".join(lines) + "\n\n"

# ════════════════════════════════════════════════════════════
# 主入口：生成当日全部日报文件
# ════════════════════════════════════════════════════════════

def build_daily(date_str: str, prev_date_str: str = None, out_root=None) -> Path:
    """
    生成当日完整日报，写入 reports/YYYY/MM/WXX/YYYY-MM-DD/ 下5个文件。
    out_root 指定则写到该根目录下（测试/预览用），缺省 reports/。
    返回报告目录 Path。
    """
    if prev_date_str and prev_date_str >= date_str:
        raise ValueError('previous state must precede report date')
    rows      = load_state(date_str)
    if not rows:
        raise ValueError(f'当日有效状态缺失：{date_str}')
    prev_rows = load_state(prev_date_str) if prev_date_str else []
    bh        = load_breadth_history(date_str)
    pool_freq = load_dead_pool_freq(date_str)

    out = report_dir(date_str, out_root)

    files = {
        "00_全市场横切.md":    render_market(date_str, rows, bh),
        "01_大波段_行业.md":   render_industry(date_str, rows, "big"),
        "02_小波段_行业.md":   render_industry(date_str, rows, "small"),
        "03_指数.md":          render_index(date_str),
        "04_异动个股_竖切.md": render_motion(date_str, rows, prev_rows,
                                              pool_freq=pool_freq),
    }

    for fname, content in files.items():
        (out / fname).write_text(content, encoding="utf-8")

    return out


def main(argv=None) -> int:
    """
    命令行入口（手工重出某日日报用）。

    python lab/malf_report_builder.py --date 2026-12-01
    python lab/malf_report_builder.py --date 2026-12-01 --out data/processed/reports_test_1206
    --prev 缺省取早于 --date 的最近一个 state 日；--out 缺省写 reports/。
    """
    ap = argparse.ArgumentParser(description="生成某日 MALF 日报 00–04")
    ap.add_argument("--date", required=True, help="交易日 YYYY-MM-DD")
    ap.add_argument("--prev", default=None,
                    help="对比的上一 state 日（缺省：早于 --date 的最近一个 state 日）")
    ap.add_argument("--out", default=None, help="输出根目录（缺省 reports/）")
    a = ap.parse_args(argv)

    older = [d for d in available_state_dates() if d < a.date]
    prev = a.prev or (older[-1] if older else None)
    out = build_daily(a.date, prev, out_root=a.out)
    print(f"日期 {a.date}，对比日 {prev or '（无）'}")
    for p in sorted(out.glob("*.md")):
        t = p.read_text(encoding="utf-8")
        print(f"  {p.name}: {len(t.encode('utf-8')):,} B / {t.count(chr(10)):,} 行")
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
