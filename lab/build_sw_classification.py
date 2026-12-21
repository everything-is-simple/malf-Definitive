# -*- coding: utf-8 -*-
"""把申万宏源研究所官网公开的两份行业分类 xls 转成左眼三个脚本读取的分类表。

来源（申万宏源研究所官网文件目录，无需登录）：
- StockClassifyUse_stock.xls：每只股票的行业变更历史（股票代码 / 计入日期 / 行业代码 / 更新日期）
- SwClassCode_2021.xls：行业代码表（行业代码 / 一级 / 二级 / 三级）
  https://www.swsresearch.com/swindex/pdf/SwClass2021/

取每只股票“计入日期”最新的一行作为当前分类，按行业代码表展开成一 / 二 / 三级行业名称；
公司简称取本机通达信的代码名称表（官网两份 xls 都没有名称列），查不到的留空。

输出版式与官网下载中心的“最新个股申万行业分类(完整版)”一致（A 交易所 / B 行业代码 /
C 股票代码 / D 公司简称 / E 一级 / F 二级 / G 三级），读取脚本不用改解析逻辑，只改路径。

用法：.venv/Scripts/python.exe lab/build_sw_classification.py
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
import datetime
import json
import os
import re
import sys

import xlrd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF_DIR = _fx_ref(r'I:\trading-reference\申万行业分类')
# 官网原件按下载日另存，不覆盖目录里的旧文件
OFFICIAL_TAG = '官网_20261204'
HIST = os.path.join(REF_DIR, f'StockClassifyUse_stock_{OFFICIAL_TAG}.xls')
CODE_TABLE = os.path.join(REF_DIR, f'SwClassCode_2021_{OFFICIAL_TAG}.xls')
TDX = r'D:\new_tdx64\T0002\hq_cache'
OUT_NAME_PREFIX = '申万行业分类2021-当前分类-由官网两份xls生成-截至'
STOCK_CODE = re.compile(r'^(60|68|69|00|30|43|83|87|92)\d{4}$')
NS = '申万行业分类标准（2021版）'


def suffix(sym):
    if sym.startswith(('60', '68', '69')):
        return sym + '.SH'
    if sym.startswith(('43', '83', '87', '92')):
        return sym + '.BJ'
    return sym + '.SZ'


def tdx_names():
    """代码.市场 -> 公司简称。通达信名称表里代码后紧跟一串零字节，再是 GBK 名称。"""
    pat = re.compile(rb'(?<![0-9])([0-9]{6})\x00+([^\x00]{2,16}?)\x00')
    out = {}
    for name, market in (('shs.tnf', 'SH'), ('szs.tnf', 'SZ'), ('bjs.tnf', 'BJ')):
        path = os.path.join(TDX, name)
        if not os.path.exists(path):
            continue
        for m in pat.finditer(open(path, 'rb').read()):
            text = m.group(2).decode('gbk', errors='ignore').strip()
            if text and all(ch.isprintable() for ch in text):
                out.setdefault(m.group(1).decode() + '.' + market, text)
    return out


def legacy_names():
    """旧分类表（官网下载中心完整版，2025-10）里的简称：代码.市场 -> 简称。只作退市股的名称兜底。"""
    import xml.etree.ElementTree as ET
    import zipfile
    path = os.path.join(REF_DIR, '最新个股申万行业分类(完整版-截至7月末).xlsx')
    if not os.path.exists(path):
        return {}
    ns = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
    z = zipfile.ZipFile(path)
    shared = [''.join(t.text or '' for t in si.iter(ns + 't'))
              for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall(ns + 'si')]
    out = {}
    for row in ET.fromstring(z.read('xl/worksheets/sheet1.xml')).iter(ns + 'row'):
        cells = {}
        for c in row.findall(ns + 'c'):
            col = ''.join(ch for ch in (c.get('r') or '') if ch.isalpha())
            v = c.find(ns + 'v')
            cells[col] = '' if v is None else (shared[int(v.text)] if c.get('t') == 's' else v.text)
        code, short = cells.get('C', '').strip(), cells.get('D', '').strip()
        if code.endswith(('.SH', '.SZ', '.BJ')) and short and short != '#NAME?':
            out[code] = short
    return out


def build():
    if not (os.path.exists(HIST) and os.path.exists(CODE_TABLE)):
        sys.exit(f'缺少官网文件：{HIST} 或 {CODE_TABLE}')

    wb = xlrd.open_workbook(CODE_TABLE)
    sh = wb.sheet_by_index(0)
    names = {}
    for r in range(1, sh.nrows):
        code, l1, l2, l3 = (str(v).strip() for v in sh.row_values(r)[:4])
        if code:
            names[code.zfill(6)] = (l1, l2, l3)

    wb = xlrd.open_workbook(HIST)
    sh = wb.sheet_by_index(0)
    # 每只股票取“计入日期”最新且行业代码能在代码表里查到的一行；
    # 查不到代码的行（旧版代码等）跳过，不到万不得已不用
    latest, asof, skipped = {}, None, set()
    for r in range(1, sh.nrows):
        row = sh.row_values(r)
        if not row[0]:
            continue
        code = str(row[0]).split('.')[0].zfill(6)
        start = xlrd.xldate_as_datetime(float(row[1]), wb.datemode).date() if row[1] not in ('', None) else None
        upd = xlrd.xldate_as_datetime(float(row[3]), wb.datemode).date() if row[3] not in ('', None) else None
        if upd and (asof is None or upd > asof):
            asof = upd
        if start is None:
            continue
        ind = str(row[2]).split('.')[0].zfill(6)
        if ind not in names:
            skipped.add((code, ind))
            continue
        if code not in latest or start >= latest[code][0]:
            latest[code] = (start, ind)

    tdx = tdx_names()
    legacy = legacy_names()
    records, missing_name, legacy_name = [], 0, 0
    for code in sorted(latest):
        if not STOCK_CODE.match(code):
            continue
        key = suffix(code)
        short = tdx.get(key, '') or legacy.get(key, '')
        if not short:
            missing_name += 1
        elif key not in tdx:
            legacy_name += 1
        l1, l2, l3 = names[latest[code][1]]
        records.append(('A股', latest[code][1], key, short, l1, l2, l3))
    records.sort(key=lambda x: (x[1], x[2]))
    no_valid = sorted({c for c, _ in skipped} - set(latest))

    asof_text = asof.strftime('%Y%m%d') if asof else '未知'
    name = f'{OUT_NAME_PREFIX}{asof_text}.xlsx'
    header = ('交易所', '行业代码', '股票代码', '公司简称', '新版一级行业', '新版二级行业', '新版三级行业')
    out_dir, note = REF_DIR, ''
    if not _try_write_xlsx(os.path.join(REF_DIR, name), header, records):
        # 某些运行环境不允许本解释器写参考目录：先落到数据目录，再由调用方复制过去
        out_dir = os.path.join(ROOT, 'data', 'processed', 'history', 'sw_classification')
        os.makedirs(out_dir, exist_ok=True)
        _try_write_xlsx(os.path.join(out_dir, name), header, records)
        note = f'无法写入 {REF_DIR}，已落到 {out_dir}；请复制到参考目录'
    out = os.path.join(out_dir, name)
    meta_path = os.path.join(out_dir, f'{OUT_NAME_PREFIX}{asof_text}.json')
    if note:
        print(note + '；来源记录同目录，请一并复制')

    levels = {k: len({v[i] for v in names.values() if v[i]}) for i, k in enumerate(('l1', 'l2', 'l3'))}
    meta = {
        'source': NS,
        'source_dir': 'https://www.swsresearch.com/swindex/pdf/SwClass2021/',
        'inputs': [os.path.basename(HIST), os.path.basename(CODE_TABLE)],
        'asof': asof_text, 'rows': len(records),
        'stocks_without_valid_code': no_valid,
        'missing_name': missing_name, 'legacy_name': legacy_name, 'industry_counts': levels,
        'name_source': '本机通达信代码名称表（hq_cache/shs.tnf、szs.tnf、bjs.tnf）；通达信没有的沿用旧表简称',
        'generated': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'output': name,
    }
    with open(meta_path, 'w', encoding='utf-8') as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=1)
    print(json.dumps(meta, ensure_ascii=False, indent=1))
    return out


def _try_write_xlsx(path, header, records) -> bool:
    """手写最小的 xlsx（共享字符串 + 单张表），结构与官网完整版一致，读取脚本不用改。"""
    import zipfile
    from xml.sax.saxutils import escape
    if not os.access(os.path.dirname(path), os.W_OK):
        return False
    shared, index = [], {}
    for row in [header] + [tuple(r) for r in records]:
        for text in row:
            if text not in index:
                index[text] = len(shared)
                shared.append(text)

    def col(i):
        return chr(ord('A') + i)

    lines = []
    for n, row in enumerate([header] + [tuple(r) for r in records], start=1):
        cells = ''.join(f'<c r="{col(i)}{n}" t="s"><v>{index[text]}</v></c>' for i, text in enumerate(row))
        lines.append(f'<row r="{n}">{cells}</row>')
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
           f'<worksheet xmlns="{ns}"><sheetData>' + ''.join(lines) + '</sheetData></worksheet>')
    strings = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
               f'<sst xmlns="{ns}" count="{len(shared)}" uniqueCount="{len(shared)}">'
               + ''.join(f'<si><t>{escape(s)}</t></si>' for s in shared) + '</sst>')
    workbook = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
                f'<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                '<sheets><sheet name="申万行业分类" sheetId="1" r:id="rId1"/></sheets></workbook>')
    types = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
             '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="xml" ContentType="application/xml"/>'
             '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
             '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
             '<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
             '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '</Relationships>')
    wb_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
               '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
               '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
               '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" Target="sharedStrings.xml"/>'
               '</Relationships>')
    try:
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
            z.writestr('[Content_Types].xml', types)
            z.writestr('_rels/.rels', rels)
            z.writestr('xl/workbook.xml', workbook)
            z.writestr('xl/_rels/workbook.xml.rels', wb_rels)
            z.writestr('xl/worksheets/sheet1.xml', xml)
            z.writestr('xl/sharedStrings.xml', strings)
    except PermissionError:
        return False
    return True


if __name__ == '__main__':
    print('->', build())
