# -*- coding: utf-8 -*-
"""合成成片：画面帧 + 中文配音 + 硬字幕。

输入：data/processed/video/frames/*.jpg（30fps 序列）、voice/*.mp3（按时间轴拼接）、voice/voice.srt
输出：data/processed/video/MALF_v3.1_工作流程全览.mp4
用法: python lab/video/build_video.py
"""
import json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding='utf-8')

V = os.path.join(ROOT, 'data', 'processed', 'video')
FRAMES = os.path.join(ROOT, 'lab', 'video', 'frames_seq')
VOICE = os.path.join(V, 'voice')
BIN = os.path.join(ROOT, 'lab', 'video', 'ffmpeg_dist', 'ffmpeg-9.1-essentials_build', 'bin')
FFMPEG = os.path.join(BIN, 'ffmpeg.exe')
FFPROBE = os.path.join(BIN, 'ffprobe.exe')
OUT = os.path.join(V, 'MALF_v3.1_工作流程全览.mp4')

tl = json.load(open(os.path.join(VOICE, 'timeline.json'), encoding='utf-8'))
total = tl['total']
nframes = sorted(os.listdir(FRAMES))
print('帧目录 %d 张，总时长 %.2fs' % (len(nframes), total))


def run(args, desc):
    print('-> ' + desc)
    r = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace')
    if r.returncode != 0:
        print(r.stderr[-3000:])
        raise SystemExit('失败：' + desc)
    return r


# ---------- 1. 拼配音：每句按时间轴放到对应位置 ----------
audio_parts = []
for sc in tl['scenes']:
    for ln in sc['lines']:
        audio_parts.append((ln['t0'], ln['path'], ln['dur']))
audio_parts.sort()

# 先生成一条带静音间隔的完整音轨
concat = os.path.join(VOICE, 'concat.txt')
with open(concat, 'w', encoding='utf-8') as f:
    cur = 0.0
    for t0, p, d in audio_parts:
        gap = t0 - cur
        if gap > 0.02:
            f.write("file 'silence_%.3f.wav'\n" % gap)
        f.write("file '%s'\n" % p.replace('\\', '/'))
        cur = t0 + d
    f.write("file 'silence_%.3f.wav'\n" % max(0.2, total - cur))
print('拼接 %d 段语音' % len(audio_parts))

# 生成各长度的静音 wav（复用几个）
SIL = os.path.join(VOICE, 'sil')
os.makedirs(SIL, exist_ok=True)
need = set()
for t0, p, d in audio_parts:
    pass
for sc in tl['scenes']:
    for ln in sc['lines']:
        need.add(round(ln['t0'], 3))
gaps = []
cur = 0.0
for t0, p, d in audio_parts:
    if t0 - cur > 0.02:
        gaps.append(round(t0 - cur, 3))
    cur = t0 + d
gaps.append(round(max(0.2, total - cur), 3))
for g in set(gaps):
    wav = os.path.join(SIL, 'silence_%.3f.wav' % g)
    if not os.path.exists(wav):
        subprocess.run([FFMPEG, '-y', '-f', 'lavfi', '-i', 'anullsrc=r=44100:cl=mono',
                        '-t', '%.3f' % g, wav], capture_output=True)

# 逐段拼（用 adelay 更稳：一条命令，按 t0 延迟叠加）
args = [FFMPEG, '-y']
for t0, p, d in audio_parts:
    args += ['-i', p]
filt = []
for i, (t0, p, d) in enumerate(audio_parts):
    filt.append('[%d:a]adelay=%d|%d[a%d]' % (i, int(t0 * 1000), int(t0 * 1000), i))
mix = ''.join('[a%d]' % i for i in range(len(audio_parts))) + \
    'amix=inputs=%d:duration=longest:normalize=0[out]' % len(audio_parts)
args += ['-filter_complex', ';'.join(filt) + ';' + mix, '-map', '[out]',
         '-t', '%.3f' % total, '-ar', '44100', '-ac', '1',
         os.path.join(VOICE, 'voice_track.m4a')]
