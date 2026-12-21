# -*- coding: utf-8 -*-
"""每日两层状态表（极简版）：收盘后同步数据 → 全市场跑引擎 → 出 CSV + 汇总。

用法：
  python lab\\daily_state.py                # 同步（增量）→ 全量跑 → 出表
  python lab\\daily_state.py --no-sync      # 不同步，直接用现有 bars
  python lab\\daily_state.py --limit 200    # 冒烟测试：只跑前 200 只（按代码序）
  python lab\\daily_state.py --asof 2026-12-02   # 重建历史快照：K 线截到该日再跑引擎（不同步）
  python lab\\daily_state.py --asof ... --out-dir 目录   # 重建到别处：不写 last_run、不 diff、不出日报

数据分层：
  base  data/raw/history/bars_all_history.csv   全历史底座（不定期重建，见 lab/build_history.py）
  delta data/raw/history/bars_delta.csv         底座之后的新增段（每日重建，只含新行）
  引擎读 base + delta 合并后的序列，增量不改底座、不重写 1GB 文件。

复权连续性：新增段按「每只股票底座末根」做接缝（adj_close_base / raw_close_seam），
再叠加接缝之后的除权事件（gbbq，与 build_history.py 同一套乘子）。

产出：
  data/processed/history/daily/state_<日期>.csv     每只股票一行（两层状态 + 分位 + 关系）
  data/processed/history/daily/summary_<日期>.json  汇总（处理进度、状态分布、批次口径）
  data/processed/history/daily/errors_<日期>.csv   完整输入/引擎异常账本（单标的失败不静默）
  data/processed/history/daily/input_manifest.json 输入字段、价格口径、样本与产物字段清单
  data/processed/history/daily/last_run.json        最近一次运行的回执

口径与 lab/stock_list.py 完全一致（同一套 malf.core 函数、同一套分位池、同一套列名）。
本表只描述结构，不排序、不给分、不含任何动作。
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


def _fx_ref(_p):
    """trading-reference 已于 2026-12-21 迁移为 trading-book；J 优先、F 兜底，其余路径走 _fx。"""
    _p = str(_p)
    _m = _shim_re.match(r"^([A-Za-z]):[\\/]+(.*)$", _p)
    if _m:
        _parts = _m.group(2).replace("/", _shim_os.sep).split(_shim_os.sep)
        if _parts and _parts[0] == "trading-reference":
            for _d in ("J:", "F:"):
                _cand = _shim_os.path.join(_d + _shim_os.sep, "trading-book", *_parts[1:])
                if _shim_os.path.exists(_cand):
                    return _cand
    return _fx(_p)


# ==== /PATH-SHIM ====

# _PATH_SHIM_V1_
import argparse
import collections
import csv
from datetime import date as iso_date
import json
import math
import os
import struct
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'lab'))

from malf.core import (small_run, small_waves, big_run, big_snaps, big_final_span, _px,
                       layer_relation, cum_gap, attach_gap_bars)
from malf.percentile import ExpandingPool, pct
from malf.service import big_system_state

BASE = os.path.join(ROOT, 'data', 'raw', 'history', 'bars_all_history.csv')
DELTA = os.path.join(ROOT, 'data', 'raw', 'history', 'bars_delta.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'daily')
XLSX = _fx_ref(r'I:\trading-reference\申万行业分类\申万行业分类2021-当前分类-由官网两份xls生成-截至20261204.xlsx')
VIP = r'F:\new_tdx64\vipdoc'      # 2026-12-14：D盘故障迁移，通达信现位于 F 盘
GBBQ = r'F:\new_tdx64\T0002\hq_cache\gbbq'

PFX = {'sh': ('600', '601', '603', '605', '688', '689'),
       'sz': ('000', '001', '002', '003', '300', '301'),
       'bj': ('430', '831', '832', '833', '834', '835', '836', '837', '838', '839',
              '870', '920')}
csv.field_size_limit(1 << 20)
ERROR_COLS = ('symbol', 'stage', 'error_class', 'message', 'source')


# ---------- 通达信读取 / 复权 ----------
def load_gbbq():
    from pytdx.reader.gbbq_reader import GbbqReader
    df = GbbqReader().get_df(GBBQ)
    ev = {}
    for _, r in df[df['category'] == 1].iterrows():
        code = str(r['code']).zfill(6)
        d = int(r['datetime'])
        if d < 19900101:
            continue
        ev.setdefault(code, []).append((d, float(r['hongli_panqianliutong']),
                                        float(r['peigujia_qianzongguben']),
                                        float(r['songgu_qianzongguben']),
                                        float(r['peigu_houzongguben'])))
    for c in ev:
        ev[c].sort()
    return ev


def read_day(mkt, code):
    path = os.path.join(VIP, mkt, 'lday', '%s%s.day' % (mkt, code))
    if not os.path.exists(path):
        return None
    b = open(path, 'rb').read()
    rows = []
    for i in range(len(b) // 32):
        d, o, h, l, c, _a, _v, _x = struct.unpack('<iiiiifii', b[i * 32:(i + 1) * 32])
        if d < 19900101 or c <= 0:
            continue
        rows.append((d, o / 100.0, h / 100.0, l / 100.0, c / 100.0))
    return rows or None


def mult(p_prev, h, p, s, k):
    den = 10.0 * p_prev - h + p * k
    if den <= 0 or p_prev <= 0:
        return 1.0
    return p_prev * (10.0 + s + k) / den


def adj_series(rows, events):
    """后复权：F=1 在首根，向前累乘（与 build_history.py 同口径）。"""
    dates = [r[0] for r in rows]
    closes = [r[4] for r in rows]
    f, cur, j = [1.0] * len(rows), 1.0, 0
    for i in range(len(rows)):
        while j < len(events) and events[j][0] <= dates[i]:
            e = events[j]
            f[i] = 1.0  # 占位，下面统一乘
            cur *= mult(closes[i - 1] if i > 0 else closes[0], e[1], e[2], e[3], e[4])
            j += 1
        f[i] = cur
    return f


def sym_of(mkt, code):
    return code + '.SH' if mkt == 'sh' else (code + '.BJ' if mkt == 'bj' else code)


def fmt(d):
    return '%04d-%02d-%02d' % (d // 10000, (d // 100) % 100, d % 100)


def identity_fields(sym, bars, small, big):
    """L-01：活着的两层走势身份与守护价；价格为后复权元，无活着走势则为空。"""
    out = dict(big_id='', big_birth_date='', big_since_date='', big_guard='',
               small_id='', small_guard='')
    if big is not None:
        birth = bars[big['b']][0]
        out.update(big_id='%s:big:%s' % (sym, birth), big_birth_date=birth,
                   big_since_date=bars[big['since']][0], big_guard=big['guard'] / 100)
    if small is not None:
        birth = bars[small['b']][0]
        out.update(small_id='%s:small:%s' % (sym, birth), small_guard=small['guard'] / 100)
    return out


def base_seam():
    """底座每只股票的末根（date, raw close 不在底座里，故只记日期）。"""
    seam = {}
    with open(BASE, encoding='utf-8') as fh:
        for r in csv.DictReader(fh):
            s, d = r['symbol'], r['date']
            if s not in seam or d > seam[s]['date']:
                seam[s] = dict(date=d, close=float(r['close']))
    return seam


def sync(verbose=True):
    """增量同步：把底座之后的新根写进 bars_delta.csv（每次整份重建，只含新行）。"""
    t0 = time.time()
    seam = base_seam()
    base_last = max(v['date'] for v in seam.values())
    if verbose:
        print('底座：%d 只、末根 %s（%.0fs）' % (len(seam), base_last, time.time() - t0), flush=True)
    gb = load_gbbq()
    universe = []
    for mkt, pfxs in PFX.items():
        d = os.path.join(VIP, mkt, 'lday')
        if not os.path.isdir(d):
            continue
        for fn in os.listdir(d):
            if not fn.endswith('.day'):
                continue
            code = fn[2:-4]
            if code.startswith(pfxs):
                universe.append((mkt, code))
    universe.sort()
    new_rows, new_syms, max_d = [], [], 0
    for i, (mkt, code) in enumerate(universe, 1):
        raw = read_day(mkt, code)
        if not raw:
            continue
        sym = sym_of(mkt, code)
        sd = seam.get(sym)
        # 复权乘子序列（整段），接缝处取比值，保证与底座连续
        f = adj_series(raw, gb.get(code, []))
        dates = [r[0] for r in raw]
        pos = {d: k for k, d in enumerate(dates)}
        if sd is None:                # 底座之后新上市：整段搬进 delta
            for (d, o, h, l, c), m in zip(raw, f):
                if d >= 20050101:
                    new_rows.append((sym, fmt(d), o * m, h * m, l * m, c * m))
            new_syms.append(sym)
            continue
        sd_int = int(sd['date'].replace('-', ''))
        if sd_int not in pos:         # 底座末根不在原始序列里（极少见）：跳过，等全量重建
            continue
        k0 = pos[sd_int]
        ratio = sd['close'] / raw[k0][4]
        f0 = f[k0]
        for (d, o, h, l, c), m in zip(raw[k0 + 1:], f[k0 + 1:]):
            r = ratio * (m / f0)
            new_rows.append((sym, fmt(d), o * r, h * r, l * r, c * r))
            max_d = max(max_d, d)
        if verbose and i % 1000 == 0:
            print('  同步 %d/%d 只（%.0fs）' % (i, len(universe), time.time() - t0), flush=True)

    os.makedirs(os.path.dirname(DELTA), exist_ok=True)
    with open(DELTA, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['symbol', 'date', 'open', 'high', 'low', 'close'])
        for sym, ds, o, h, l, c in new_rows:
            w.writerow([sym, ds, repr(round(o, 6)), repr(round(h, 6)),
                        repr(round(l, 6)), repr(round(c, 6))])
    stat = dict(base_last=base_last, delta_rows=len(new_rows), delta_symbols=len({r[0] for r in new_rows}),
                new_listed=len(new_syms), delta_last=fmt(max_d) if max_d else base_last,
                seconds=round(time.time() - t0, 1))
    if verbose:
        print('新增段：%d 行、%d 只、末根 %s（%.0fs）'
              % (stat['delta_rows'], stat['delta_symbols'], stat['delta_last'],
                 time.time() - t0), flush=True)
    return stat


# ---------- 读入合并序列 ----------
def load_bars(limit=0, verbose=True, errors=None, *, asof=None):
    rows = collections.defaultdict(list)
    bad_symbols = set()
    for path in (BASE, DELTA):
        if not os.path.exists(path):
            if errors is not None:
                errors.append(dict(symbol='', stage='source', error_class='MissingInput',
                                   message='input file not found', source=path))
            continue
        with open(path, encoding='utf-8') as fh:
            for line_no, r in enumerate(csv.DictReader(fh), 2):
                symbol = (r.get('symbol') or '').strip()
                try:
                    date = (r.get('date') or '').strip()
                    if iso_date.fromisoformat(date).isoformat() != date:
                        raise ValueError('expected YYYY-MM-DD')
                    # A later duplicate, bad quote or new symbol cannot change this replay.
                    if asof and date > asof:
                        continue
                    if not symbol:
                        raise ValueError('symbol is required')
                    values = tuple(float(r[field]) for field in ('open', 'high', 'low', 'close'))
                    if not all(math.isfinite(value) for value in values):
                        raise ValueError('price must be finite')
                    o, h, l, c = values
                    if not (0 < l <= min(o, c) <= max(o, c) <= h):
                        raise ValueError('invalid OHLC range')
                    rows[symbol].append((date, *values))
                except (KeyError, TypeError, ValueError) as exc:
                    if symbol:
                        bad_symbols.add(symbol)
                    if errors is not None:
                        errors.append(dict(symbol=symbol, stage='input',
                                           error_class=type(exc).__name__,
                                           message='line %d (%s): %s' % (line_no, date, exc),
                                           source=path))
    for k in list(rows):
        rows[k].sort(key=lambda t: t[0])
        dates = [bar[0] for bar in rows[k]]
        if len(dates) != len(set(dates)):
            bad_symbols.add(k)
            if errors is not None:
                dup = next(d for d, n in collections.Counter(dates).items() if n > 1)
                errors.append(dict(symbol=k, stage='input', error_class='DuplicateDate',
                                   message='duplicate bar date: ' + dup, source='BASE+DELTA'))
    for symbol in bad_symbols:
        rows.pop(symbol, None)
    syms = sorted(rows)
    if limit:
        syms = syms[:limit]
        rows = {k: rows[k] for k in syms}
    if verbose:
        print('读入 %d 只、%d 根' % (len(rows), sum(len(v) for v in rows.values())), flush=True)
    return rows, syms


def read_classification():
    import zipfile
    import xml.etree.ElementTree as ET
    if not os.path.exists(XLSX):
        return {}
    NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    z = zipfile.ZipFile(XLSX)
    shared = [''.join(t.text or '' for t in si.iter(NS + 't'))
              for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall(NS + 'si')]
    sheet = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
    out, cur1, cur2 = {}, '', ''
    for row in sheet.iter(NS + 'row'):
        cells = {}
        for c in row.findall(NS + 'c'):
            col = ''.join(ch for ch in (c.get('r') or '') if ch.isalpha())
            v = c.find(NS + 'v')
            cells[col] = '' if v is None else (shared[int(v.text)] if c.get('t') == 's' else v.text)
        code = cells.get('C', '').strip()
        cur1, cur2 = cells.get('E', '').strip() or cur1, cells.get('F', '').strip() or cur2
        if code.endswith(('.SH', '.SZ', '.BJ')):
            out.setdefault(code, (cells.get('D', '').strip(), cur1, cur2))
    return out


def suffix(sym):
    if '.' in sym:
        return sym
    if sym.startswith(('60', '68', '69')):
        return sym + '.SH'
    if sym.startswith(('43', '83', '87', '92')):
        return sym + '.BJ'
    return sym + '.SZ'



def _cached_system_state(row, entry):
    """Use the complete per-symbol dead-wave cache only when it covers this row's date."""
    direction = row.get('big_dir', '')
    if direction in ('UP', 'DN'):
        return big_system_state({'dir': direction}, [], 0)
    if direction:
        raise ValueError('invalid big_dir for %s: %r' % (row.get('sym'), direction))
    asof = row.get('date', '')
    if entry is None or not asof:
        return None
    if any(wave[1] <= asof for wave in entry.get('big', [])):
        return big_system_state(None, [{'d': -1}], 0)
    if entry.get('last_bar_dt', '') >= asof:
        return big_system_state(None, [], 0)
    return None


