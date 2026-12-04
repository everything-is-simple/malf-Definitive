# -*- coding: utf-8 -*-
"""打印版生成：指定 md -> 同目录 <同名>-打印版.html + <同名>-打印版.pdf。

不改 md 原文。产物（同名派生，一份内容一份文件）：
- <同名>-打印版.html（自包含：编号图与 mermaid 图内联）
- <同名>-打印版.pdf（Edge headless 打印，A4，页脚带日期与页码）

结构：封面 -> 全文目录 -> 每个大章节独立起页（章首带本章小索引）。
页码用 CSS @page margin boxes（Edge 131+ 支持 counter(page) / counter(pages)）。
mermaid 先用本地 mermaid.min.js 在 Edge headless 里渲染，dump-dom 抽出静态 SVG 再内联，
PDF 生成不依赖 JS。中间产物放 .workbuddy/tmp/mmd/（不入库）。

用法：
  python lab/build_print_doc.py                       # 默认已签 v3.1 原件
  python lab/build_print_doc.py --src "docs/05-权威/MALF增强版v3.1A股权威定义-2026-12-03.md"
    --label "v3.1 增强版 · 文字风格稿" --sub "结构定义 · 不是策略 · 增强版文字重写"
"""
import os, re, sys, subprocess, glob, argparse, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding='utf-8')

ap = argparse.ArgumentParser()
ap.add_argument('--src', default='docs/05-权威/MALF增强版v3.1A股权威定义-2026-12-03.md', help='源 md（相对项目根或绝对路径）')
ap.add_argument('--label', default='v3.1 · 已签署', help='页眉右侧版本标签')
ap.add_argument('--sub', default='结构定义 · 不是策略 · 已签署的权威定义', help='封面副标题')
ap.add_argument('--note', default='', help='封面生成说明补充句')
args = ap.parse_args()

SRC = args.src if os.path.isabs(args.src) else os.path.join(ROOT, args.src)
assert os.path.exists(SRC), '源文件不存在：' + SRC
STEM = os.path.splitext(os.path.basename(SRC))[0]
OUT_HTML = os.path.join(os.path.dirname(SRC), STEM + '-打印版.html')
OUT_PDF = os.path.join(os.path.dirname(SRC), STEM + '-打印版.pdf')
FIGS = os.path.join(ROOT, 'docs', 'malf-definitive-figs')
MMD = os.path.join(ROOT, '.workbuddy', 'tmp', 'mmd')
TODAY = datetime.date.today().isoformat()
_src_head = open(SRC, encoding='utf-8').read()
_m = re.search(r'^#\s+(.+)$', _src_head, re.M)
DOC_TITLE = _m.group(1).strip() if _m else STEM

EDGE = None
for p in (r'C:\Program Files\Google\Chrome\Application\chrome.exe',
          r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
          r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
          r'C:\Program Files\Microsoft\Edge\Application\msedge.exe'):
    if os.path.exists(p):
        EDGE = p
        break
assert EDGE, '找不到 Chrome / Edge'


# ---------- 第 1 步：读 md，切成 token ----------
src = open(SRC, encoding='utf-8').read()
lines = src.split('\n')

def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

def inline(s):
    s = esc(s)
    s = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
    return s

tokens = []          # (kind, indent, payload)
mermaid_blocks = []  # mermaid 源码，按出现顺序
i = 0
while i < len(lines):
    ln = lines[i]
    s = ln.strip()
    ind = len(ln) - len(ln.lstrip())
    if not s:
        i += 1
        continue
    m = re.match(r'^(#{1,5})\s+(.*)$', s)
    if m:
        tokens.append(('h%d' % len(m.group(1)), 0, m.group(2).strip()))
        i += 1
        continue
    if s.startswith('```'):
        lang = s[3:].strip()
        j = i + 1
        body = []
        while j < len(lines) and not lines[j].strip().startswith('```'):
            body.append(lines[j])
            j += 1
        body = '\n'.join(body)
        if lang == 'mermaid':
            mermaid_blocks.append(body)
            tokens.append(('mermaid', 0, len(mermaid_blocks) - 1))
        else:
            tokens.append(('pre', 0, body))
        i = j + 1
        continue
    if s.startswith('|'):
        rows = []
        while i < len(lines) and lines[i].strip().startswith('|'):
            r = lines[i].strip()
            r = r.replace('\\|', '\x00')
            cells = [c.strip().replace('\x00', '|') for c in r.strip('|').split('|')]
            if not all(re.fullmatch(r':?-{3,}:?', c) for c in cells):
                rows.append(cells)
            i += 1
        tokens.append(('table', ind, rows))
        continue
    m = re.match(r'^!\[(.*?)\]\((.*?)\)\s*$', s)
    if m:
        tokens.append(('img', 0, (m.group(1), m.group(2))))
        i += 1
        continue
    if re.match(r'^\*[^*].*\*$', s):
        tokens.append(('cap', 0, s[1:-1]))
        i += 1
        continue
    if re.match(r'^\*\*(图|实跑图)', s) and s.endswith('**'):
        tokens.append(('figtitle', 0, s[2:-2]))
        i += 1
        continue
    if s == '---':
        tokens.append(('hr', 0, None))
        i += 1
        continue
    if s.startswith('>'):
        tokens.append(('quote', 0, s[1:].strip()))
        i += 1
        continue
    m = re.match(r'^([-*]|\d+\.)\s+(.*)$', s)
    if m:
        tokens.append(('li', ind, (m.group(1), m.group(2))))
        i += 1
        continue
    tokens.append(('p', ind, s))
    i += 1

