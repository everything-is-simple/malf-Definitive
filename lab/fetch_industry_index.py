# -*- coding: utf-8 -*-
"""行业指数（同花顺一级 881xxx）：取 5 年日线 + 拼成 MALF 输入。

输出：
  data/external/hithink/industry_881_batch_XX.json   原始批次
  data/raw/history/industry_index/bars_industry_881.csv   symbol,date,open,high,low,close
  data/raw/history/industry_index/meta.json

口径注意：hithink 指数历史只给最近 5 个日历年；无复权概念（指数本身不除权）。
"""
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
BATCH = 10

# Windows 下 hithink-finance 是 .cmd 垫片，subprocess 直接调不起；改走 node 入口
CMD = shutil.which('hithink-finance') or shutil.which('hithink-finance.cmd')
PKG = os.path.join(os.path.dirname(CMD), 'node_modules', '@hithink-tech', 'hithink-finance-cli',
                   'dist', 'cli', 'main.js')


def cli(args):
    return subprocess.run(['node', PKG] + args, capture_output=True, text=True,
                          encoding='utf-8', errors='replace')


def ms(y, m, d):
    return int(dt.datetime(y, m, d, tzinfo=dt.timezone.utc).timestamp() * 1000)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='取 881xxx 一级行业指数日线')
    ap.add_argument('--start', default='2021-11-28', help='窗口起点（含），默认与首次建库一致')
    ap.add_argument('--end', default='2026-11-28', help='窗口终点（含）')
    ap.add_argument('--out-csv', default=CSV_OUT, help='输出 K 线 CSV（默认覆盖原文件）')
    ap.add_argument('--out-meta', default=META, help='输出 meta.json')
    ap.add_argument('--out-prefix', default='industry_881_batch_', help='原始批次文件名前缀')
    a = ap.parse_args(argv)
    y0, m0, d0 = (int(x) for x in a.start.split('-'))
    y1, m1, d1 = (int(x) for x in a.end.split('-'))
    os.makedirs(OUTDIR, exist_ok=True)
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
    with open(a.out_csv, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f)
        w.writerow(['symbol', 'date', 'open', 'high', 'low', 'close'])
        w.writerows(rows)

    meta = dict(source='hithink index history-batch (881xxx 一级)',
                window=[a.start, a.end], indices=len(per), bars=len(rows),
                min_bars=min(per.values()), max_bars=max(per.values()),
                names=names, bars_per_code=per)
    json.dump(meta, open(a.out_meta, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('写出 %s：%d 只、%d 根；区间 %s ~ %s'
          % (a.out_csv, len(per), len(rows), rows[0][1], rows[-1][1]))


if __name__ == '__main__':
    main()
