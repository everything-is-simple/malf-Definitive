# -*- coding: utf-8 -*-
"""全 A 结构截面（按只计数）—— 2026-11-27 state 表
只读 state_*.csv，不跑引擎。产物：data/processed/<run>/ + docs/06-观察/figs/。
配色约定：多 UP = 红，空 DN = 绿，盘整/停顿 wait = 浅灰。
"""

# ==== PATH-SHIM (auto, drive-independent) ====
# 说明：本段由 fix-paths.py 注入。作用是把历史遗留的 X:\绝对路径
# 在运行时映射到「项目所在盘/工作区」下的相对位置，换盘符无需改代码。
# 需要强制指定工作区时，设置环境变量 MALF_WORKSPACE=<工作区根目录>。
import os as _shim_os
import re as _shim_re


def _shim_project_root():
    p = _shim_os.path.dirname(_shim_os.path.abspath(__file__))
    cur = p
    for _ in range(6):
        if _shim_os.path.isdir(_shim_os.path.join(cur, ".git")):
            return cur
        nxt = _shim_os.path.dirname(cur)
        if nxt == cur:
            break
        cur = nxt
    return p


def _shim_workspace():
    env = _shim_os.environ.get("MALF_WORKSPACE")
    if env:
        return env
    proj = _shim_project_root()
    ws = _shim_os.path.dirname(proj)
    probe = proj
    for _ in range(3):
        probe = _shim_os.path.dirname(probe)
        if probe and _shim_os.path.isdir(_shim_os.path.join(probe, "malf-Definitive")):
            ws = probe
            break
    return ws


_SHIM_WS = _shim_workspace()
_SHIM_BASE = _shim_project_root()
_SHIM_CACHE = {}


def _shim_deep_lookup(top):
    """在 工作区/工作区下一层 里找同名目录，兜住“项目被放进子文件夹”的情况。"""
    if top in _SHIM_CACHE:
        return _SHIM_CACHE[top]
    found = None
    roots = [_SHIM_WS]
    try:
        for name in _shim_os.listdir(_SHIM_WS):
            sub = _shim_os.path.join(_SHIM_WS, name)
            if _shim_os.path.isdir(sub):
                roots.append(sub)
    except OSError:
        pass
    for r in roots:
        cand = _shim_os.path.join(r, top)
        if _shim_os.path.isdir(cand):
            found = cand
            break
    _SHIM_CACHE[top] = found
    return found


def _shim_available_roots():
    roots = []
    for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        _r = _c + ":" + _shim_os.sep
        if _shim_os.path.isdir(_r):
            roots.append(_r)
    return roots


def _fx(_p):
    """把 X:\a\b / Y:/a/b 映射成 <工作区>/a/b（按存在性择优）。"""
    _p = str(_p)
    _m = _shim_re.match(r"^([A-Za-z]):[\\/]+(.*)$", _p)
    if not _m:
        return _p
    rel = _m.group(2).replace("/", _shim_os.sep)
    cands = []
    base = _SHIM_BASE
    for _ in range(4):
        base = _shim_os.path.dirname(base)
        if not base:
            break
        cands.append(_shim_os.path.join(base, rel))
    cands.append(_shim_os.path.join(_SHIM_WS, rel))
    for c in cands:
        if _shim_os.path.exists(c):
            return c
    top = rel.split(_shim_os.sep)[0]
    deep = _shim_deep_lookup(top)
    if deep:
        cand = _shim_os.path.join(deep, *rel.split(_shim_os.sep)[1:])
        if _shim_os.path.exists(cand):
            return cand
        if len(rel.split(_shim_os.sep)) == 1:
            return deep
    for _root in _shim_available_roots():
        cand = _shim_os.path.join(_root, rel)
        if _shim_os.path.exists(cand):
            return cand
    return cands[0]


# ==== /PATH-SHIM ====

# _PATH_SHIM_V1_
import csv, json, os, collections
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

ROOT = _fx(r"I:\malf-Definitive")
SRC = os.path.join(ROOT, r"data\processed\history\daily\state_2026-11-27.csv")
RUN = "section_20261127"
OUT = os.path.join(ROOT, r"data\processed", RUN)
FIG = os.path.join(ROOT, r"docs\06-观察\figs")
os.makedirs(OUT, exist_ok=True)
os.makedirs(FIG, exist_ok=True)

plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei"]
plt.rcParams["axes.unicode_minus"] = False

RED_D, RED_M, RED_L = "#b03a2e", "#d98880", "#f2c4bf"
GRN_D, GRN_M, GRN_L = "#2e7d5b", "#7fb39a", "#c3dccd"
GREY = "#d9d9d9"