print('token %d 个，mermaid %d 块' % (len(tokens), len(mermaid_blocks)))


# ---------- 第 2 步：mermaid -> 静态 SVG ----------
os.makedirs(MMD, exist_ok=True)
mmd_page = os.path.join(MMD, 'build_mmd.html')
o = ['<!DOCTYPE html><html><head><meta charset="utf-8"><style>body{background:#fff}</style></head><body>']
for k, body in enumerate(mermaid_blocks):
    o.append('<pre class="mermaid" id="mmd%d">%s</pre>' % (k, esc(body)))
o.append('<script src="mermaid.min.js"></script><script>mermaid.initialize({startOnLoad:true,securityLevel:"loose",theme:"neutral",'
         'flowchart:{htmlLabels:false},themeVariables:{fontFamily:\'Microsoft YaHei\',fontSize:"15px"}});</script></body></html>')
open(mmd_page, 'w', encoding='utf-8').write('\n'.join(o))

ud = os.path.join(os.environ.get('TEMP', MMD), 'malf_print_edge')
os.makedirs(ud, exist_ok=True)
url = 'file:///' + mmd_page.replace('\\', '/')
r = subprocess.run([EDGE, '--headless', '--disable-gpu', '--dump-dom',
                    '--virtual-time-budget=30000', '--user-data-dir=' + ud, url],
                   capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=180)
dom = r.stdout
svgs = re.findall(r'<svg[\s\S]*?</svg>', dom)
# dump-dom 的输出里 svg 按文档顺序排列，与 mermaid 块一一对应（原 pre 已被替换）
if len(svgs) < len(mermaid_blocks):
    raise SystemExit('mermaid 渲染失败：想要 %d 张，只得到 %d 张' % (len(mermaid_blocks), len(svgs)))
svg_files = []
for k in range(len(mermaid_blocks)):
    svg = svgs[k]
    svg = re.sub(r'width="[^"]*"', '', svg, count=1)
    svg = re.sub(r'height="[^"]*"', '', svg, count=1)
    fp = os.path.join(MMD, 'mmd%d.svg' % k)
    open(fp, 'w', encoding='utf-8').write(svg)
    svg_files.append(fp)
print('mermaid 渲染 %d 张' % len(svg_files))


# ---------- 第 3 步：章节划分 ----------
chapters = []   # dict(title, h2, tokens)
front = []      # 封面前的内容（h1、信息表、引用）
for t in tokens:
    if t[0] == 'h1':
        front.append(t)
    elif t[0] == 'h2':
        chapters.append(dict(title=t[2], toks=[]))
    elif chapters:
        chapters[-1]['toks'].append(t)
    else:
        front.append(t)

def slug(text, seen):
    base = re.sub(r'[^0-9A-Za-z\u4e00-\u9fff]+', '-', text).strip('-')[:40] or 'sec'
    k = base
    n = 2
    while k in seen:
        k = base + '-' + str(n)
        n += 1
    seen.add(k)
    return k

seen = set()
for ch in chapters:
    ch['id'] = slug(ch['title'], seen)
    ch['subs'] = []   # (level, text, id)
for ch in chapters:
    for t in ch['toks']:
        if t[0] in ('h3', 'h4'):
            ch['subs'].append((int(t[0][1]), t[2], slug(t[2], seen)))
front_toc = [(c['title'], c['id'], [s for s in c['subs'] if s[0] == 3]) for c in chapters]


