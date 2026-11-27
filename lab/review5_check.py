# -*- coding: utf-8 -*-
"""外审第五轮（Claude Opus，2026-11-27）对账用的探针。只读 data/raw，只用标准库。

四件事，都是全市场 E1：
  A. 「同根守护上移 + 判死」到底可不可达（小波段：guard 事件与 dead 事件同根；大波段：换位与死亡同根）。
  B. 「k=2 下盘整低点最晚在上破那根收盘确认」——定稿里标 E4 未实跑，这里实跑：每条小波段出生时，
     出生守护点那个极值是不是已经被严格分形 k=2 确认；没确认的是哪种情形。
  C. 「同一根既击穿又出生」可不可达（定稿 4.2.7「过渡区打开后，候选和确认按顺序重新判断」那句话）。
  D. 分板块对照（主板 10%、创业板 / 科创板 20%、北交所 30%）：已死小波段的最终只数、临终未推进分布是否不同。
  E. 分板块的小波段推进分位均值（读现行全市场产物 full_run_1127r3）。

用法：python lab/review5_check.py [data/raw/bars_all.csv]
产物：data/processed/review5_check/review5_check.json
"""
import collections
import csv
import json
import os
import sys

sys.path.insert(0, '.')
sys.stdout.reconfigure(encoding='utf-8')
from malf.core import small_run, small_waves, big_run, _px

SRC = sys.argv[1] if len(sys.argv) > 1 else 'data/raw/bars_all.csv'
OUT = 'data/processed/review5_check'
os.makedirs(OUT, exist_ok=True)


def board(sym):
    if sym.startswith('688') or sym.startswith('689'):
        return '科创板 20%'
    if sym.startswith('30'):
        return '创业板 20%'
    if sym.startswith(('92', '8')):
        return '北交所 30%'
    return '主板 10%'


rows = collections.defaultdict(list)
with open(SRC, encoding='utf-8') as f:
    r = csv.reader(f)
    next(r)
    for x in r:
        rows[x[0]].append((x[1], x[2], x[3], x[4], x[5]))

A = collections.Counter()
B = collections.Counter()
B_examples = []
C = collections.Counter()
C2 = collections.Counter()
D = collections.defaultdict(lambda: {'n': [], 'span': [], 'waves': 0, 'syms': set()})
first_sym = True

for sym in sorted(rows):
    bars = sorted(rows[sym])            # bars_all.csv 没按日期排好，先排
    ev, _ = small_run(bars)
    H = [float(b[2]) for b in bars]
    L = [float(b[3]) for b in bars]
    # 引擎里比较用的是取整后的价格；分形判定也用同一口径
    Hi = [_px(h) for h in H]
    Li = [_px(l) for l in L]

    # ---- A / C：小波段事件流
    guard_bars = collections.Counter(e['i'] for e in ev if e['kind'] == 'guard')
    for e in ev:
        if e['kind'] == 'dead':
            A['小波段死亡事件'] += 1
            if guard_bars.get(e['i']):
                A['小波段 同根守护上移+判死'] += 1
        elif e['kind'] == 'born':
            A['小波段出生事件'] += 1
            C['出生距上次死亡 %d 根' % e['trans'] if e['trans'] <= 3 else '出生距上次死亡 >3 根'] += 1
            if e['trans'] == 0:
                C['同根击穿+出生'] += 1

            # ---- B：出生守护点的严格分形 k=2 确认
            j = e['zone'][0]                  # 盘整低点（上涨）/ 高点（下跌）那根
            b = e['i']
            v = Li if e['dir'] == 'UP' else Hi
            better = (lambda a, c: a < c) if e['dir'] == 'UP' else (lambda a, c: a > c)
            C2['出生距低点 %d 根' % (b - j) if b - j <= 3 else '出生距低点 >3 根'] += 1
            # 左边两根、右边到出生那根为止的每一根，都要比低点高（上涨）/ 低（下跌）
            right_ok = all(better(v[j], v[t]) for t in range(j + 1, b + 1))
            if j < 2:
                B['低点离数据开头不足 2 根（无从确认）'] += 1
            elif better(v[j], v[j - 1]) and better(v[j], v[j - 2]) and right_ok:
                B['严格分形成立：上破那根收盘时已确认'] += 1
            else:
                left = (not better(v[j], v[j - 1])) or (not better(v[j], v[j - 2]))
                eq = [t for t in range(j + 1, b + 1) if v[t] == v[j]]
                if left:
                    B['不成立：左边两根里有不比它高（低）的'] += 1
                elif eq:
                    B['不成立：低点之后、上破之前有相等的价格'] += 1
                else:
                    B['不成立：别的原因'] += 1
                if len(B_examples) < 6:
                    B_examples.append(dict(sym=sym, dir=e['dir'], low_date=bars[j][0], birth_date=bars[b][0],
                                           around=[(bars[t][0][5:], L[t], H[t]) for t in range(max(0, j - 2), min(len(bars), b + 1))]))

    # ---- A：大波段换位与死亡同根
    try:
        bigs, alive = big_run(Hi, Li, small_waves(ev))
    except Exception as ex:          # noqa
        A['大波段跑失败 %s' % sym] += 1
        bigs, alive = [], None
    for w in bigs:
        A['大波段死亡事件'] += 1
        if any(m['i'] == w['d'] for m in w['moves']):
            A['大波段 同根换守护点+判死'] += 1

    # ---- D：分板块
    bd = board(sym)
    d = D[bd]
    d['syms'].add(sym)
    for e in ev:
        if e['kind'] == 'dead':
            d['n'].append(e['n'])
            d['span'].append(e['final_span'])

