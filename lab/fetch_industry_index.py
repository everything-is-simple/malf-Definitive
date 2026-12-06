# -*- coding: utf-8 -*-
"""行业指数（同花顺一级 881xxx）：取 5 年日线 + 拼成 MALF 输入。

两种用法：

1. 指定窗口取数（默认）：只写取回的数据，不拼接。
   python lab/fetch_industry_index.py --start 2021-12-07 --end 2026-12-04 --out-csv <新文件>

2. 日更模式（--daily）：每日滚动更新，供定时任务调用。
   python lab/fetch_industry_index.py --daily --expect-date 2026-12-04
   - 窗口 = 服务允许的最近 5 个日历年（加 15 天余量），终点 = 今天
   - 新取数据接在旧滚动文件头部之后，写回滚动文件 bars_industry_881_current.csv
   - 带 --expect-date 时，若滚动文件末根已到该日则不取数，直接返回
   - 数据源会事后修订历史开盘/最高/最低；每次把重叠段的差异数写进 meta 并打印

输出：
  data/external/hithink/<out-prefix>NN.json   原始批次（每次覆盖）
  data/raw/history/industry_index/bars_industry_881*.csv   symbol,date,open,high,low,close
  data/raw/history/industry_index/meta*.json

文件身份：
  bars_industry_881.csv            首次建库文件（2021-11-28 ~ 2026-11-27），不再更新，只当滚动文件的头部种子
  bars_industry_881_current.csv    滚动文件，日更模式读写这一份（引擎的默认输入）

口径注意：hithink 指数历史只给最近 5 个日历年；无复权概念（指数本身不除权）。
"""
import collections
import csv
import datetime as dt
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXT = os.path.join(ROOT, 'data', 'external', 'hithink')
CAT = os.path.join(EXT, 'index_industry_catalog.json')
OUTDIR = os.path.join(ROOT, 'data', 'raw', 'history', 'industry_index')
CSV_OUT = os.path.join(OUTDIR, 'bars_industry_881.csv')
META = os.path.join(OUTDIR, 'meta.json')
DAILY_CSV = os.path.join(OUTDIR, 'bars_industry_881_current.csv')
DAILY_META = os.path.join(OUTDIR, 'meta_current.json')
BATCH = 10
# 服务只给最近 5 个日历年；实测 2026-12-06 时 2021-11-28 被拒、2021-12-07 可取，
# 即窗口下限在「今天 - 5 年」之后若干天内。多让 15 天，确保请求不被拒。
WINDOW_MARGIN_DAYS = 15
FIELDS = ['symbol', 'date', 'open', 'high', 'low', 'close']

# Windows 下 hithink-finance 是 .cmd 垫片，subprocess 直接调不起；改走 node 入口
CMD = shutil.which('hithink-finance') or shutil.which('hithink-finance.cmd')
PKG = os.path.join(os.path.dirname(CMD), 'node_modules', '@hithink-tech', 'hithink-finance-cli',
                   'dist', 'cli', 'main.js')


def cli(args):
    return subprocess.run(['node', PKG] + args, capture_output=True, text=True,
                          encoding='utf-8', errors='replace')


def ms(y, m, d):
    return int(dt.datetime(y, m, d, tzinfo=dt.timezone.utc).timestamp() * 1000)


def daily_start(today=None):
    """日更模式的窗口起点：今天 - 5 年 + 余量。"""
    today = today or dt.date.today()
    try:
        base = today.replace(year=today.year - 5)
    except ValueError:                      # 2 月 29 日
        base = today.replace(year=today.year - 5, day=28)
    return base + dt.timedelta(days=WINDOW_MARGIN_DAYS)


def read_rows(path):
    with open(path, encoding='utf-8', newline='') as f:
        return [tuple(r[k] for k in FIELDS) for r in csv.DictReader(f)]


def stitch(prev_rows, new_rows):
    """旧文件的头部（早于新取数据首日的行）+ 新取数据。返回 (行, 统计)。"""
    if not new_rows:
        raise ValueError('新取数据为空，不拼接')
    first = min(r[1] for r in new_rows)
    head = [r for r in prev_rows if r[1] < first]
    rows = head + list(new_rows)
    rows.sort(key=lambda t: (t[0], t[1]))
    keys = {(r[0], r[1]) for r in rows}
    if len(keys) != len(rows):
        raise ValueError('拼接后出现重复 (symbol, date)')
    return rows, dict(head_rows=len(head), first_new=first)


def compare_overlap(prev_rows, new_rows):
    """新取数据与旧文件在相同 (symbol, date) 上的差异统计。"""
    old = {(r[0], r[1]): r for r in prev_rows}
    n = revised = only_new = 0
    maxdiff = 0.0
    for r in new_rows:
        o = old.get((r[0], r[1]))
        if o is None:
            only_new += 1
            continue
        n += 1
        d = max(abs(float(r[k]) - float(o[k])) for k in range(2, 6))
        if d > 0:
            revised += 1
            maxdiff = max(maxdiff, d)
    return dict(compared=n, revised=revised, max_abs_diff=round(maxdiff, 4), only_new=only_new)