# ---------- 第 4 步：token -> HTML ----------
def render_table(rows):
    n = len(rows[0])
    h = ['<table><thead><tr>']
    for c in rows[0]:
        h.append('<th>%s</th>' % inline(c))
    h.append('</tr></thead><tbody>')
    for r in rows[1:]:
        r = r + [''] * (n - len(r))
        # 纯日期的格子不折行（浏览器会在连字符处断开，把 2021-12-29 挤成两行）
        h.append('<tr>' + ''.join('<td%s>%s</td>' % (' class="nw"' if re.fullmatch(r'\d{4}-\d{2}-\d{2}', c.strip()) else '', inline(c))
                                   for c in r[:n]) + '</tr>')
    h.append('</tbody></table>')
    return ''.join(h)

def render_list_run(run):
    """run：本组 li 及挂在 li 上的缩进块。两空格一级。"""
    items = []
    for kind, ind, pay in run:
        if kind == 'li':
            items.append(dict(ind=ind, ordered=pay[0] not in '-*', text=inline(pay[1]), sub=[]))
        else:
            if not items:
                items.append(dict(ind=ind, ordered=False, text='', sub=[]))
            if kind == 'table':
                items[-1]['sub'].append(render_table(pay))
            elif kind == 'p':
                items[-1]['sub'].append('<p>%s</p>' % inline(pay))
            elif kind == 'pre':
                items[-1]['sub'].append('<pre class="code">%s</pre>' % esc(pay))

    def build(lst, lo, hi, indent):
        out = []
        k = lo
        while k < hi:
            it = lst[k]
            if it['ind'] > indent:          # 更深的缩进归上一个兄弟项
                k += 1
                continue
            m = k + 1
            while m < hi and lst[m]['ind'] > indent:
                m += 1
            kids = build(lst, k + 1, m, lst[k + 1]['ind']) if m > k + 1 else ''
            out.append('<li>%s</li>' % (it['text'] + ''.join(it['sub']) + kids))
            k = m
        tag = 'ol' if (lo < hi and lst[lo]['ordered']) else 'ul'
        return '<%s>%s</%s>' % (tag, ''.join(out), tag)

    return build(items, 0, len(items), items[0]['ind'] if items else 0)

def render_tokens(toks):
    out = []
    for kind, ind, pay in toks:
        if kind == 'table':
            out.append(render_table(pay))
        elif kind == 'pre':
            out.append('<pre class="code">%s</pre>' % esc(pay))
        elif kind == 'mermaid':
            out.append('<figure class="mmdfig"><div>%s</div></figure>' % open(svg_files[pay], encoding='utf-8').read())
        elif kind == 'img':
            fp = os.path.join(ROOT, 'docs', pay[1])
            out.append('<figure>%s</figure>' % open(fp, encoding='utf-8').read())
        elif kind == 'cap':
            out.append('<figcaption>%s</figcaption>' % inline(pay))
        elif kind == 'figtitle':
            out.append('<p class="figtitle">%s</p>' % inline(pay))
        elif kind == 'quote':
            out.append('<blockquote>%s</blockquote>' % inline(pay))
        elif kind == 'li':
            out.append('<p>%s</p>' % inline(pay[1]))
        elif kind == 'hr':
            pass
        else:  # p
            out.append('<p>%s</p>' % inline(pay))
    return ''.join(out)

print('渲染章节…')
ch_html = []
for ch in chapters:
    seen2 = set()
    ch['anchor_seen'] = seen2
    # 子节标题的锚点要和目录一致：先给 subs 发 id（已发），渲染时 h3/h4 需复用同一 id
    submap = {}
    for lvl, text, sid in ch['subs']:
        submap.setdefault(text, sid)
    body = []
    k = 0
    toks = ch['toks']
    while k < len(toks):
        t = toks[k]
        if t[0] in ('h3', 'h4'):
            sid = submap.get(t[2], slug(t[2], seen2))
            body.append('<%s id="%s">%s</%s>' % (t[0], sid, inline(t[2]), t[0]))
        elif t[0] == 'h5':
            body.append('<h5>%s</h5>' % inline(t[2]))
        elif t[0] == 'li':
            run = []
            while k < len(toks) and (toks[k][0] == 'li' or (toks[k][1] > 0 and toks[k][0] in ('table', 'p', 'pre'))):
                run.append(toks[k])
                k += 1
            body.append(render_list_run(run))
            continue
        else:
            body.append(render_tokens([t]))
        k += 1
    ch_html.append('\n'.join(body))


