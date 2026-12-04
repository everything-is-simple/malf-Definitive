# -*- coding: utf-8 -*-
"""阅读版生成：定义稿 md -> 同目录 <同名>-阅读版.md（图片全部内嵌 base64 PNG）。

起因：客户端 md 预览读不到相对路径 SVG，mermaid 代码块渲染失败。
做法：编号图 SVG + mermaid 缓存 SVG -> Chrome 截图 PNG -> data URI 内嵌。
不改 md 原文。mermaid 缓存来自 build_print_doc.py（.workbuddy/tmp/mmd/mmd*.svg），
若缓存缺失或数量不对，先对同一份 md 跑一次 build_print_doc.py。

用法：
  python lab/build_reading_md.py
  python lab/build_reading_md.py --src "docs/05-权威/MALF增强版v3.1A股权威定义-2026-12-03.md"
"""
import argparse
import base64
import os
import re
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ap = argparse.ArgumentParser()
ap.add_argument('--src', default='docs/05-权威/MALF增强版v3.1A股权威定义-2026-12-03.md', help='源 md（相对项目根或绝对路径）')
args = ap.parse_args()
SRC = args.src if os.path.isabs(args.src) else os.path.join(ROOT, args.src)
assert os.path.exists(SRC), '源文件不存在：' + SRC
STEM = os.path.splitext(os.path.basename(SRC))[0]
OUT = os.path.join(os.path.dirname(SRC), STEM + '-阅读版.md')
FIGS = os.path.join(ROOT, 'docs', 'malf-definitive-figs')
MMD = os.path.join(ROOT, '.workbuddy', 'tmp', 'mmd')
PNG_DIR = os.path.join(ROOT, '.workbuddy', 'tmp', 'reading_png')
def _find_browser():
    env = os.environ.get('MALF_BROWSER')
    if env and os.path.exists(env):
        return env
    for p in (r'C:\Program Files\Google\Chrome\Application\chrome.exe',
              r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
              r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
              r'C:\Program Files\Microsoft\Edge\Application\msedge.exe'):
        if os.path.exists(p):
            return p
    raise SystemExit('找不到 Chrome / Edge')


CHROME = _find_browser()
SCALE = 2


def svg_size(svg):
    m = re.search(r'viewBox="([\d.\-]+) ([\d.\-]+) ([\d.]+) ([\d.]+)"', svg)
    if m:
        return float(m.group(3)), float(m.group(4))
    w = re.search(r'width="([\d.]+)', svg)
    h = re.search(r'height="([\d.]+)', svg)
    if w and h:
        return float(w.group(1)), float(h.group(1))
    return 800, 500


def to_png(svg_path, png_path):
    svg = open(svg_path, encoding='utf-8').read()
    w, h = svg_size(svg)
    w, h = int(w) + 2, int(h) + 2
    page = png_path + '.html'
    open(page, 'w', encoding='utf-8').write(
        '<!DOCTYPE html><html><head><meta charset="utf-8">'
        '<style>body{margin:0;background:#fff}svg{display:block}</style></head><body>'
        + svg + '</body></html>')
    if os.path.exists(png_path):
        os.remove(png_path)
    subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--no-first-run',
                    '--user-data-dir=' + tempfile.mkdtemp(),
                    '--window-size=%d,%d' % (w, h),
                    '--force-device-scale-factor=%d' % SCALE,
                    '--screenshot=' + png_path,
                    'file:///' + page.replace('\\', '/')],
                   capture_output=True, timeout=120)
    if not os.path.exists(png_path):
        raise SystemExit('PNG 渲染失败：' + svg_path)
    return png_path


def data_uri(png_path):
    return 'data:image/png;base64,' + base64.b64encode(open(png_path, 'rb').read()).decode()


def main():
    os.makedirs(PNG_DIR, exist_ok=True)
    src = open(SRC, encoding='utf-8').read()

    # mermaid 块数
    blocks = re.findall(r'```mermaid\n([\s\S]*?)```', src)
    svgs = sorted(os.listdir(MMD))
    mmd_svgs = [os.path.join(MMD, 'mmd%d.svg' % k) for k in range(len(blocks))]
    for p in mmd_svgs:
        if not os.path.exists(p):
            raise SystemExit('mermaid 缓存缺失，先跑 python lab/build_print_doc.py')
    print('mermaid %d 块，编号图 %d 张' % (len(blocks), len(re.findall(r'!\[[^\]]*\]\(malf-definitive-figs/[^)]+\)', src))))

    # 1) mermaid -> PNG data URI，按出现顺序替换
    idx = [0]

    def repl_mmd(m):
        k = idx[0]
        idx[0] += 1
        png = to_png(mmd_svgs[k], os.path.join(PNG_DIR, 'mmd%d.png' % k))
        return '![流程图%d](%s)' % (k + 1, data_uri(png))

    out = re.sub(r'```mermaid\n[\s\S]*?```', repl_mmd, src)

    # 2) 编号图 SVG -> PNG data URI
    cache = {}

    def repl_img(m):
        alt, rel = m.group(1), m.group(2)
        fp = os.path.join(ROOT, 'docs', rel)
        if rel not in cache:
            name = os.path.splitext(os.path.basename(rel))[0]
            png = to_png(fp, os.path.join(PNG_DIR, name + '.png'))
            cache[rel] = data_uri(png)
        return '![%s](%s)' % (alt, cache[rel])

    out = re.sub(r'!\[([^\]]*)\]\((malf-definitive-figs/[^)]+)\)', repl_img, out)

    open(OUT, 'w', encoding='utf-8').write(out)
    print('阅读版写好：%s（%.1f MB）' % (OUT, os.path.getsize(OUT) / 1e6))


if __name__ == '__main__':
    main()
