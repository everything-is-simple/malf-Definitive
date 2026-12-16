# -*- coding: utf-8 -*-
"""刷新已结算波段年度归档（data/processed/history/yearly/waves_dead_*）。

背景（2026-12-16，观察台 T-84 / TODO W-18）：年度归档最后一次由 2026-11-28 的全长跑
（first_run_1128）切出，只到 2026-11-27；日更线每天在算但只落 state CSV。
本脚本用与 daily_state.py 完全相同的引擎入口（malf.core）对「底座 + 日更增量」合并序列
重放全部标的，收集已死小/大波段，按年覆盖写入 waves_dead_YYYY_{small,big}.csv，
并更新 malf_YYYY_summary.json 的 died/born 计数与 yearly_index.json，不触碰宽度文件
（breadth_* 由宽度线另行产出）。

口径与 yearly_slices.py 一致：字段、排序按年切片原样；除目标年份外其余年份逐行核对，
一旦不一致立即退出、不落盘（防引擎/数据口径漂移）。

用法：
  python lab/refresh_yearly_archive.py            # 全量重放并只替换有变化的年份
  python lab/refresh_yearly_archive.py --dry-run  # 只统计差异，不写文件
"""
import argparse
import collections
import csv
import datetime
import json
import os
import shutil
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from malf.core import small_run, small_waves, big_run, big_snaps, big_final_span, _px  # noqa: E402

BASE = os.path.join(ROOT, 'data', 'raw', 'history', 'bars_all_history.csv')
DELTA = os.path.join(ROOT, 'data', 'raw', 'history', 'bars_delta.csv')
OUTDIR = os.path.join(ROOT, 'data', 'processed', 'history', 'yearly')

SMALL_KEYS = ['b', 'bd', 'd', 'dd', 'dir', 'final_span', 'hl', 'n', 'sym']
BIG_KEYS = ['b', 'bd', 'by_kill', 'cnt', 'cnt0', 'd', 'dd', 'dir', 'final_span', 'hl',
            'nsw', 'sd', 'since', 'sym']


def load_bars():
    rows = collections.defaultdict(list)
    for path in (BASE, DELTA):
        if not os.path.exists(path):
            continue
        with open(path, encoding='utf-8') as fh:
            for r in csv.DictReader(fh):
                rows[r['symbol']].append((r['date'], float(r['open']), float(r['high']),
                                          float(r['low']), float(r['close'])))
    for k in rows:
        rows[k].sort(key=lambda t: t[0])
    return rows


def read_old(year, tag):
    p = os.path.join(OUTDIR, 'waves_dead_%d_%s.csv' % (year, tag))
    if not os.path.exists(p):
        return None
    with open(p, encoding='utf-8-sig', newline='') as fh:
        return list(csv.DictReader(fh))