def load_bars_for_symbols(asof_by_symbol):
    """Read only requested symbols from the raw files, clipping each to its row date."""
    targets = set(asof_by_symbol)
    rows = collections.defaultdict(list)
    for path in (BASE, DELTA):
        if not os.path.exists(path):
            continue
        with open(path, encoding='utf-8') as fh:
            for row in csv.DictReader(fh):
                symbol = row['symbol']
                if symbol in targets and row['date'] <= asof_by_symbol[symbol]:
                    rows[symbol].append((row['date'], float(row['open']), float(row['high']),
                                         float(row['low']), float(row['close'])))
    for symbol in rows:
        rows[symbol].sort(key=lambda bar: bar[0])
    return rows


def _replay_system_state(bars):
    if len(bars) < 2:
        raise ValueError('system_state replay needs at least two bars')
    high = [_px(bar[2]) for bar in bars]
    low = [_px(bar[3]) for bar in bars]
    events, _ = small_run(bars)
    small = small_waves(events)
    bigs, alive = big_run(high, low, small)
    snapshots = big_snaps(high, low, bigs, alive)
    last = len(bars) - 1
    waves = bigs + ([alive] if alive is not None else [])
    return big_system_state(snapshots[last], waves, last)


def repair_system_state_csv(path, snapshots_dir, *, dead_pool_store=None,
                            bars_loader=load_bars_for_symbols):
    """Add/repair only system_state in an existing daily CSV, using cache plus exact targeted replay."""
    if dead_pool_store is None:
        import dead_pool
        dead_pool_store = dead_pool.load(snapshots_dir)
    if dead_pool_store is None:
        raise ValueError('missing, invalid, or incompatible dead_pools cache')
    with open(path, encoding='utf-8-sig', newline='') as fh:
        reader = csv.DictReader(fh)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    if 'system_state' not in fields:
        fields.append('system_state')
    cache = dead_pool_store['symbols']
    unresolved = {}
    states = {}
    for row in rows:
        state = _cached_system_state(row, cache.get(row['sym']))
        if state is None:
            unresolved[row['sym']] = row['date']
        else:
            states[row['sym']] = state
    if unresolved:
        bars_by_symbol = bars_loader(unresolved)
        missing = set(unresolved) - set(bars_by_symbol)
        if missing:
            raise ValueError('no replay bars for: %s' % ', '.join(sorted(missing)))
        for symbol, bars in bars_by_symbol.items():
            if not bars or bars[-1][0] != unresolved[symbol]:
                raise ValueError('replay bars do not reach row date for %s: %s != %s' % (
                    symbol, bars[-1][0] if bars else None, unresolved[symbol]))
            states[symbol] = _replay_system_state(bars)
    for row in rows:
        row['system_state'] = states[row['sym']]
    temp = str(path) + '.tmp'
    try:
        with open(temp, 'w', encoding='utf-8-sig', newline='') as fh:
            writer = csv.DictWriter(fh, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.remove(temp)
    return dict(rows=len(rows), states=dict(collections.Counter(r['system_state'] for r in rows)),
                replayed=sorted(unresolved))

# ---------- 进度条 ----------
def bar(done, total, width=28):
    k = int(width * done / total) if total else width
    return '[%s%s] %d/%d %5.1f%%' % ('#' * k, '-' * (width - k), done, total, 100.0 * done / total)


def main():
    ap = argparse.ArgumentParser(
        description='每日增量同步 + 全市场状态表。不带参数：同步→引擎→出表→日报。'
    )
    ap.add_argument('--no-sync', action='store_true', help='跳过同步，直接用现有 bars')
    ap.add_argument('--limit', type=int, default=0, help='冒烟测试：只跑前 N 只')
    ap.add_argument('--status', action='store_true',
                    help='只查数据鲜度，不跑引擎（秒级返回）')
    ap.add_argument('--asof', default=None,
                    help='重建历史快照：把 K 线截到该日（YYYY-MM-DD）后跑引擎；隐含 --no-sync')
    ap.add_argument('--out-dir', default=None,
                    help='state/summary 输出目录；非默认目录时不写 last_run.json、不做 diff、不出日报')
    ap.add_argument('--repair-system-state', action='store_true',
                    help='仅用完整死波缓存 + 未覆盖标的定点重放修复已有 CSV 的 system_state')
    ap.add_argument('--snapshots-dir', default=os.path.join(ROOT, 'data', 'state', 'snapshots'),
                    help='E-1 快照/已死波段缓存目录')
    a = ap.parse_args()
    rebuild = bool(a.asof)
    if rebuild:
        a.no_sync = True
    custom_out = bool(a.out_dir)
    out_dir = a.out_dir or OUT

    # --asof：截断日合法性
    asof = None
    if rebuild:
        import datetime as _dt
        try:
            asof = _dt.date.fromisoformat(a.asof).isoformat()
        except ValueError:
            sys.exit('--asof 必须是 YYYY-MM-DD：%r' % a.asof)

    if a.repair_system_state:
        if not asof:
            ap.error('--repair-system-state requires --asof YYYY-MM-DD')
        target = os.path.join(out_dir, 'state_%s.csv' % asof)
        result = repair_system_state_csv(target, a.snapshots_dir)
        print('system_state repaired: rows=%d states=%s targeted_replay=%s' % (
            result['rows'], result['states'], result['replayed']))
        return

    # ── --status：快速鲜度报告 ──────────────────────────────────
    if a.status:
        import glob as _glob
        state_files = sorted(_glob.glob(os.path.join(OUT, 'state_*.csv')))
        state_date  = os.path.basename(state_files[-1])[len('state_'):-len('.csv')] if state_files else None
        tdx_rows    = read_day('sh', '000001') or []
        tdx_date    = fmt(tdx_rows[-1][0]) if tdx_rows else None
        print('=== MALF 数据鲜度 ===')
        print('state 最新日  :', state_date or '（无 state 文件）')
        print('市场末根（TDX）:', tdx_date  or '（读不到通达信日线）')
        if state_date and tdx_date:
            from datetime import date as _dt
            lag = (_dt.fromisoformat(tdx_date) - _dt.fromisoformat(state_date)).days
            if lag == 0:
                print('鲜度           : ✅ 已是最新交易日，可直接看报告')
            else:
                print(f'鲜度           : ⚠️  落后 {lag} 个日历日')
                print('                 运行 python lab/daily_state.py 更新')
        # 行业指数层（同花顺 881xxx）末根
        import csv as _csv
        _ind = os.path.join(ROOT, 'data', 'processed', 'history', 'industry_index', 'last_state.csv')
        ind_date = None
        if os.path.exists(_ind):
            with open(_ind, encoding='utf-8-sig', newline='') as f:
                _r = list(_csv.DictReader(f))
            ind_date = _r[0]['date'] if _r else None
        print('行业指数末根  :', ind_date or '（无行业指数截面）')
        if ind_date and tdx_date:
            from datetime import date as _dt
            ilag = (_dt.fromisoformat(tdx_date) - _dt.fromisoformat(ind_date)).days
            if ilag > 0:
                print('行业指数鲜度  : ⚠️  落后 %d 个日历日' % ilag)
                print('                 运行 python lab/fetch_industry_index.py --daily --expect-date %s，'
                      '再运行 python lab/industry_breadth.py' % tdx_date)
            else:
                print('行业指数鲜度  : ✅ 已是最新交易日')
        return

    t0 = time.time()

    sync_stat = None
    if not a.no_sync:
        sync_stat = sync()
    input_errors = []
    rows, syms = load_bars(a.limit, errors=input_errors, asof=asof)

    # AQ-11 C1：交易日历唯一来源（上证指数日线），供 gap_bars 审计字段
    cal_rows = read_day('sh', '000001') or []
    CAL_IDX = {r[0]: k for k, r in enumerate(cal_rows)}
    if not CAL_IDX:
        print('  警告：日历缺失，gap_bars 将写空')

    state, dead_small, dead_big = {}, [], []
    errors = [[e['symbol'], '%s: %s' % (e['error_class'], e['message'])]
              for e in input_errors]
    error_rows = list(input_errors)
    for n, s in enumerate(syms, 1):
        bars = rows[s]
        if len(bars) < 2:
            errors.append([s, 'too_short'])
            error_rows.append(dict(symbol=s, stage='filter', error_class='ShortHistory',
                                   message='fewer than 2 bars', source='BASE+DELTA'))
            continue
        try:
            H = [_px(b[2]) for b in bars]
            L = [_px(b[3]) for b in bars]
            ev, snaps_s, small_end = small_run(bars, return_state=True, prices=(H, L))
            SW = small_waves(ev)
            bigs, alive = big_run(H, L, SW)
            snaps_b = big_snaps(H, L, bigs, alive)
            if CAL_IDX:
                cg = cum_gap([b[0] for b in bars], CAL_IDX)
                attach_gap_bars(snaps_s, cg)
                attach_gap_bars(snaps_b, cg)
            for w in bigs:
                w['sym'], w['dd'] = s, bars[w['d']][0]
                w['final_span'] = big_final_span(w, snaps_b)
            last = len(bars) - 1
            sn, bn = snaps_s[last], snaps_b[last]
            # SW keeps the birth guard for big_run. The daily row needs today's confirmed guard.
            active = small_end['state']
            small_alive = dict(b=active['birth'], guard=active['guard']) if active is not None else None
            big_alive = alive if bn is not None else None
            state[s] = dict(date=bars[last][0], small=sn, big=bn,
                            system_state=big_system_state(bn, bigs + ([alive] if alive is not None else []), last),
                            bars=last + 1, small_wave=small_alive, big_wave=big_alive,
                             rel=None if (sn is None or bn is None) else layer_relation(sn, bn))
            # Publish both pools only after this symbol has completed both layers.
            for w in SW:
                if w.get('d') is not None:
                    w['sym'], w['dd'] = s, bars[w['d']][0]
                    dead_small.append(w)
            dead_big.extend(bigs)
        except Exception as e:                    # 单只失败不拖垮整批
            errors.append([s, '%s: %s' % (type(e).__name__, e)])
            error_rows.append(dict(symbol=s, stage='engine', error_class=type(e).__name__,
                                   message=str(e), source='daily_state'))
        if n % 50 == 0 or n == len(syms):
            print('\r  ' + bar(n, len(syms)) + '  %.0fs   ' % (time.time() - t0), end='', flush=True)
    print(flush=True)
    if not state:
        os.makedirs(out_dir, exist_ok=True)
        error_name = 'errors_no_output.csv'
        with open(os.path.join(out_dir, error_name), 'w', encoding='utf-8-sig', newline='') as f:
            w = csv.DictWriter(f, fieldnames=ERROR_COLS)
            w.writeheader()
            w.writerows(error_rows)
        print('没有可处理标的，错误账本：%s' % os.path.join(out_dir, error_name))
        return

    last_date = max(v['date'] for v in state.values())
    ps, pb = ExpandingPool(dead_small, 'n'), ExpandingPool(dead_big, 'cnt')
    pool_s = {d: ps.before(last_date, d) for d in ('UP', 'DN')}
    pool_b = {d: pb.before(last_date, d) for d in ('UP', 'DN')}

    # The current classification workbook has no historical membership intervals.
    cls = {} if rebuild else read_classification()
    recs, stale_dates = [], collections.Counter()
    for s in sorted(state):
        st = state[s]
        sn, bn, rel = st['small'], st['big'], st['rel']
        c = cls.get(suffix(s), ('', '', ''))
        rec = dict(sym=s, name=c[0], ind1=c[1], ind2=c[2], date=st['date'], bars=st['bars'],
                   system_state=st['system_state'])
        if sn is None:
            rec.update(small_phase='', small_dir='', small_n='', small_nsw='', small_age='',
                       small_pct_n='', small_pct_span='', small_gap_bars='')
        else:
            rec.update(small_phase=sn['phase'], small_dir=sn['dir'], small_n=sn['n'],
                       small_nsw=sn['no_new_span'], small_age=sn.get('wave_age'),
                       small_pct_n=pct(pool_s[sn['dir']][0], sn['n']),
                       small_pct_span=pct(pool_s[sn['dir']][1], sn['no_new_span']),
                       small_gap_bars=sn.get('gap_bars'))
        if bn is None:
            rec.update(big_phase='', big_dir='', big_cnt='', big_nsw='', big_age='',
                       big_pct_cnt='', big_pct_span='', big_gap_bars='')
        else:
            rec.update(big_phase=bn['phase'], big_dir=bn['dir'], big_cnt=bn['n'],
                       big_nsw=bn['no_new_span'], big_age=bn.get('wave_age'),
                       big_pct_cnt=pct(pool_b[bn['dir']][0], bn['n']),
                       big_pct_span=pct(pool_b[bn['dir']][1], bn['no_new_span']),
                       big_gap_bars=bn.get('gap_bars'))
        rec.update(identity_fields(s, rows[s], st['small_wave'], st['big_wave']))
        rec.update(rel='' if rel is None else rel['rel'],
                   stale=0 if st['date'] == last_date else 1,
                   small_below_big_high='' if rel is None or rel['small_below_big_high'] is None
                   else int(rel['small_below_big_high']),
                   processed=1, note='' if st['date'] == last_date else 'no_bar_' + st['date'])
        if rec['stale']:
            stale_dates[st['date']] += 1
        recs.append(rec)

    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, 'state_%s.csv' % last_date)
    keys = list(recs[0].keys())
    error_name = 'errors_%s.csv' % last_date
    with open(os.path.join(out_dir, error_name), 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=ERROR_COLS)
        w.writeheader()
        w.writerows(error_rows)
    with open(os.path.join(out_dir, 'input_manifest.json'), 'w', encoding='utf-8') as f:
        json.dump({
            'schema_version': 'malf-input-manifest-v1',
            'eye': 'left',
            'asof': last_date,
            'source': [BASE, DELTA],
            'timeframe': 'D1',
            'symbol_format': 'legacy_raw_sym_in_state; canonical suffix in myeye normalize',
            'bar_fields': ['date', 'open', 'high', 'low', 'close'],
            'price_policy': 'hfq_x100_halfup_v1',
            'universe': len(syms),
            'processed_rows': len(recs),
            'error_rows': len(error_rows),
            'error_file': error_name,
            'state_fields': keys,
        }, f, ensure_ascii=False, indent=1)
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(recs)

    def q(vals, p):
        v = sorted(vals)
        return v[int(p * (len(v) - 1))] if v else None

    # 每日状态迁移 diff（与上一份 state_*.csv 逐只比对；失败不拖垮主流程）
    diff_stat = None
    if not custom_out:
        try:
            sys.path.insert(0, os.path.join(ROOT, 'lab'))
            from daily_diff import write_diff
            diff_stat = write_diff(path, OUT, verbose=False)
        except Exception as e:
            print('   diff 跳过：%s: %s' % (type(e).__name__, e))

    fresh = [r for r in recs if r['stale'] == 0]
    ages_b = [r['big_age'] for r in fresh if isinstance(r['big_age'], int)]
    ages_s = [r['small_age'] for r in fresh if isinstance(r['small_age'], int)]
    summary = dict(
        date=last_date, generated=time.strftime('%Y-%m-%d %H:%M:%S'),
        stocks=len(recs), fresh=len(fresh), stale=len(recs) - len(fresh),
        errors=errors[:20], error_n=len(errors), error_file=error_name,
        sync=sync_stat,
        big=dict(alive=len(ages_b),
                 dir=dict(collections.Counter(r['big_dir'] for r in fresh if r['big_dir'])),
                 phase=dict(collections.Counter(r['big_phase'] for r in fresh if r['big_phase'])),
                 gap_bars_gt0=sum(1 for r in fresh
                                  if isinstance(r.get('big_gap_bars'), int) and r['big_gap_bars'] > 0),
                 age=dict(p25=q(ages_b, .25), median=q(ages_b, .5), p75=q(ages_b, .75),
                          p90=q(ages_b, .9), max=max(ages_b) if ages_b else None)),
        small=dict(alive=len(ages_s),
                   phase=dict(collections.Counter(r['small_phase'] for r in fresh if r['small_phase'])),
                   age=dict(median=q(ages_s, .5), p90=q(ages_s, .9), max=max(ages_s) if ages_s else None)),
        rel=dict(collections.Counter(r['rel'] for r in fresh if r['rel'])),
        stale_dates=dict(stale_dates.most_common(6)),
        pools=dict(small_dead=len(dead_small), big_dead=len(dead_big)),
        diff=diff_stat,
        elapsed_s=round(time.time() - t0, 1),
        universe=len(syms), csv_rows=len(recs),
        asof=asof,
    )
    with open(os.path.join(out_dir, 'summary_%s.json' % last_date), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    if not custom_out and not rebuild:   # 重建快照不冒充「最近一次运行」回执
        with open(os.path.join(OUT, 'last_run.json'), 'w', encoding='utf-8') as f:
            json.dump(summary, f, ensure_ascii=False, indent=1)

    # 控制台回执（给人看的四块）
    print('\n== 回执 ==')
    print('处理：%d/%d 已处理，错误 %d；末根 %s；耗时 %.0fs'
          % (len(recs), len(syms), len(errors), last_date, time.time() - t0))
    print('当日有效：%d / 停牌或无新根：%d（最近停牌日 %s）'
          % (len(fresh), len(recs) - len(fresh),
             ', '.join('%s×%d' % (d, n) for d, n in stale_dates.most_common(3)) or '—'))
    if ages_b:
        print('大波段：活 %d；方向 %s；三态 %s'
              % (len(ages_b), dict(summary['big']['dir']), dict(summary['big']['phase'])))
        print('大波段年龄：中位 %d 根 / P90 %d / 最长 %d'
              % (summary['big']['age']['median'], summary['big']['age']['p90'], summary['big']['age']['max']))
    print('两层关系：%s' % dict(summary['rel']))
    if diff_stat:
        print('今日变化：%d 只（%s）；大波段换向 %s'
              % (diff_stat['changed_symbols'],
                 '，'.join('%s %d' % (k, v) for k, v in diff_stat['by_field'].items()),
                 dict(diff_stat['big_dir_turns']) or '—'))
    print('-> %s' % path)
    if rebuild:
        print('（重建快照：K 线截到 %s，事后重建，非当日实跑；summary 含 asof 字段）' % asof)

    # ── 自动生成每日结构报告（写入 reports/YYYY/MM/WXX/YYYY-MM-DD/）──────────────
    if custom_out:
        return
    try:
        from malf_report_builder import build_daily, available_state_dates
        all_dates = available_state_dates()
        prev_date = None
        older = [d for d in all_dates if d < last_date]
        if older:
            prev_date = older[-1]
        out_dir = build_daily(last_date, prev_date)
        print('日报 -> %s' % out_dir)
    except Exception as e:
        import traceback
        print('   日报生成跳过：%s: %s' % (type(e).__name__, e))
        traceback.print_exc()

if __name__ == '__main__':
    main()