# ---------- 第 5 步：拼 HTML ----------
css = '''
:root{--color-text-primary:#1a1a1a;--color-text-tertiary:#6d6d6d;--font-sans:"Microsoft YaHei","SimHei",sans-serif;}
@page{size:A4;margin:18mm 15mm 16mm 15mm;
  @top-center{content:"%%HEADER%%";font-family:"Microsoft YaHei",sans-serif;font-size:8pt;color:#888;}
  @bottom-left{content:"%%FOOTER%%";font-family:"Microsoft YaHei",sans-serif;font-size:8pt;color:#888;}
  @bottom-right{content:"第 " counter(page) " 页 / 共 " counter(pages) " 页";font-family:"Microsoft YaHei",sans-serif;font-size:8pt;color:#888;}}
@page cover{margin:0;
  @top-center{content:none}@bottom-left{content:none}@bottom-right{content:none}}
*{box-sizing:border-box;-webkit-print-color-adjust:exact;print-color-adjust:exact;}
html{font-size:11pt;}
body{font-family:"SimSun","Songti SC",serif;color:#1a1a1a;line-height:1.85;margin:0;}
h1,h2,h3,h4,.figtitle,figcaption,th,.toc,.chidx,.cover *{font-family:"Microsoft YaHei","SimHei",sans-serif;}
h2{font-size:17pt;border-bottom:2.5pt solid #2b4a6b;color:#2b4a6b;padding-bottom:4pt;margin:0 0 10pt;}
h3{font-size:13.5pt;color:#24425e;margin:16pt 0 6pt;border-left:4pt solid #2b4a6b;padding-left:6pt;}
h4{font-size:11.5pt;color:#333;margin:12pt 0 4pt;}
h5{font-size:10pt;color:#2b4a6b;margin:9pt 0 3pt;padding:3pt 0 3pt 7pt;background:#f6f8fa;
  border-left:2.5pt solid #9db4c9;font-weight:600;page-break-after:avoid;}
p{margin:5pt 0;text-align:justify;}
strong{color:#111;}
code{font-family:Consolas,monospace;font-size:9.5pt;background:#f2f2f2;padding:0 3pt;border-radius:2pt;}
pre.code{font-family:Consolas,monospace;font-size:9.5pt;background:#f6f6f6;border:0.5pt solid #ddd;border-left:3pt solid #2b4a6b;
  padding:7pt 9pt;white-space:pre-wrap;line-height:1.5;margin:7pt 0;}
blockquote{margin:8pt 0;padding:6pt 10pt;background:#f5f7fa;border-left:3pt solid #2b4a6b;color:#444;font-family:"Microsoft YaHei",sans-serif;font-size:10pt;}
table{border-collapse:collapse;width:100%;font-size:9.5pt;line-height:1.5;margin:8pt 0;}
th,td{border:0.5pt solid #bbb;padding:4pt 6pt;vertical-align:top;text-align:left;}
th{background:#eef2f6;color:#1a1a1a;font-weight:600;}
tr:nth-child(even) td{background:#fafbfc;}
thead{display:table-header-group;}
tr{page-break-inside:avoid;}
figure{margin:10pt auto;text-align:center;page-break-inside:avoid;max-width:100%;}
figure svg{max-width:100%;height:auto;}
figure.mmdfig{margin:6pt auto;}
figcaption{font-size:8.5pt;color:#555;margin-top:3pt;line-height:1.6;text-align:center;}
.figtitle{font-weight:600;text-align:center;margin:10pt 0 2pt;font-size:10.5pt;color:#24425e;}
/* 封面 */
section.cover{page:cover;height:297mm;display:flex;flex-direction:column;justify-content:center;
  padding:30mm 26mm;background:#fff;border-top:14mm solid #2b4a6b;border-bottom:8mm solid #2b4a6b;page-break-after:always;}
.cover h1{font-size:26pt;color:#2b4a6b;margin:0 0 8pt;letter-spacing:1pt;}
.cover .sub{font-size:13pt;color:#555;margin-bottom:18mm;}
.cover table{font-size:10.5pt;}
.cover .warn{margin-top:16mm;padding:8pt 12pt;border:1pt solid #c33;color:#a00;font-size:10.5pt;font-family:"Microsoft YaHei",sans-serif;}
.cover .gen{margin-top:14mm;color:#888;font-size:9pt;}
/* 目录 */
section.toc{page-break-after:always;}
.toc h2{border-bottom:2.5pt solid #2b4a6b;}
.toc ol{list-style:none;padding-left:0;margin:8pt 0;}
.toc .lv2{font-size:11.5pt;font-weight:600;margin:6pt 0 2pt;}
.toc .lv2 a,.toc .lv3 a{color:#1a1a1a;text-decoration:none;}
.toc .lv3{font-size:10pt;margin:1pt 0 1pt 18pt;color:#333;}
.toc .leaf{float:right;color:#666;font-weight:400;font-size:9pt;}
/* 章节 */
section.chapter{page-break-before:always;}
.chidx{background:#f5f7fa;border:0.5pt solid #dfe6ee;padding:8pt 14pt;margin:0 0 12pt;font-size:9.5pt;}
.chidx .t{font-weight:600;color:#2b4a6b;margin-bottom:3pt;}
.chidx a{color:#24425e;text-decoration:none;}
.chidx .s4{margin-left:16pt;color:#444;}
ul,ol{margin:5pt 0;padding-left:20pt;}
li{margin:3pt 0;}
li table{margin:6pt 0;}
td.nw{white-space:nowrap;}
li p{margin:3pt 0;}
'''