def dist(rows, field):
    vals = [x.get(field) for x in rows if isinstance(x.get(field), (int, float))]
    if not vals:
        return None
    s = sorted(vals)
    return {'n': len(vals), 'median': round(statistics.median(s), 2),
            'p90': s[int(0.9 * (len(s) - 1))], 'max': s[-1]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--outdir', default=OUTDIR)
    a = ap.parse_args()
    t0 = time.time()
    rows = load_bars()
    syms = sorted(rows)
    print('读入 %d 只、%d 根（底座 + 增量）' % (len(rows), sum(len(v) for v in rows.values())), flush=True)
    last_dates = collections.Counter(v[-1][0] for v in rows.values())
    print('各标的末根日期前 3：%s' % last_dates.most_common(3), flush=True)

    dead_small, dead_big, errors = [], [], []
    for n, s in enumerate(syms, 1):
        bars = rows[s]
        if len(bars) < 2:
            errors.append([s, 'too_short'])
            continue
        try:
            H = [_px(b[2]) for b in bars]
            L = [_px(b[3]) for b in bars]
            ev, snaps_s = small_run(bars)
            SW = small_waves(ev)
            for w in SW:
                if w.get('d') is not None:
                    dead_small.append(dict(
                        b=w['b'], bd=bars[w['b']][0], d=w['d'], dd=bars[w['d']][0], dir=w['dir'],
                        final_span=w['final_span'], hl=w.get('hl'), n=w['n'], sym=s))
            bigs, alive = big_run(H, L, SW)
            snaps_b = big_snaps(H, L, bigs, alive)
            for w in bigs:
                dead_big.append(dict(
                    b=w['b'], bd=bars[w['b']][0], by_kill=w['by_kill'], cnt=w['cnt'], cnt0=w['cnt0'],
                    d=w['d'], dd=bars[w['d']][0], dir=w['dir'],
                    final_span=big_final_span(w, snaps_b), hl=1 + len(w['moves']), nsw=w['nsw'],
                    sd=bars[w['since']][0] if 'since' in w else bars[w['b']][0],
                    since=w['since'], sym=s))
        except Exception as e:                    # 单只失败不拖垮整批（与 daily_state 一致）
            errors.append([s, '%s: %s' % (type(e).__name__, e)])
        if n % 100 == 0 or n == len(syms):
            print('\r  %d / %d  %.0fs  ' % (n, len(syms), time.time() - t0), end='', flush=True)
    print(flush=True)
    if errors:
        print('!! 单只错误 %d 条，前 5：%s' % (len(errors), errors[:5]), flush=True)
    if len(errors) > 40:
        raise SystemExit('错误过多，放弃落盘')

    by_year_s = collections.defaultdict(list)
    by_year_b = collections.defaultdict(list)
    for w in dead_small:
        by_year_s[int(w['dd'][:4])].append(w)
    for w in dead_big:
        by_year_b[int(w['dd'][:4])].append(w)

    report = {'generated': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
              'symbols': len(syms), 'errors': errors[:20],
              'max_dd_small': max(w['dd'] for w in dead_small),
              'max_dd_big': max(w['dd'] for w in dead_big), 'years': {}}
    changed = []
    for y in range(2005, 2027):
        for tag, new_rows, keys in (('small', by_year_s.get(y, []), SMALL_KEYS),
                                    ('big', by_year_b.get(y, []), BIG_KEYS)):
            old = read_old(y, tag)
            old_n = len(old) if old is not None else 0
            # 逐行核对：旧行必须全部仍在新结果里且字段一致（集合按关键键比对）
            if old is not None:
                new_map = {(str(r['sym']), int(r['b']), int(r['d']), str(r['dir'])): r for r in new_rows}
                missing = 0
                diff = 0
                for r in old:
                    k = (str(r['sym']), int(r['b']), int(r['d']), str(r['dir']))
                    nr = new_map.get(k)
                    if nr is None:
                        missing += 1
                        continue
                    for f in keys:
                        if str(r.get(f)) != str(nr.get(f)):
                            diff += 1
                            break
                if missing or diff:
                    print('!! %d %s：旧 %d 条，缺失 %d / 字段不一致 %d —— 停止，不落盘'
                          % (y, tag, old_n, missing, diff), flush=True)
                    raise SystemExit(1)
            ys = report['years'].setdefault(str(y), {})
            ys['died_' + tag] = len(new_rows)
            ys['old_' + tag] = old_n
            ys['new_' + tag] = len(new_rows) - old_n
            if len(new_rows) != old_n:
                changed.append((y, tag, old_n, len(new_rows)))

    print('差异年份：%s' % (changed or '无'), flush=True)
    report['changed'] = changed
    for y, tag, old_n, new_n in changed:
        print('  %d %s：%d -> %d (+%d)' % (y, tag, old_n, new_n, new_n - old_n), flush=True)

    if a.dry_run:
        print('dry-run，未写文件；耗时 %.0fs' % (time.time() - t0), flush=True)
        return

    outdir = a.outdir
    os.makedirs(outdir, exist_ok=True)
    backup = os.path.join(outdir, '_backup_refresh')
    os.makedirs(backup, exist_ok=True)
    for y, tag, old_n, new_n in changed:
        fn = 'waves_dead_%d_%s.csv' % (y, tag)
        dst = os.path.join(outdir, fn)
        if os.path.exists(dst):
            shutil.copy2(dst, os.path.join(backup, fn))
        rows_y = by_year_b.get(y, []) if tag == 'big' else by_year_s.get(y, [])
        tmp = dst + '.tmp'
        with open(tmp, 'w', encoding='utf-8', newline='') as fh:
            w = csv.DictWriter(fh, fieldnames=SMALL_KEYS if tag == 'small' else BIG_KEYS,
                               extrasaction='ignore')
            w.writeheader()
            w.writerows(rows_y)
        os.replace(tmp, dst)

        # 年汇总：只更新 died/born 计数与跨度分布，保留原 breadth 段
        sp = os.path.join(outdir, 'malf_%d_summary.json' % y)
        if os.path.exists(sp):
            summ = json.load(open(sp, encoding='utf-8'))
            died = by_year_s.get(y, []) if tag == 'small' else by_year_b.get(y, [])
            born = (sum(1 for r in dead_small if int(r['bd'][:4]) == y) if tag == 'small'
                    else sum(1 for r in dead_big if int(r['bd'][:4]) == y))
            summ['died_' + tag] = len(died)
            summ['born_' + tag] = born
            summ['%s_bars_dist' % tag] = dist(died, 'd')
            summ['%s_final_span_dist' % tag] = dist(died, 'final_span' if tag == 'big' else 'final_span')
            json.dump(summ, open(sp, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    # 全局索引的计数同步
    ip = os.path.join(outdir, 'yearly_index.json')
    if os.path.exists(ip) and changed:
        idx = json.load(open(ip, encoding='utf-8'))
        for y, tag, old_n, new_n in changed:
            item = idx.get('years', {}).get(str(y))
            if item is not None:
                item['died_' + tag] = new_n
                item['born_' + tag] = (sum(1 for r in dead_small if int(r['bd'][:4]) == y) if tag == 'small'
                                       else sum(1 for r in dead_big if int(r['bd'][:4]) == y))
                if tag == 'big':
                    item['big_bars_dist'] = dist(by_year_b.get(y, []), 'd')
                    item['big_final_span_dist'] = dist(by_year_b.get(y, []), 'final_span')
                else:
                    item['small_bars_dist'] = dist(by_year_s.get(y, []), 'd')
                    item['small_final_span_dist'] = dist(by_year_s.get(y, []), 'final_span')
        idx.setdefault('source', {})['refreshed'] = report['generated']
        idx['source']['refresh_inputs'] = ['bars_all_history.csv', 'bars_delta.csv']
        json.dump(idx, open(ip, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

    report['elapsed_s'] = round(time.time() - t0, 1)
    json.dump(report, open(os.path.join(outdir, '_refresh_report.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print('已落盘 %d 个年份-层；最长死亡日 小 %s / 大 %s；耗时 %.0fs'
          % (len(changed), report['max_dd_small'], report['max_dd_big'], time.time() - t0), flush=True)


if __name__ == '__main__':
    main()