rows = []
with open(SRC, encoding="utf-8-sig", newline="") as f:
    rows = list(csv.DictReader(f))

TRADED = [r for r in rows if r["stale"] == "0"]
N_ALL, N_TRADED = len(rows), len(TRADED)

def pct(a, b):
    return round(100.0 * a / b, 2) if b else None

def four_cell(r):
    s, b = r["small_phase"] != "", r["big_phase"] != ""
    if s and b:
        return r["rel"] if r["rel"] in ("same", "counter") else "same"
    if (not s) and b:
        return "small_gap"
    if s and (not b):
        return "small_only"
    return "none"

big_alive = [r for r in TRADED if r["big_phase"] != ""]
small_alive = [r for r in TRADED if r["small_phase"] != ""]
up_rows = [r for r in big_alive if r["big_dir"] == "UP"]
dn_rows = [r for r in big_alive if r["big_dir"] == "DN"]

big_dir = collections.Counter(r["big_dir"] for r in big_alive)
big_phase = collections.Counter(r["big_phase"] for r in big_alive)
small_phase = collections.Counter(r["small_phase"] for r in small_alive)
cells = collections.Counter(four_cell(r) for r in TRADED)
cells_up = collections.Counter(four_cell(r) for r in up_rows)
cells_dn = collections.Counter(four_cell(r) for r in dn_rows)
ind_missing = sum(1 for r in TRADED if r["ind1"] == "")

overall = {
    "as_of": "2026-11-27",
    "run": RUN,
    "source": "data/processed/history/daily/state_2026-11-27.csv",
    "universe": {"rows_all": N_ALL, "no_bar_or_stale": N_ALL - N_TRADED, "traded": N_TRADED},
    "big_wave": {
        "alive": len(big_alive), "absent": N_TRADED - len(big_alive),
        "dir": dict(big_dir),
        "dir_pct": {k: pct(v, len(big_alive)) for k, v in big_dir.items()},
        "phase": dict(big_phase),
        "phase_pct": {k: pct(v, len(big_alive)) for k, v in big_phase.items()},
        "pause_pct_all_traded": pct(big_phase["wait"] + big_phase["raised"], N_TRADED),
    },
    "small_wave": {
        "alive": len(small_alive), "absent": N_TRADED - len(small_alive),
        "absent_pct": pct(N_TRADED - len(small_alive), N_TRADED),
        "phase": dict(small_phase),
        "phase_pct": {k: pct(v, len(small_alive)) for k, v in small_phase.items()},
    },
    "four_cell": {
        "count": dict(cells),
        "pct_traded": {k: pct(v, N_TRADED) for k, v in cells.items()},
        "by_dir": {
            "UP": {"n": len(up_rows), "count": dict(cells_up),
                   "pct": {k: pct(v, len(up_rows)) for k, v in cells_up.items()}},
            "DN": {"n": len(dn_rows), "count": dict(cells_dn),
                   "pct": {k: pct(v, len(dn_rows)) for k, v in cells_dn.items()}},
        },
    },
    "industry_missing": {"n": ind_missing, "pct_traded": pct(ind_missing, N_TRADED)},
}

# ---------- 行业 ----------
by_ind = collections.defaultdict(lambda: {"n": 0, "big": 0, "up": 0, "dn": 0,
                                          "adv": 0, "rais": 0, "wait": 0,
                                          "same": 0, "counter": 0, "small_gap": 0,
                                          "none": 0, "small_only": 0})
for r in TRADED:
    k = r["ind1"] or "未分类"
    d = by_ind[k]
    d["n"] += 1
    if r["big_phase"] != "":
        d["big"] += 1
        d["up" if r["big_dir"] == "UP" else "dn"] += 1
        d["adv" if r["big_phase"] == "advance" else ("rais" if r["big_phase"] == "raised" else "wait")] += 1
    d[four_cell(r)] += 1

ind_rows = []
for k, d in by_ind.items():
    ind_rows.append({
        "ind1": k, "n_stock": d["n"], "big_alive": d["big"],
        "up_n": d["up"], "dn_n": d["dn"],
        "up_pct": pct(d["up"], d["big"]), "down_pct": pct(d["dn"], d["big"]),
        "advance_pct": pct(d["adv"], d["big"]), "raised_pct": pct(d["rais"], d["big"]),
        "wait_pct": pct(d["wait"], d["big"]),
        "same_pct": pct(d["same"], d["n"]), "counter_pct": pct(d["counter"], d["n"]),
        "small_gap_pct": pct(d["small_gap"], d["n"]), "none_pct": pct(d["none"], d["n"]),
        "small_only_pct": pct(d["small_only"], d["n"]),
        "small_absent_pct": pct(d["n"] - (d["same"] + d["counter"] + d["small_only"]), d["n"]),
    })