def li_ch(ch):
    if not ch['subs']:
        return ''
    o = ['<div class="chidx"><div class="t">本章索引</div><ol>']
    for lvl, text, sid in ch['subs']:
        o.append('<li class="%s"><a href="#%s">%s</a></li>' % ('s4' if lvl == 4 else 's3', sid, text))
    o.append('</ol></div>')
    return ''.join(o)

css = css.replace('%%HEADER%%', '%s · %s' % (DOC_TITLE, args.label)).replace('%%FOOTER%%', '%s 打印版' % TODAY)

o = ['<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>%s · 打印版</title><style>%s</style></head><body>' % (DOC_TITLE, css)]

# 封面：用 md 开头的信息表
info_rows = None
for t in front:
    if t[0] == 'table':
        info_rows = t[2]
        break
quotes = [t[2] for t in front if t[0] == 'quote']
o.append('<section class="cover"><h1>%s</h1><div class="sub">%s</div>' % (DOC_TITLE, args.sub))
if info_rows:
    o.append(render_table(info_rows))
if quotes:
    # 封面警示框收录卷首全部引言（此前只取第一条，其余被静默丢弃）
    o.append('<div class="warn">%s</div>' % '<br>'.join(inline(q) for q in quotes))
o.append('<div class="gen">打印版由 %s 的 md 生成（%s 生成）。%s<br>格式：A4；每个大章节独立起页并附本章索引；全文索引见下一页。</div></section>'
         % (os.path.basename(SRC), TODAY, args.note))

# 全文目录
o.append('<section class="toc"><h2>全文目录</h2>')
for title, cid, subs in front_toc:
    o.append('<div class="lv2"><a href="#%s">%s</a></div>' % (cid, title))
    for lvl, text, sid in subs:
        o.append('<div class="lv3"><a href="#%s">%s</a></div>' % (sid, text))
o.append('</section>')

# 各章
for ch, body in zip(chapters, ch_html):
    o.append('<section class="chapter" id="%s"><h2>%s</h2>%s%s</section>' % (ch['id'], ch['title'], li_ch(ch), body))
o.append('</body></html>')
open(OUT_HTML, 'w', encoding='utf-8').write('\n'.join(o))
print('HTML 写好：%s（%.1f MB）' % (OUT_HTML, os.path.getsize(OUT_HTML) / 1e6))


# ---------- 第 6 步：PDF ----------
url = 'file:///' + OUT_HTML.replace('\\', '/')
if os.path.exists(OUT_PDF):          # 先删旧的：文件被占用时 Edge 不报错也不覆盖，会留下上一版
    try:
        os.remove(OUT_PDF)
    except OSError as e:
        raise SystemExit('旧的 PDF 删不掉（可能正被打开）：%s' % e)
r = subprocess.run([EDGE, '--headless', '--disable-gpu', '--print-to-pdf=' + OUT_PDF,
                    '--no-pdf-header-footer', '--virtual-time-budget=60000',
                    '--user-data-dir=' + ud, url],
                   capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=300)
if not os.path.exists(OUT_PDF):
    print(r.stdout[-2000:], r.stderr[-2000:])
    raise SystemExit('PDF 生成失败')
import pymupdf as fitz
doc = fitz.open(OUT_PDF)
print('PDF 写好：%s，%d 页，%.1f MB' % (OUT_PDF, doc.page_count, os.path.getsize(OUT_PDF) / 1e6))
