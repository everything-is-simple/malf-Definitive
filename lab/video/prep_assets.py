# -*- coding: utf-8 -*-
"""给短视频准备画面素材（全部来自真实数据，不造假数）。

产出 data/processed/video/assets.json：
  1. 一只真实标的的日线 + 小/大波段事件（画 K 线动画用）
  2. 全市场真实统计（四格关系、三态、只数分布、分位）
  3. 下游四个系统的真实状态（引用核查结论，标出处）
用法: python lab/video/prep_assets.py
"""
import csv, collections, json, os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')

from malf.core import small_run, small_waves, big_run, big_snaps, _px, layer_relation

BARS = os.path.join(ROOT, 'data', 'raw', 'bars_all.csv')
OUT = os.path.join(ROOT, 'data', 'processed', 'video')
os.makedirs(OUT, exist_ok=True)

HERO = '000001'          # 平安银行，事件形态清晰
WINDOW = 120             # 画面展示的 bar 数
MIN_BIG_DEAD = 2         # 窗口内至少要有这么多条"已死"的大波段，画面才讲得清

t0 = time.time()
rows = collections.defaultdict(list)
need = set(sys.argv[1:]) or {HERO}
n_rows = 0
with open(BARS, encoding='utf-8') as f:
    for x in csv.DictReader(f):
        n_rows += 1
        s = x['symbol']
        if s in need or (len(need) == 1 and s == HERO):
            rows[s].append((x['date'], float(x['open']), float(x['high']), float(x['low']), float(x['close'])))
print('扫描 %d 行，耗时 %.1fs，取到 %d 只' % (n_rows, time.time() - t0, len(rows)))

for k in rows:
    rows[k].sort(key=lambda t: t[0])

s = HERO
bars = rows[s]
H = [_px(b[2]) for b in bars]
L = [_px(b[3]) for b in bars]
ev, snaps = small_run(bars)
SW = small_waves(ev)
bigs, alive = big_run(H, L, SW)
bsnaps = big_snaps(H, L, bigs, alive)
alive_big_wave = alive

