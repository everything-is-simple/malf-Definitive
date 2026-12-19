# -*- coding: utf-8 -*-
"""用本机通达信数据补 2025–2026 的日线（后复权口径与 bars_all.csv 完全一致）。

数据源（全部本地，不联网）：
  D:\\new_tdx64\\vipdoc\\{sh,sz,bj}\\lday\\*.day   日线原始（未复权，价=分）
  D:\\new_tdx64\\T0002\\hq_cache\\gbbq               除权除息（通达信加密库，pytdx 解密）

口径（与 bars_all.csv 实测一致，逐股校验见 --verify）：
  后复权价(t) = 原始价(t) × F(t)，F(t) = 常数 × Π_{除权日 e > t} m_e
  m_e = P_prev × (10 + 送股 + 配股) / (10 × P_prev − 分红 + 配股价 × 配股)
  （分红/送股/配股均「每 10 股」口径，P_prev = 除权日前一交易日原始收盘）

接缝处理：取 bars_all.csv 最后一日（通常 2024-12-31）的复权比作为常数，
只叠加该日之后的除权事件 → 接缝严格连续，2025–2026 的除权一个不漏。

输出：
  data/raw/bars_ext_2025_2026.csv   新增段（symbol,date,open,high,low,close）
  data/raw/bars_all_2026.csv        全量拼接（bars_all.csv + 新增段），可直接喂引擎
  data/processed/tdx_ext_report.json

用法：
  python lab/build_bars_tdx.py --verify
  python lab/build_bars_tdx.py --build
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
import argparse
import csv
import json
import os
import struct
import sys

GBBQ = r'D:\new_tdx64\T0002\hq_cache\gbbq'
VIP = r'D:\new_tdx64\vipdoc'
ROOT = _fx(r'I:\malf-Definitive')
BARS_ALL = os.path.join(ROOT, 'data', 'raw', 'bars_all.csv')
OUT_EXT = os.path.join(ROOT, 'data', 'raw', 'bars_ext_2025_2026.csv')
OUT_ALL = os.path.join(ROOT, 'data', 'raw', 'bars_all_2026.csv')
REPORT = os.path.join(ROOT, 'data', 'processed', 'tdx_ext_report.json')


def load_gbbq():
    try:
        from pytdx.reader.gbbq_reader import GbbqReader
    except ImportError:
        sys.path.insert(0, os.path.join(sys.prefix, 'Lib', 'site-packages'))
        from pytdx.reader.gbbq_reader import GbbqReader
    df = GbbqReader().get_df(GBBQ)
    ev = {}
    for _, r in df[df['category'] == 1].iterrows():
        code = str(r['code']).zfill(6)
        d = int(r['datetime'])
        if d < 19000101:
            continue
        h, p, s, k = (float(r['hongli_panqianliutong']), float(r['peigujia_qianzongguben']),
                      float(r['songgu_qianzongguben']), float(r['peigu_houzongguben']))
        ev.setdefault(code, []).append((d, h, p, s, k))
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
        d, o, h, l, c, _amt, _v, _ = struct.unpack('<iiiiifii', b[i * 32:(i + 1) * 32])
        if d < 19900101 or c <= 0:
            continue
        rows.append((d, o / 100.0, h / 100.0, l / 100.0, c / 100.0))
    return rows


def mult(p_prev, h, p, s, k):
    """单次除权事件的复权乘子（后复权口径，自后向前乘）。"""
    den = 10.0 * p_prev - h + p * k
    if den <= 0 or p_prev <= 0:
        return 1.0
    return p_prev * (10.0 + s + k) / den


def factor_series(dates, closes, events):
    """F(t) = Π_{除权日 e ≤ t} m_e，锚在序列起点（F=1）。O(n+e)。

    注意方向：后复权的复权比随时间是「只升不降」的台阶（每遇除权抬一次），
    所以是自前向后的累乘，不是自后向前。这是 2020–2024 段实测确认的口径。
    """
    n = len(dates)
    f = [1.0] * n
    cur = 1.0
    j = 0
    for i in range(n):
        while j < len(events) and events[j][0] <= dates[i]:
            e = events[j]
            p_prev = closes[i - 1] if i > 0 else closes[0]
            cur *= mult(p_prev, e[1], e[2], e[3], e[4])
            j += 1
        f[i] = cur
    return f


def load_bars_all():
    by_sym = {}
    order = []
    with open(BARS_ALL, encoding='utf-8') as fh:
        rd = csv.reader(fh)
        next(rd)
        for row in rd:
            sym = row[0]
            if sym not in by_sym:
                by_sym[sym] = []
                order.append(sym)
            by_sym[sym].append((int(row[1].replace('-', '')), float(row[2]), float(row[3]),
                                float(row[4]), float(row[5])))
    # bars_all.csv 内部并非严格按日期升序，这里统一排序，接缝取「最大共同日」
    for s in by_sym:
        by_sym[s].sort()
    return order, by_sym


def sym_to_tdx(sym):
    if sym.endswith('.SH'):
        return 'sh', sym[:-3]
    if sym.endswith('.BJ'):
        return 'bj', sym[:-3]
    return 'sz', sym


def _raw_ctx(mkt, code):
    raw = read_day(mkt, code)
    if not raw:
        return None
    rawc = {d: c for d, _o, _h, _l, c in raw}
    return raw, rawc


def verify(gb, order, by_sym):
    """逐股核对：bars_all 复权比 f(t) 是否等于 常数 × Π_{e>t} m_e。"""
    checked = eq = 0
    bad = []
    for sym in order:
        rows = by_sym[sym]
        mkt, code = sym_to_tdx(sym)
        ctx = _raw_ctx(mkt, code)
        if not ctx:
            continue
        raw, rawc = ctx
        dates = [d for d, _o, _h, _l, _c in raw]
        closes = [c for _d, _o, _h, _l, c in raw]
        ev = [e for e in gb.get(code, []) if e[0] > dates[0]]
        if not ev:
            continue
        F = factor_series(dates, closes, ev)
        pos = {d: i for i, d in enumerate(dates)}
        ratios = [(c / rawc[d], F[pos[d]]) for d, _o, _h, _l, c in rows
                  if d in pos and rawc.get(d, 0) > 0]
        if len(ratios) < 30:
            continue
        checked += 1
        cand = ratios[-1][0] / ratios[-1][1]
        worst = max(abs(r / (cand * f) - 1.0) for r, f in ratios)
        if worst < 2e-3:
            eq += 1
        else:
            bad.append([sym, round(worst, 5)])
    return {'checked': checked, 'consistent': eq,
            'rate': round(eq / checked, 4) if checked else 0.0,
            'worst_examples': bad[:12]}


def build(gb, order, by_sym):
    ext_rows = []
    no_local, no_overlap = [], []
    events_after_seam = 0
    for sym in order:
        mkt, code = sym_to_tdx(sym)
        rows = by_sym[sym]
        ctx = _raw_ctx(mkt, code)
        if not ctx:
            no_local.append(sym)
            continue
        raw, rawc = ctx
        dates = [d for d, _o, _h, _l, _c in raw]
        closes = [c for _d, _o, _h, _l, c in raw]
        j = len(rows) - 1
        while j >= 0 and rows[j][0] not in rawc:
            j -= 1
        if j < 0:
            no_overlap.append(sym)
            continue
        seam_d, _lo, _lh, _ll, seam_c = rows[j]
        ratio = seam_c / rawc[seam_d]
        ev = gb.get(code, [])
        events_after_seam += len([e for e in ev if e[0] > seam_d])
        if ev:
            F = factor_series(dates, closes, ev)
        else:
            F = [1.0] * len(dates)
        pos = {d: i for i, d in enumerate(dates)}
        f_seam = F[pos[seam_d]] if seam_d in pos else 1.0
        for d, o, h, l, c in raw:
            if d <= seam_d:
                continue
            r = ratio * (F[pos[d]] / f_seam if d in pos and f_seam else 1.0)
            ext_rows.append((sym, d, o * r, h * r, l * r, c * r))
    return ext_rows, {'ext_rows': len(ext_rows), 'no_local_day': no_local[:20],
                      'no_local_day_n': len(no_local), 'no_overlap': no_overlap[:20],
                      'no_overlap_n': len(no_overlap),
                      'events_after_seam': events_after_seam}


def _fmt(d):
    return '%04d-%02d-%02d' % (d // 10000, (d // 100) % 100, d % 100)


def write_ext(ext_rows):
    with open(OUT_EXT, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['symbol', 'date', 'open', 'high', 'low', 'close'])
        for sym, d, o, h, l, c in ext_rows:
            w.writerow([sym, _fmt(d), repr(o), repr(h), repr(l), repr(c)])


def write_all(order, by_sym, ext_rows):
    ext = {}
    for sym, d, o, h, l, c in ext_rows:
        ext.setdefault(sym, []).append((d, o, h, l, c))
    with open(OUT_ALL, 'w', encoding='utf-8', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['symbol', 'date', 'open', 'high', 'low', 'close'])
        for sym in order:
            for d, o, h, l, c in sorted(by_sym[sym]):
                w.writerow([sym, _fmt(d), repr(o), repr(h), repr(l), repr(c)])
            for d, o, h, l, c in sorted(ext.get(sym, [])):
                w.writerow([sym, _fmt(d), repr(o), repr(h), repr(l), repr(c)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--build', action='store_true')
    ap.add_argument('--verify', action='store_true')
    a = ap.parse_args()
    print('读取 gbbq ...', flush=True)
    gb = load_gbbq()
    print('  除权事件覆盖股票：%d' % len(gb), flush=True)
    print('读取 bars_all.csv ...', flush=True)
    order, by_sym = load_bars_all()
    print('  symbols：%d、行数：%d' % (len(order), sum(len(v) for v in by_sym.values())), flush=True)
    v = verify(gb, order, by_sym)
    print('复权口径校验：%d/%d 一致（%.2f%%）  偏差样例 %s'
          % (v['consistent'], v['checked'], 100 * v['rate'], v['worst_examples'][:5]), flush=True)
    report = {'verify': v}
    if a.build:
        print('生成新增段 ...', flush=True)
        ext, stat = build(gb, order, by_sym)
        write_ext(ext)
        print('拼接全量 ...', flush=True)
        write_all(order, by_sym, ext)
        report['build'] = stat
        print('新增段 %d 行；无本地文件 %d；无重叠 %d；接缝后除权事件 %d'
              % (stat['ext_rows'], stat['no_local_day_n'], stat['no_overlap_n'],
                 stat['events_after_seam']), flush=True)
    os.makedirs(os.path.dirname(REPORT), exist_ok=True)
    json.dump(report, open(REPORT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