print('== A 同根守护上移+判死')
for k, v in sorted(A.items()):
    print('  %-28s %d' % (k, v))
print('== B 出生守护点是不是严格分形 k=2（上破那根收盘时）')
tb = A['小波段出生事件']
for k, v in sorted(B.items()):
    print('  %-40s %8d  %5.1f%%' % (k, v, 100.0 * v / tb if tb else 0))
for x in B_examples:
    print('   例', x)
print('== C 出生距上次死亡几根')
for k, v in sorted(C2.items()):
    print('  %-22s %8d  %5.1f%%' % (k, v, 100.0 * v / sum(C2.values())))
print('  （第二组：出生距盘整低点几根）')
for k, v in sorted(C.items()):
    print('  %-22s %8d  %5.1f%%' % (k, v, 100.0 * v / sum(C.values())))
print('== D 分板块（已死小波段）')


def q(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, int(p * len(v)))] if v else None


print('  %-12s %6s %8s %10s %10s %10s %10s %10s' % ('板块', '只', '波段', '只数中位', '只数P90', '只数≥8', '未推进中位', '未推进P90'))
R_D = {}
for bd, d in sorted(D.items()):
    n, s = d['n'], d['span']
    row = dict(syms=len(d['syms']), waves=len(n), n_med=q(n, .5), n_p90=q(n, .9), n_ge8=100.0 * sum(1 for x in n if x >= 8) / len(n),
               span_med=q(s, .5), span_p90=q(s, .9))
    R_D[bd] = row
    print('  %-12s %6d %8d %10s %10s %9.1f%% %10s %10s' % (bd, row['syms'], row['waves'], row['n_med'], row['n_p90'], row['n_ge8'], row['span_med'], row['span_p90']))

# ---- E：分板块的推进分位均值（读现行全市场产物；文件不在就跳过）
PCT = 'data/processed/full_run_1127r3/percentile_first.json'
R_E = {}
if os.path.exists(PCT):
    acc = collections.defaultdict(list)
    for x in json.load(open(PCT, encoding='utf-8'))['sample_small']:
        if x['pct_n_exp'] is not None:
            acc[board(x['sym'])].append(x['pct_n_exp'])
    print('== E 分板块推进分位均值（小波段采样点，扩展窗分位，读 %s）' % PCT)
    for bd in sorted(acc):
        v = acc[bd]
        R_E[bd] = dict(points=len(v), mean=round(sum(v) / len(v), 4))
        print('  %-12s 采样点 %7d  推进分位均值 %.3f' % (bd, len(v), R_E[bd]['mean']))

json.dump(dict(A=dict(A), B=dict(B), B_examples=B_examples, C=dict(C), C2=dict(C2), D=R_D, E=R_E, src=SRC),
          open(os.path.join(OUT, 'review5_check.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('->', os.path.join(OUT, 'review5_check.json'))
