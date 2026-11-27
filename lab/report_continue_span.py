# -*- coding: utf-8 -*-
"""一页汇报：小波段「未推进时长接着数」波及多大 + 大波段死亡那根清掉（2026-11-27）。
数字读 data/processed/whatif_continue_span/bars_all.csv.json（lab/whatif_continue_span.py 的产物）；
图读 lab/figs/fig-death-bar-continue.svg（lab/fig_death_bar_continue.py 的产物）。
用法：python lab/report_continue_span.py
输出：lab/reports/2026-11-27-小波段接着数波及面.html / .pdf（A4 一页）
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding='utf-8')
R = json.load(open(os.path.join(ROOT, 'data', 'processed', 'whatif_continue_span', 'bars_all.csv.json'), encoding='utf-8'))
FIG = open(os.path.join(ROOT, 'lab', 'figs', 'fig-death-bar-continue.svg'), encoding='utf-8').read()
OUT_DIR = os.path.join(ROOT, 'lab', 'reports')
NAME = '2026-11-27-小波段接着数波及面'
EDGE = next((p for p in (r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
                         r'C:\Program Files\Microsoft\Edge\Application\msedge.exe') if os.path.exists(p)), None)


def pc(a, b):
    return '%.1f%%' % (100.0 * a / max(1, b))


def thousand(x):
    return '{:,}'.format(x)


N, D, S = R['waves'], R['dead'], R['sampled']
now, what = R['read_now'], R['read_what']
fn, fw = R['final_now'], R['final_what']
BIG_A, BIG_B, BIG_N = 87624, 86913, R['big_n']

rows = [
    ('读数会变的小波段', '—', '%s 条 = %s（同向重生的 %s）' % (
        thousand(R['changed_waves']), pc(R['changed_waves'], N), pc(R['changed_waves'], R['later_waves']))),
    ('同向重生那根的读数', '0 根', '中位 %d 根，P90 %d 根' % (R['birth_med'], R['birth_p90'])),
    ('活着的时间里，读数变了的', '—', pc(R['alive_changed'], R['alive_bars'])),
    ('读数的 P90（采样点）', '%d 根' % now['p90'], '%d 根' % what['p90']),
    ('停了 10 根以上 / 20 根以上', '%.1f%% / %.1f%%' % (now['ge10'], now['ge20']), '%.1f%% / %.1f%%' % (what['ge10'], what['ge20'])),
    ('临终未推进（分位池）中位 / P90', '%d / %d 根' % (fn['med'], fn['p90']),
     '%d / %d 根（池里 %s 的数会变）' % (fw['med'], fw['p90'], pc(R['final_changed'], D))),
    ('停滞分位（扩展窗）：分位会变的采样点', '—', pc(R['exp_differ'], R['exp_both'])),
    ('停滞分位（扩展窗）：≥ 0.9 / = 1', '%.1f%% / %.2f%%' % (R['exp_now']['ge9'], R['exp_now']['eq1']),
     '%.1f%% / %.2f%%' % (R['exp_what']['ge9'], R['exp_what']['eq1'])),
    ('小、大两层读数相差不超过 2 根', pc(R['close_now'], BIG_N), pc(R['close_what'], BIG_N)),
    ('两层都停了 10 根以上', pc(R['both10_now'], BIG_N), pc(R['both10_what'], BIG_N)),
]
trs = ''.join('<tr><td>%s</td><td class="num">%s</td><td class="num hi">%s</td></tr>' % r for r in rows)

html = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>%(title)s</title>
<style>
@page { size: A4 portrait; margin: 8mm 11mm; }
body { font-family: "Microsoft YaHei", "PingFang SC", sans-serif; font-size: 9pt; line-height: 1.45; color: #222; margin: 0; }
h1 { font-size: 15pt; font-weight: 600; margin: 0 0 1mm; }
.sub { color: #666; font-size: 8.5pt; margin-bottom: 2mm; }
.lead { border-left: 3px solid #D98A1A; background: #FAF6EE; padding: 1.2mm 3mm; margin-bottom: 2mm; }
.lead ol { margin: 0; padding-left: 5mm; }
.lead li { margin-bottom: 0.4mm; }
figure { margin: 0 0 1.5mm; text-align: center; }
figure svg { width: 78%%; height: auto; }
.grid { display: grid; grid-template-columns: 1.2fr 1fr; gap: 4mm; }
h2 { font-size: 10.5pt; font-weight: 600; margin: 0 0 1mm; }
table { border-collapse: collapse; width: 100%%; font-size: 8.2pt; line-height: 1.35; }
th, td { border: 0.5px solid #BBB; padding: 0.5mm 1.3mm; vertical-align: top; }
th { background: #EFEFEF; font-weight: 600; text-align: left; }
td.num { text-align: right; white-space: nowrap; }
td.hi { background: #F3FAF6; white-space: normal; text-align: left; }
ul { margin: 0 0 2mm; padding-left: 4.2mm; }
li { margin-bottom: 0.5mm; }
.foot { margin-top: 2mm; padding-top: 1.2mm; border-top: 0.5px solid #CCC; font-size: 7.6pt; color: #666; line-height: 1.45; }
</style></head><body>
<h1>%(title)s</h1>
<div class="sub">汇报日期 2026-11-27　｜　<b>裁决结果：不采纳，P29 定「写明分工」，规则不动。</b>本页留作推演记录。　｜　数据：全 A 股 %(sym)d 只，2020-01-02 到 2024-12-31 日线（后复权）　｜　证据等级：E1 实测</div>
<div class="lead"><ol>
<li><b>「接着数」只是假设，规则和引擎都没改。</b>它波及四成本身：%(pcw)s 的小波段读数会变，约五分之一的采样点读数和停滞分位会变。</li>
<li><b>大波段死亡那根已按裁决清掉。</b>大波段采样点少 %(dn)d 个（0.81%%），其余数字逐项不变。</li>
<li><b>两层还是各说各的。</b>接着数以后，小、大两层读数相差不超过 2 根的时间只从 %(c0)s 变到 %(c1)s。</li>
</ol></div>
<figure>%(fig)s</figure>
<div class="grid">
<div>
<h2>表 1　波及多大（全市场）</h2>
<table><thead><tr><th>看什么</th><th>现在</th><th>若接着数</th></tr></thead><tbody>%(trs)s</tbody></table>
</div>
<div>
<h2>表 2　如果采纳，要跟着改的</h2>
<ul>
<li><b>定稿</b>：28 行写到未推进时长。必改 4.3.1 重置表（出生那根、归 0 时刻）、图 12、4.6.2 对照表、O7 字段说明、P24 池子口径、图 13 小波段停滞面板、§10 底账里的停滞数字。</li>
<li><b>不对称</b>：新生小波段记第 1 只，读数却是 12 根。「出生那根归 0」那句要改。</li>
<li><b>代码与测试</b>：引擎、输出、分位、测试里约 40 行读到这个量（含 golden 快照）；全市场重跑，重画图 12、图 13、分位图。</li>
<li><b>不变的</b>：只数、守护点、生死日期、新高第几只的分位、大波段整层。</li>
</ul>
<h2>表 3　大波段死亡那根清掉（已做）</h2>
<table><tbody>
<tr><td>大波段采样点</td><td class="num">%(ba)s → %(bb)s，少 %(dn)s 个（0.81%%）</td></tr>
<tr><td>留下的采样点</td><td class="num">读数、分位逐个不变</td></tr>
<tr><td>小波段整层、大波段波段表</td><td class="num">逐项不变</td></tr>
<tr><td>测试</td><td class="num">26 例全绿，新增 1 例</td></tr>
</tbody></table>
</div>
</div>
<div class="foot">口径：「接着数」= 同向重生的小波段，未推进时长接着前一条同向小波段往下数，最高价高过前顶那根才归 0，之后照自己的新高归 0；只数不变。全历史池（对照用）的分位会变 73.4%%。脚本 <code>lab/whatif_continue_span.py</code>，产物 <code>data/processed/whatif_continue_span/</code>。图：<code>lab/figs/fig-death-bar-continue.svg</code>，002034，2021-12-31 到 2022-04-26，75 根日线；绿虚线是推演读数，不是规则。现行实跑文件夹 <code>first_run_1127r3</code>、<code>full_run_1127r3</code>（r2 为清掉死亡那根当天的版本，数字相同）。</div>
</body></html>
""" % dict(
    title='小波段「未推进时长接着数」波及多大', sym=R['symbols'], fig=FIG, trs=trs,
    pcw=pc(R['changed_waves'], N), dn=BIG_A - BIG_B, c0=pc(R['close_now'], BIG_N), c1=pc(R['close_what'], BIG_N),
    ba=thousand(BIG_A), bb=thousand(BIG_B))

os.makedirs(OUT_DIR, exist_ok=True)
out_html = os.path.join(OUT_DIR, NAME + '.html')
out_pdf = os.path.join(OUT_DIR, NAME + '.pdf')
open(out_html, 'w', encoding='utf-8').write(html)
print('HTML', out_html, '%.0f KB' % (os.path.getsize(out_html) / 1024))
if os.path.exists(out_pdf):
    os.remove(out_pdf)
ud = tempfile.mkdtemp(prefix='malf_edge_report_')
subprocess.run([EDGE, '--headless', '--disable-gpu', '--print-to-pdf=' + out_pdf, '--no-pdf-header-footer',
                '--virtual-time-budget=20000', '--user-data-dir=' + ud, 'file:///' + out_html.replace('\\', '/')],
               capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=300)
import pymupdf as fitz
doc = fitz.open(out_pdf)
print('PDF', out_pdf, '%d 页' % doc.page_count)
for k, pg in enumerate(doc):
    pg.get_pixmap(dpi=85).save(os.path.join(ud, 'p%d.png' % (k + 1)))
print('预览图', ud)
