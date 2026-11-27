# -*- coding: utf-8 -*-
"""为短视频生成中文配音（edge-tts）+ 字幕 + 场景时间轴。

流程：
  1. 按场景写旁白文案，合成 mp3，测实际时长
  2. 按实际时长自动排出场景时间轴 timeline.json（声画严格对齐）
  3. 输出 voice.srt（硬字幕，ffmpeg 烧进画面）
输出 data/processed/video/voice/
用法: python lab/video/make_voice.py
"""
import asyncio, os, sys, json, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')

OUT = os.path.join(ROOT, 'data', 'processed', 'video', 'voice')
os.makedirs(OUT, exist_ok=True)
os.environ['HTTPS_PROXY'] = 'http://127.0.0.1:7897'
os.environ['HTTP_PROXY'] = 'http://127.0.0.1:7897'

import edge_tts
FF = os.path.join(ROOT, 'lab', 'video', 'ffmpeg_dist', 'ffmpeg-9.1-essentials_build', 'bin')
FFMPEG = os.path.join(FF, 'ffmpeg.exe')
FFPROBE = os.path.join(FF, 'ffprobe.exe')

VOICE = 'zh-CN-YunjianNeural'
RATE = '+8%'
PITCH = '-2Hz'

# 场景 -> 旁白句子列表。文本已精简到适合口播长度。
SCENES = [
    ('s0', '开场', '', [
        '这是一条日线的完整旅程。',
        '它从全市场五百五十六万根日线里被挑出来，经过 MALF 两层加工，',
        '最后变成下游能直接读的位置坐标。']),
    ('s1', '上游：原始数据', '全 A 股后复权日线，只用最高价和最低价', [
        '先看上游。全 A 股后复权日线，五百五十六万根，五千三百二十八只标的。',
        '价格比较域是后复权价乘一百再取整，只用最高价和最低价。',
        '上游只做一件事：把每天的最高价和最低价摆成一条可比的价格序列。']),
    ('s2', '加工 · 小波段层', '从一根日线到一个有生有死的小波段', [
        '加工第一层是小波段。止跌后上破盘整高值那根，就是出生，记第一只。',
        '每刷新一次新高记一只，这就是新高第几只。',
        '分形确认出更高的低点，守护点跟着往上抬；击穿守护点，当天结束。',
        '全市场出生二十六万八千条，死亡二十六万四千条；只数中位只有三四只——多数小波段一辈子就创新高三四次。']),
    ('s3', '加工 · 大波段层', '同一条价格线，跑第二遍规则', [
        '第二层是大波段。不是另画一套图，是从小波段推出来。',
        '四条细则已签署：前顶取上一条同向小波段；过前顶那根的加一加在自己身上；换守护点取整段回调最低点。',
        '旧大波段死亡时，新大波段倒算继承读数，占百分之三十八。',
        '两层各数各的：小波段快死，大波段慢活，谁也替不了谁报。']),
    ('s4', '两层快照与分位', '每根日线都能读到的位置信息', [
        '每根日线上两层各有一张快照：方向、推进只数、未推进时长、年龄、HL 次数、三态。',
        '放在一起对：同向占一半，小空大在两成三，小逆大两成，都空不到六成之一。',
        '分位是把自己放进历史里比，池不足三十条就不给数。',
        '大波段采样八万六千九百点，推进分位超过零点九的占百分之二十四。']),
    ('s5', '下游：四个系统', 'MALF 只是位置读数，谁接谁由下游自己定', [
        '下游四个系统，接入程度完全不同。',
        'arc-pinbar 是唯一真接进信号链的：守护点当关键位，方向加只数判顺势。但只接到 MINI 层，停滞读数是空函数，分位没有，默认还是关的。',
        '立花义正概念同源，原书写顺势而为加逆向操作法，还有专章讲大波段小波段。但原书没有顺大势逆小势这句，那是后世概括，也没有可复用实现。',
        '达瓦斯明确不接，禁用清单里 MALF 和立花都在；情绪交易法是市场层，尺度对不上。']),
    ('s6', '现在到哪一步', '', [
        '规则已定稿签署，引擎全市场实跑通过，三十六例测试全绿。下游只有一个真开始。',
        '下一步是把 arc-pinbar 的 Go 版 MALF 对齐到 v3.1：补停滞读数、补分位、默认打开。这是 MALF 从规则走到有人用最近的一步。']),
]

