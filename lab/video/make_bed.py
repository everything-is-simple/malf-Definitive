# -*- coding: utf-8 -*-
"""生成低音量环境音乐床（60 秒无缝循环）+ 最终成片的音频混合与响度规范。

环境床：几个低频正弦叠加 + 缓慢 LFO 起伏，做成垫底，不抢人声。
输出：data/processed/video/voice/bed.wav
用法: python lab/video/make_bed.py
"""
import os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')
BIN = os.path.join(ROOT, 'lab', 'video', 'ffmpeg_dist', 'ffmpeg-9.1-essentials_build', 'bin')
FFMPEG = os.path.join(BIN, 'ffmpeg.exe')
OUT = os.path.join(ROOT, 'data', 'processed', 'video', 'voice', 'bed.wav')
DUR = 60

# 低音垫：C 大调五度 + 八度，带慢速呼吸
expr = (
    "0.30*sin(2*PI*65.41*t)*exp(-0.0*t)"
    " +0.18*sin(2*PI*98.00*t)"
    " +0.12*sin(2*PI*130.81*t)"
    " +0.10*sin(2*PI*196.00*t)"
    " +0.06*sin(2*PI*261.63*t)"
)
# 缓慢起伏（8-11 秒周期）+ 极轻的高频空气感
lf = (
    "(0.75+0.25*sin(2*PI*t/9.0))*(0.80+0.20*sin(2*PI*t/11.0+1.2))"
)
air = "0.012*sin(2*PI*1046.5*t)*sin(2*PI*t/7.3)"

args = [FFMPEG, '-y', '-f', 'lavfi', '-i', "aevalsrc='%s*%s+%s':s=44100:d=%d" % (expr, lf, air, DUR),
        '-af', 'afade=t=in:st=0:d=3,afade=t=out:st=%d:d=4,volume=0.85' % (DUR - 4),
        '-ar', '44100', '-ac', '1', OUT]
r = subprocess.run(args, capture_output=True, text=True)
if r.returncode != 0:
    print(r.stderr[-2000:])
    raise SystemExit('环境音乐生成失败')
print('环境音乐 ->', OUT, '%.1f MB' % (os.path.getsize(OUT) / 1048576))