ind_rows.sort(key=lambda x: (-x["n_stock"]))

with open(os.path.join(OUT, "section_overall.json"), "w", encoding="utf-8") as f:
    json.dump(overall, f, ensure_ascii=False, indent=2)
with open(os.path.join(OUT, "section_by_industry.csv"), "w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(ind_rows[0].keys()))
    w.writeheader(); w.writerows(ind_rows)

# ---------- 图 1：大波段方向 × 三态（100% 堆叠；多红 / 空绿 / wait 灰） ----------
labels = ["DN", "UP"]
totals = {"UP": len(up_rows), "DN": len(dn_rows)}
fig, ax = plt.subplots(figsize=(9.6, 3.6), dpi=200)
rows_y = {"DN": 0, "UP": 1}
for dr in labels:
    left = 0.0
    for p, c in (("advance", RED_D if dr == "UP" else GRN_D),
                 ("raised", RED_M if dr == "UP" else GRN_M),
                 ("wait", GREY)):
        v = 100.0 * sum(1 for r in big_alive if r["big_dir"] == dr and r["big_phase"] == p) / totals[dr]
        ax.barh(rows_y[dr], v, left=left, color=c, height=0.55)
        if v >= 3.5:
            ax.text(left + v / 2, rows_y[dr], f"{v:.1f}%", ha="center", va="center",
                    fontsize=9, color="white" if p == "advance" else "#333")
        left += v
    ax.text(101.5, rows_y[dr], f"{totals[dr]} 只", va="center", fontsize=9)
ax.set_yticks([0, 1]); ax.set_yticklabels(["空 DN", "多 UP"], fontsize=11)
ax.set_xlim(0, 112); ax.set_xticks([0, 20, 40, 60, 80, 100])
ax.set_xlabel("占该方向大波段在场只数 %")
ax.set_title(f"大波段方向 × 三态（100% 堆叠，2026-11-27；多 {totals['UP']} / 空 {totals['DN']}）", fontsize=11.5)
ax.legend(handles=[Patch(facecolor=RED_D, label="多 advance 刷新极值"),
                   Patch(facecolor=RED_M, label="多 raised 守已抬"),
                   Patch(facecolor=GRN_D, label="空 advance 刷新极值"),
                   Patch(facecolor=GRN_M, label="空 raised 守已抬"),
                   Patch(facecolor=GREY, label="wait 停顿（盘整）")],
          frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.26), ncol=3, fontsize=8)
for s in ("top", "right"):
    ax.spines[s].set_visible(False)
fig.tight_layout()
fig.savefig(os.path.join(FIG, "section-1-big-dir-phase.png"))
plt.close(fig)

# ---------- 图 2：四格总图 ----------
order = ["same", "counter", "small_gap", "none", "small_only"]
zh_cell = {"same": "同向", "counter": "小逆大", "small_gap": "小空大在",
           "none": "都空", "small_only": "小在大空(自检)"}
vals = [cells.get(k, 0) for k in order]
fig, ax = plt.subplots(figsize=(8.2, 2.9), dpi=200)
colors2 = ["#34495e", "#7f8c9b", "#b9a27f", "#9e9e9e", "#c0392b"]
bars = ax.barh(order, vals, color=colors2, height=0.55)
for b, v in zip(bars, vals):
    ax.text(v + max(vals) * 0.01, b.get_y() + b.get_height() / 2,
            f"{v}  ({pct(v, N_TRADED):.1f}%)", va="center", fontsize=10)
ax.set_yticks(range(len(order))); ax.set_yticklabels([zh_cell[k] for k in order])
ax.invert_yaxis(); ax.set_xlim(0, max(vals) * 1.18)
ax.set_title(f"两层四格关系（全部有成交，n={N_TRADED}）", fontsize=12)
ax.set_xlabel("只数")
for s in ("top", "right"):
    ax.spines[s].set_visible(False)
fig.tight_layout()
fig.savefig(os.path.join(FIG, "section-2-four-cell.png"))
plt.close(fig)

