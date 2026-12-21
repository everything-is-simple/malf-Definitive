# -*- coding: utf-8 -*-
"""行业层截面：把"当根活着的大波段方向"按申万一级归堆。

不预测，只做截面描述：今天每个一级行业里，活大波段向上的占多少。
输入：申万个股分类 xlsx（stdlib 解 zip+xml）、引擎全长输出 _diag_history/percentile_first.json
输出：data/processed/history/industry_snapshot.json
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
import json
import os
import statistics
import zipfile
import xml.etree.ElementTree as ET

ROOT = _fx(r'I:\malf-Definitive')
XLSX = _fx_ref(r'I:\trading-reference\申万行业分类\申万行业分类2021-当前分类-由官网两份xls生成-截至20261204.xlsx')
ENGINE = os.path.join(ROOT, 'data', 'processed', '_diag_history', 'percentile_first.json')
OUT = os.path.join(ROOT, 'data', 'processed', 'history', 'industry_snapshot.json')
NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'


def read_xlsx_rows(path):
    """按单元格引用（A/B/C…）解析，避免行内列位错位；返回 [(code, l1, l2)]。"""
    z = zipfile.ZipFile(path)
    shared = [''.join(t.text or '' for t in si.iter(NS + 't'))
              for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall(NS + 'si')]
    sheet = ET.fromstring(z.read('xl/worksheets/sheet1.xml'))
    rows = []
    for row in sheet.iter(NS + 'row'):
        cells = {}
        for c in row.findall(NS + 'c'):
            ref = c.get('r') or ''
            col = ''.join(ch for ch in ref if ch.isalpha())
            v = c.find(NS + 'v')
            cells[col] = '' if v is None else (shared[int(v.text)] if c.get('t') == 's' else v.text)
        rows.append(cells)
    return rows


def suffix(code):
    c = code.split('.')[0]
    if c.startswith(('60', '68', '69')):
        return c + '.SH'
    if c.startswith(('43', '83', '87', '92')):
        return c + '.BJ'
    return c + '.SZ'


def main():
    rows = read_xlsx_rows(XLSX)
    codes = {}
    cur1 = cur2 = ''
    for cells in rows[1:]:
        code = cells.get('C', '').strip()
        l1 = cells.get('E', '').strip()
        l2 = cells.get('F', '').strip()
        cur1, cur2 = l1 or cur1, l2 or cur2
        if code.endswith(('.SH', '.SZ', '.BJ')):
            codes.setdefault(code, (cur1, cur2))

    m = json.load(open(ENGINE, encoding='utf-8'))
    alive = m['alive_big']
    groups = {}
    unmapped = 0
    for w in alive:
        sym = suffix(w['sym'])
        ind = codes.get(sym)
        if not ind or not ind[0]:
            unmapped += 1
            continue
        g = groups.setdefault(ind[0], {'n': 0, 'up': 0, 'nsw': [], 'second': set()})
        g['n'] += 1
        g['up'] += 1 if w['dir'] == 'UP' else 0
        g['nsw'].append(w['nsw'])
        g['second'].add(ind[1])

    out = []
    for name, g in groups.items():
        out.append({
            'industry': name,
            'alive': g['n'],
            'up_share_pct': round(100.0 * g['up'] / g['n'], 1),
            'nsw_median': statistics.median(g['nsw']),
            'second_n': len(g['second']),
        })
    out.sort(key=lambda x: -x['up_share_pct'])
    res = {'as_of': 'last bar of _diag_history (2026-11-27)', 'alive_total': len(alive),
           'mapped': len(alive) - unmapped, 'unmapped': unmapped, 'industries': len(out),
           'table': out}
    json.dump(res, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    print('活大波段 %d 只，映射成功 %d，未映射 %d，一级行业 %d 个'
          % (len(alive), len(alive) - unmapped, unmapped, len(out)))
    print('%-8s %5s %6s %6s %5s' % ('一级行业', '活波段', '向上%', '停涨中位', '二级数'))
    for r in out:
        print('%-10s %5d %6.1f %7.0f %5d' % (r['industry'], r['alive'], r['up_share_pct'],
                                              r['nsw_median'], r['second_n']))


if __name__ == '__main__':
    main()