# ---- 自动挑窗口：让画面里同时有"已死的大波段"和"正在走的大波段"，且不贴数据开头 ----
def score(lo):
    seg = [w for w in bigs if w['b'] >= lo and (w.get('d') is None or w['d'] < lo + WINDOW)
           and w['b'] < lo + WINDOW]
    dead = sum(1 for w in seg if w.get('d') is not None)
    alive = 1 if (alive_big_wave is not None and alive_big_wave['b'] >= lo
                  and alive_big_wave['b'] < lo + WINDOW) else 0
    sw = sum(1 for w in SW if w['b'] >= lo and w['b'] < lo + WINDOW)
    # 偏好：2 条已死 + 1 条活着，小波段 8-14 条，且远离数据开头
    return (min(dead, 2) + min(alive, 1), -abs(sw - 8), -abs(lo // 100))

best = None
for lo in range(60, max(61, len(bars) - WINDOW), 5):
    sc = score(lo)
    if best is None or sc > best[0]:
        best = (sc, lo)
lo = best[1]
print('选定窗口起点 bar %d（%s），打分 %s' % (lo, bars[lo][0], best[0]))

# ---- 画面素材 1：英雄标的的 K 线 + 事件 ----
seg_bars = [(b[0], round(b[1], 3), round(b[2], 3), round(b[3], 3), round(b[4], 3)) for b in bars[lo:lo + WINDOW]]
seg_ev = []
for e in ev:
    if lo <= e['i'] < lo + WINDOW:
        d = dict(e)
        d['i'] -= lo
        if 'zone' in d:
            z0 = max(0, d['zone'][0] - lo)
            z1 = min(WINDOW - 1, d['zone'][1] - lo)
            d['zone'] = [z0, max(z0, z1)]
        if 'at' in d:
            d['at'] -= lo
        seg_ev.append(d)
seg_big = []
for w in bigs + ([alive] if alive is not None else []):
    if w['b'] >= lo:
        seg_big.append(dict(dir=w['dir'], b=w['b'] - lo, since=w['since'] - lo,
                            d=None if w.get('d') is None else w['d'] - lo,
                            cnt=w['cnt'], cnt0=w['cnt0'], nsw=w['nsw'],
                            by_kill=w['by_kill'], guard=w['guard'],
                            moves=[dict(i=m['i'] - lo, g=m['g'], cnt=m['cnt']) for m in w['moves']],
                            tops=[dict(j=t['j'] - lo, price=t['price'], n=t['n']) for t in w['tops']]))
seg_big.sort(key=lambda w: w['b'])
seg_snaps = []
for i in range(lo, min(len(bars), lo + WINDOW)):
    sn, bn = snaps[i], bsnaps[i]
    r = layer_relation(sn, bn)
    seg_snaps.append(dict(
        i=i - lo,
        small=None if sn is None else dict(dir=sn['dir'], n=sn['n'], span=sn['no_new_span'],
                                           age=sn['wave_age'], hl=sn['hl_count'], phase=sn['phase']),
        big=None if bn is None else dict(dir=bn['dir'], n=bn['n'], span=bn['no_new_span'],
                                         age=bn['wave_age'], hl=bn['hl_count'], phase=bn['phase']),
        rel=r['rel'], sbh=r['small_below_big_high']))

# ---- 画面素材 2：全市场真实统计（取既有产物，不重算） ----
ja = json.load(open(os.path.join(ROOT, 'data', 'processed', 'joint_audit', 'joint_audit.json'), encoding='utf-8'))
rv = json.load(open(os.path.join(ROOT, 'data', 'processed', 'review5_check', 'review5_check.json'), encoding='utf-8'))
log = open(os.path.join(ROOT, 'data', 'processed', 'full_run_1127r3.log'), encoding='utf-8').read()

stats = dict(
    symbols=ja['symbols'], bars=ja['bars'], big_dead=ja['big_dead'],
    cover={k: v for k, v in ja['cover'].items()},
    m_dist=ja['m_dist'],
    state=ja['state'],
    small_birth=rv['A']['小波段出生事件'], small_dead=rv['A']['小波段死亡事件'],
    consol_ok=rv['B']['严格分形成立：上破那根收盘时已确认'],
    consol_fail_left=rv['B']['不成立：左边两根里有不比它高（低）的'],
    consol_fail_eq=rv['B']['不成立：低点之后、上破之前有相等的价格'],
    consol_fail_short=rv['B']['低点离数据开头不足 2 根（无从确认）'],
    board={k.split('/')[0]: dict(syms=v['syms'], waves=v.get('waves'), n_med=v.get('n_med'),
                                 n_p90=v.get('n_p90'), span_med=v.get('span_med'), span_p90=v.get('span_p90'))
           for k, v in rv['D'].items()},
    board_pct={k.split('/')[0]: dict(points=v['points'], mean=v['mean']) for k, v in rv['E'].items()},
)

# 从日志里抠几行关键读数
for line in log.splitlines():
    if line.startswith('P28 倒算继承'):
        stats['p28'] = line.split('：', 1)[1].strip()
    if line.startswith('  UP 最终只数 中位'):
        stats.setdefault('counts', []).append(line.strip())
    if line.startswith('  UP 临终未推进'):
        stats.setdefault('spans', []).append(line.strip())

out = dict(hero=dict(sym=s, bars=seg_bars, events=seg_ev, big=seg_big, snaps=seg_snaps),
           stats=stats)
with open(os.path.join(OUT, 'assets.json'), 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
print('事件 %d 条，大波段 %d 条，快照 %d 根 -> %s' % (len(seg_ev), len(seg_big), len(seg_snaps),
                                                os.path.join(OUT, 'assets.json')))
print('小波段事件样本：', json.dumps(seg_ev[:6], ensure_ascii=False))
print('大波段样本：', json.dumps(seg_big[:2], ensure_ascii=False))