# ---------- 图 2a / 2b：多、空各一张 ----------
for tag, sub, ccnt, palette, title in (
        ("up", up_rows, cells_up, [RED_D, RED_M, RED_L, GREY], "多 UP"),
        ("down", dn_rows, cells_dn, [GRN_D, GRN_M, GRN_L, GREY], "空 DN")):
    ks = ["same", "counter", "small_gap", "none"]
    vs = [ccnt.get(k, 0) for k in ks]
    fig, ax = plt.subplots(figsize=(8.2, 2.7), dpi=200)
    bars = ax.barh(ks, vs, color=palette, height=0.55)
    for b, v in zip(bars, vs):
        ax.text(v + max(vs) * 0.012, b.get_y() + b.get_height() / 2,
                f"{v}  ({pct(v, len(sub)):.1f}%)", va="center", fontsize=10)
    ax.set_yticks(range(len(ks))); ax.set_yticklabels([zh_cell[k] for k in ks])
    ax.invert_yaxis(); ax.set_xlim(0, max(vs) * 1.2 if max(vs) else 1)
    ax.set_title(f"{title} 组的四格（n={len(sub)}）", fontsize=12)
    ax.set_xlabel("只数")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(FIG, f"section-2{'a' if tag == 'up' else 'b'}-four-cell-{tag}.png"))
    plt.close(fig)

# ---------- 图 3：行业多空分开（左 UP 红 / 右 DN 绿） ----------
ind_plot = [x for x in ind_rows if x["ind1"] != "未分类"]
ind_plot.sort(key=lambda x: (x["up_pct"] or 0))
fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.5, 9.4), dpi=200, sharey=True,
                               gridspec_kw={"wspace": 0.05})
names = [f"{x['ind1']} ({x['n_stock']})" for x in ind_plot]
y = range(len(ind_plot))
ups = [x["up_pct"] or 0 for x in ind_plot]
dns = [x["down_pct"] or 0 for x in ind_plot]
ax1.barh(list(y), ups, color=RED_D, height=0.62)
ax1.set_title("多 UP 占比 %", fontsize=11)
for i, v in enumerate(ups):
    ax1.text(v + 1.4, i, f"{v:.1f}", va="center", fontsize=8)
ax1.set_yticks(list(y)); ax1.set_yticklabels(names, fontsize=8.5)
ax1.set_xlim(0, max(ups) * 1.22 if ups else 1)
ax2.barh(list(y), dns, color=GRN_D, height=0.62)
ax2.set_title("空 DN 占比 %", fontsize=11)
for i, v in enumerate(dns):
    ax2.text(v + 1.4, i, f"{v:.1f}", va="center", fontsize=8)
ax2.set_xlim(0, max(dns) * 1.18 if dns else 1)
ax2.tick_params(axis="y", labelleft=False)
for a in (ax1, ax2):
    for s in ("top", "right"):
        a.spines[s].set_visible(False)
fig.suptitle("申万一级：多空分开（红=UP / 绿=DN；分母=该行业大波段在场只数，2026-11-27）", fontsize=12)
fig.subplots_adjust(left=0.20, right=0.97, top=0.93, bottom=0.05)
fig.savefig(os.path.join(FIG, "section-3-industry-long-short.png"))
plt.close(fig)

# ---------- 图 4：行业小波段缺位率（按该行业主导方向着色） ----------
ind_plot2 = [x for x in ind_rows if x["ind1"] != "未分类"]
ind_plot2.sort(key=lambda x: x["small_absent_pct"])
fig, ax = plt.subplots(figsize=(8.8, 9.2), dpi=200)
names2 = [f"{x['ind1']} ({x['n_stock']})" for x in ind_plot2]
absent = [x["small_absent_pct"] for x in ind_plot2]
cols = [RED_D if (x["up_pct"] or 0) >= 50 else GRN_D for x in ind_plot2]
bars = ax.barh(names2, absent, color=cols, height=0.62)
for b, v in zip(bars, absent):
    ax.text(b.get_width() + 0.6, b.get_y() + b.get_height() / 2, f"{v:.1f}%", va="center", fontsize=8)
ax.set_title("申万一级：小波段缺位率（条形颜色=该行业大波段主导方向）", fontsize=11.5)
ax.set_xlabel("缺位率 %")
ax.set_xlim(0, max(absent) * 1.25 if absent else 1)
ax.legend(handles=[Patch(facecolor=RED_D, label="主导 UP（多）"),
                   Patch(facecolor=GRN_D, label="主导 DN（空）")],
          frameon=False, loc="lower right")
for s in ("top", "right"):
    ax.spines[s].set_visible(False)
fig.tight_layout()
fig.savefig(os.path.join(FIG, "section-4-industry-small-absent.png"))
plt.close(fig)

print(json.dumps({k: overall[k] for k in ("universe", "big_wave", "small_wave", "four_cell", "industry_missing")},
                 ensure_ascii=False, indent=2))
print("industry rows:", len(ind_rows))
print("figs ->", FIG)