# 场景之间的停顿（秒）
GAP = 0.55
LEAD = 1.0          # 片头留白
TAIL = 1.6          # 片尾留白


def dur(path):
    r = subprocess.run([FFPROBE, '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', path],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def srt_time(t):
    ms = int(round((t - int(t)) * 1000))
    s = int(t)
    if ms >= 1000:
        s += 1; ms -= 1000
    h, s = divmod(s, 3600); m, s = divmod(s, 60)
    return '%02d:%02d:%02d,%03d' % (h, m, s, ms)


async def synth(idx, name, text):
    out = os.path.join(OUT, '%02d_%s.mp3' % (idx, name))
    if os.path.exists(out) and os.path.getsize(out) > 1000:
        return out
    c = edge_tts.Communicate(text, VOICE, rate=RATE, pitch=PITCH)
    await c.save(out)
    return out


async def main():
    segs = []          # {scene, idx, name, text, path, dur}
    counter = 0
    for sid, title, sub, lines in SCENES:
        for j, text in enumerate(lines):
            p = await synth(counter, '%s_%d' % (sid, j), text)
            d = dur(p)
            segs.append(dict(scene=sid, idx=counter, name='%s_%d' % (sid, j), text=text,
                             path=p.replace('\\', '/'), dur=d))
            counter += 1

    # ---- 排时间轴 ----
    timeline = []
    t = LEAD
    for si, (sid, title, sub, lines) in enumerate(SCENES):
        my = [s for s in segs if s['scene'] == sid]
        # 句间小停顿
        inner = 0.28 * (len(my) - 1)
        span = sum(s['dur'] for s in my) + inner
        sc = dict(id=sid, title=title, sub=sub, t0=round(t, 2), dur=round(span, 2),
                  lines=[dict(idx=s['idx'], text=s['text'], path=s['path'],
                              t0=round(t + sum(x['dur'] for x in my[:k]) + inner * k, 2),
                              dur=round(s['dur'], 2),
                              t1=round(t + sum(x['dur'] for x in my[:k]) + inner * k + s['dur'], 2))
                         for k, s in enumerate(my)])
        timeline.append(sc)
        t += span + GAP
    total = t + TAIL

    with open(os.path.join(OUT, 'timeline.json'), 'w', encoding='utf-8') as f:
        json.dump(dict(total=round(total, 2), scenes=timeline, segs=segs), f, ensure_ascii=False, indent=1)

    # ---- 硬字幕 ----
    with open(os.path.join(OUT, 'voice.srt'), 'w', encoding='utf-8') as f:
        n = 0
        for sc in timeline:
            for ln in sc['lines']:
                n += 1
                f.write('%d\n%s --> %s\n%s\n\n' % (n, srt_time(ln['t0']), srt_time(ln['t1']), ln['text']))

    # ---- 拼接顺序（给 ffmpeg concat 用） ----
    with open(os.path.join(OUT, 'playlist.txt'), 'w', encoding='utf-8') as f:
        for sc in timeline:
            for ln in sc['lines']:
                f.write('file \'%s\'\n' % ln['path'])

    speech = sum(s['dur'] for s in segs)
    print('语音总长 %.1fs；全片 %.1fs；语速 %.2f 字/秒' % (
        speech, total, sum(len(s['text']) for s in segs) / speech))
    for sc in timeline:
        print('  %-3s %6.2f-%6.2fs  %d 句  %s' % (sc['id'], sc['t0'], sc['t0'] + sc['dur'],
                                                 len(sc['lines']), sc['title']))
    print('\n字幕 ->', os.path.join(OUT, 'voice.srt'))


asyncio.run(main())