run(args, '合成语音轨（按时间轴对齐）')

# ---------- 2. 画面 + 语音 + 硬字幕 ----------
# 自己生成 ASS（比 SRT 好控：字体、字号、描边、位置都固定）
def ass_time(t):
    cs = int(round((t - int(t)) * 100))
    s = int(t)
    if cs == 100:
        s += 1; cs = 0
    h, s = divmod(s, 3600); m, s = divmod(s, 60)
    return '%d:%02d:%02d.%02d' % (h, m, s, cs)


ASS = os.path.join(VOICE, 'voice.ass')
with open(os.path.join(VOICE, 'voice.srt'), encoding='utf-8') as f:
    raw = f.read().replace('\r\n', '\n').strip()
blocks = [b for b in raw.split('\n\n') if b.strip()]
with open(ASS, 'w', encoding='utf-8') as f:
    f.write('[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n'
            'WrapStyle: 0\nScaledBorderAndShadow: yes\n\n')
    f.write('[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, '
            'OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, '
            'Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, '
            'MarginV, Encoding\n')
    f.write('Style: Default,Microsoft YaHei,42,&H00FFFFFF,&H000000FF,&H00101010,&H80000000,'
            '0,0,0,0,100,100,0,0,1,3.2,1.4,2,60,60,52,1\n\n')
    f.write('[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n')
    for b in blocks:
        ls = b.split('\n')
        if len(ls) < 3:
            continue
        a, z = ls[1].split(' --> ')
        txt = '\n'.join(ls[2:]).replace('\n', '\\N')
        f.write('Dialogue: 0,%s,%s,Default,,0,0,0,,%s\n' % (
            ass_time(int(a[0:2]) * 3600 + int(a[3:5]) * 60 + float(a[6:9].replace(',', '.'))),
            ass_time(int(z[0:2]) * 3600 + int(z[3:5]) * 60 + float(z[6:9].replace(',', '.'))),
            txt))
print('ASS ->', ASS)

vf = "scale=1920:1080:flags=lanczos,fps=30"
# libass 的 filter 参数里，Windows 路径的盘符冒号要转义
sub = ASS.replace('\\', '/').replace(':', r'\:')
fontsdir = r'C\:/Windows/Fonts'
vsub = "ass=filename='%s':fontsdir='%s'" % (sub, fontsdir)
args = [FFMPEG, '-y',
        '-framerate', '30', '-i', os.path.join(FRAMES, 'f%08d.jpg'),
        '-i', os.path.join(VOICE, 'voice_track.m4a'),
        '-stream_loop', '-1', '-i', os.path.join(VOICE, 'bed.wav'),
        '-vf', vf + ',' + vsub,
        '-filter_complex',
        '[1:a]volume=1.0[vo];[2:a]volume=0.085,afade=t=in:st=0:d=2,'
        'afade=t=out:st=%d:d=3[bed];[vo][bed]amix=inputs=2:duration=first:normalize=0,'
        'loudnorm=I=-16:TP=-1.5:LRA=11[aout]' % (total - 3),
        '-map', '0:v', '-map', '[aout]',
        '-c:v', 'libx264', '-preset', 'medium', '-crf', '19',
        '-pix_fmt', 'yuv420p', '-r', '30', '-g', '60',
        '-c:a', 'aac', '-b:a', '192k', '-ar', '44100',
        '-movflags', '+faststart', '-shortest', OUT]
run(args, '合成成片（画面+语音+字幕）')

r = subprocess.run([FFPROBE, '-v', 'error', '-show_entries',
                    'format=duration,size:stream=codec_name,width,height,r_frame_rate',
                    '-of', 'default=nw=1', OUT], capture_output=True, text=True)
print(r.stdout)
print('成片 ->', OUT, '%.1f MB' % (os.path.getsize(OUT) / 1048576))