def write_rows(path, rows):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(FIELDS)
        w.writerows(rows)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='取 881xxx 一级行业指数日线')
    ap.add_argument('--daily', action='store_true',
                    help='日更模式：终点=今天，窗口=服务允许的最近 5 年，结果拼进滚动文件')
    ap.add_argument('--expect-date', default=None,
                    help='（配合 --daily）期待的数据末根日 YYYY-MM-DD；滚动文件已到该日则不取数')
    ap.add_argument('--start', default=None, help='窗口起点（含）；默认 2021-11-28，日更模式下自动计算')
    ap.add_argument('--end', default=None, help='窗口终点（含）；默认 2026-11-28，日更模式下为今天')
    ap.add_argument('--out-csv', default=None,
                    help='输出 K 线 CSV；默认 bars_industry_881.csv，日更模式下为滚动文件')
    ap.add_argument('--out-meta', default=None, help='输出 meta 文件；默认 meta.json，日更模式下 meta_current.json')
    ap.add_argument('--out-prefix', default=None, help='原始批次文件名前缀')
    a = ap.parse_args(argv)
    if a.daily:
        a.end = a.end or dt.date.today().isoformat()
        a.start = a.start or daily_start().isoformat()
        a.out_csv = a.out_csv or DAILY_CSV
        a.out_meta = a.out_meta or DAILY_META
        a.out_prefix = a.out_prefix or 'industry_881_daily_'
    else:
        a.start = a.start or '2021-11-28'
        a.end = a.end or '2026-11-28'
        a.out_csv = a.out_csv or CSV_OUT
        a.out_meta = a.out_meta or META
        a.out_prefix = a.out_prefix or 'industry_881_batch_'
    y0, m0, d0 = (int(x) for x in a.start.split('-'))
    y1, m1, d1 = (int(x) for x in a.end.split('-'))
    os.makedirs(OUTDIR, exist_ok=True)

    # ── 日更模式：读旧滚动文件；末根已到期待日则不取数 ──────────────────────────
    seed = ''
    prev_rows = []
    if a.daily:
        if os.path.exists(a.out_csv):
            prev_rows = read_rows(a.out_csv)
            seed = os.path.basename(a.out_csv)
        if not prev_rows and os.path.exists(CSV_OUT):
            prev_rows = read_rows(CSV_OUT)      # 首次：拿首次建库文件当头部种子
            seed = os.path.basename(CSV_OUT)
        if prev_rows and a.expect_date:
            last = max(r[1] for r in prev_rows)
            if last >= a.expect_date:
                print('行业指数已是最新：滚动文件末根 %s（期待 %s），不取数' % (last, a.expect_date))
                return 0

    if not os.path.exists(CAT):
        cli(['index', 'catalog', '--tag', 'industry', '--output', CAT, '--file-format', 'json'])
    items = json.load(open(CAT, encoding='utf-8'))['data']['item']
    lv1 = [x for x in items if x['thscode'].startswith('881')]
    print('一级行业指数 %d 个（目录共 %d）' % (len(lv1), len(items)))

    start, end = ms(y0, m0, d0), ms(y1, m1, d1)
    groups = []
    for i in range(0, len(lv1), BATCH):
        chunk = lv1[i:i + BATCH]
        out = os.path.join(EXT, a.out_prefix + '%02d.json' % (i // BATCH))
        codes = ','.join(x['thscode'] for x in chunk)
        r = cli(['index', 'history-batch', '--thscodes', codes,
                 '--start-ms', str(start), '--end-ms', str(end),
                 '--output', out, '--file-format', 'json'])
        if r.returncode != 0:
            print(r.stdout[-500:], r.stderr[-500:])
            sys.exit('批次失败：%s' % codes)
        d = json.load(open(out, encoding='utf-8'))
        for g in d['data']['item']:
            groups.append(g)
        print('  批次 %d：%d 组' % (i // BATCH, len(d['data']['item'])))

    names = {x['thscode']: x['name'] for x in items}
    rows, per = [], {}
    for g in groups:
        code = g['thscode']
        bars = g['item']
        per[code] = len(bars)
        for b in bars:
            # date_ms 是北京时间当日 0 点；按 UTC 取日期会整体早一天，必须用 +08:00
            day = dt.datetime.fromtimestamp(
                b['date_ms'] / 1000, tz=dt.timezone(dt.timedelta(hours=8))).strftime('%Y-%m-%d')
            rows.append((code, day, b['open_price'], b['high_price'], b['low_price'], b['close_price']))
    rows.sort(key=lambda t: (t[0], t[1]))

    meta = dict(source='hithink index history-batch (881xxx 一级)',
                fetched_window=[a.start, a.end], indices=len(per), bars=len(rows),
                min_bars=min(per.values()), max_bars=max(per.values()),
                names=names, bars_per_code=per)
    if a.daily:
        fetched = len(rows)
        rows, st = stitch(prev_rows, rows)
        overlap = compare_overlap(prev_rows, rows[-fetched:])   # 只核对新取的行
        per = dict(sorted(collections.Counter(r[0] for r in rows).items()))
        meta.update(bars=len(rows), window=[rows[0][1], rows[-1][1]],
                    min_bars=min(per.values()), max_bars=max(per.values()), bars_per_code=per,
                    generated=dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                    stitched=dict(st, seed=seed), overlap=overlap)
    write_rows(a.out_csv, rows)
    json.dump(meta, open(a.out_meta, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('写出 %s：%d 只、%d 根；区间 %s ~ %s'
          % (a.out_csv, len(per), len(rows), rows[0][1], rows[-1][1]))
    if a.daily:
        print('拼接：头部保留 %d 行（来自 %s）+ 新取 %d 根'
              % (st['head_rows'], seed or '无', fetched))
        print('重叠段核对：比对 %d 行，被数据源修订 %d 行（最大差 %s），新增 %d 行'
              % (overlap['compared'], overlap['revised'], overlap['max_abs_diff'], overlap['only_new']))
        if a.expect_date and rows[-1][1] < a.expect_date:
            print('⚠️ 数据源末根 %s 落后于期待 %s：指数层暂未到最新交易日' % (rows[-1][1], a.expect_date))
    return 0


if __name__ == '__main__':
    sys.exit(main())
