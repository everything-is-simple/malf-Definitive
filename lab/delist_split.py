"""T-57 第 2 步：退市名单 × 尾部缺口 345 只 → 拆"退市 vs 长期停牌"。

输入：
  data/raw/delist_20261201/{sh,sz}_delist.csv   第 1 步抓的名单
  data/processed/history/daily/state_2026-11-30.csv  stale=1 的 345 只（末根 < 2026-11-30）
输出：
  data/processed/delist_split_20261201/{split_summary.json, tail_split.csv, verify_sample.csv}

判法：股票代码（6 位）→ 市场前缀定沪深 → 查名单；命中记终止/暂停上市日期。
注意：沪市名单字段是「暂停上市日期」，非终止日期，汇总里单独标注（E4 口径，待复核）。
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
import collections
import csv
import json
import os
import time

ROOT = _fx(r'I:\malf-Definitive')
RAW = os.path.join(ROOT, 'data', 'raw', 'delist_20261201')
STATE = os.path.join(ROOT, 'data', 'processed', 'history', 'daily', 'state_2026-11-30.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'delist_split_20261201')
os.makedirs(OUT, exist_ok=True)

# 交易所名单
def mkt_of(code):
    if code.startswith(('60', '68')):
        return 'sh'
    if code.startswith(('00', '30')):
        return 'sz'
    if code.startswith(('43', '83', '87', '92')):
        return 'bj'
    return None

def norm(sym):  # state 里是 600381.SH / 000693 两种形态
    return sym.split('.')[0].zfill(6)

delist = {}
for mkt, fn, dcol in [('sh', 'sh_delist.csv', '暂停上市日期'),
                      ('sz', 'sz_delist.csv', '终止上市日期')]:
    with open(os.path.join(RAW, fn), encoding='utf-8-sig') as fh:
        for r in csv.DictReader(fh):
            code = (r.get('公司代码') or r.get('证券代码') or '').strip().zfill(6)
            d = (r.get(dcol) or '').strip()
            if code:
                delist.setdefault(code, []).append((mkt, d, dcol))

# 尾部缺口：state 11-30 中 stale=1
tail = []
with open(STATE, encoding='utf-8-sig') as fh:
    for r in csv.DictReader(fh):
        if r['stale'] == '1':
            tail.append(dict(sym=r['sym'], code=norm(r['sym']), last_bar=r['date']))

rows, hit = [], 0
mkt_stat = collections.Counter()
for t in tail:
    c = t['code']
    recs = delist.get(c)
    if recs:
        hit += 1
        mkt, d, dcol = recs[0]
        rows.append([c, t['sym'], t['last_bar'], 'delisted', d, dcol, len(recs)])
    else:
        m = mkt_of(c)
        mkt_stat[m] += 1
        rows.append([c, t['sym'], t['last_bar'], 'no_delist_record', '', '', 0])

with open(os.path.join(OUT, 'tail_split.csv'), 'w', encoding='utf-8-sig', newline='') as fh:
    w = csv.writer(fh)
    w.writerow(['code', 'symbol', 'last_bar', 'verdict', 'delist_date', 'date_field', 'name_records'])
    w.writerows(rows)

# 命中者的 last_bar vs 退市日期抽样（合理性：末根 <= 终止日期附近）
import datetime
ok_gap, bad = 0, []
for r in rows:
    if r[3] != 'delisted':
        continue
    try:
        dd = datetime.date(*[int(x) for x in r[4].split('-')])
        lb = datetime.date(*[int(x) for x in r[2].split('-')])
        delta = (dd - lb).days
        if -30 <= delta <= 400:
            ok_gap += 1
        else:
            bad.append([r[0], r[2], r[4], delta])
    except Exception:
        bad.append([r[0], r[2], r[4], 'parse_err'])

summary = dict(
    generated=time.strftime('%Y-%m-%d %H:%M'),
    tail_total=len(tail), hit_delist=hit, no_record=len(tail) - hit,
    no_record_by_mkt={'%s' % k: v for k, v in mkt_stat.items()},
    sanity=dict(last_bar_before_delist_ok=ok_gap, suspicious=bad[:30], suspicious_n=len(bad)),
    caveats=['沪市名单字段为「暂停上市日期」非终止日期', '北交所不在两所名单内', 'E4 口径：来源接口未逐条人工核'],
)
with open(os.path.join(OUT, 'split_summary.json'), 'w', encoding='utf-8') as fh:
    json.dump(summary, fh, ensure_ascii=False, indent=2)
print(json.dumps(summary, ensure_ascii=False, indent=2))
