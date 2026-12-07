# -*- coding: utf-8 -*-
"""左眼每日产物的历史重建驱动（问题清单 L-02 / 左眼草案 Q-5；用户 2026-12-07 裁决：60 日、分晚跑）。

每日脚本每跑一天都要重新读一遍全市场 K 线（约 140 秒）再跑引擎（约 10–15 分钟），
所以这里按日逐个调用 `lab/daily_state.py --asof`，本脚本只负责排队、校验、落位和留痕。

用法：
  python lab/rebuild_history.py --plan-only              只列计划与各日现状，不跑、不写任何文件
  python lab/rebuild_history.py --budget-minutes 240 --avoid 19:00-21:30
                                                         跑到预算用完或快撞上避开时段为止；
                                                         可反复运行，自动跳过已完成日期
  python lab/rebuild_history.py --finalize               只补 diff（全部日期完成后会自动做一次）

规则：
  - 窗口：截至计划日（首次建计划时产线里最新的「当日实跑」日）的最近 N 个交易日，从最近的日期往前做。
  - 某日要不要重建：缺文件，或仍是旧格式（没有 big_id 列）→ 重建；当日实跑且已是新格式 → 不动。
  - 并行（--workers，默认 3，2026-12-07 用户裁决）：同一天数级别的引擎各自单进程，互不共享暂存；
    进度文件有锁，先完成先落位。
  - 重建先写到暂存目录，校验通过才落位；被替换的旧文件（state / summary / diff）先备份。
  - 不写 last_run.json；排队期间不动 last_diff.json（diff 在收尾时按日期升序统一补，再还原）。
  - 不出日报：历史日报不重出（T-115 的 Q-8 / Q-9 裁决；日报的「行业指数」一节也只有最新截面）。
  - 三道刹车（2026-12-07 下午补）：底座 K 线最近 10 分钟内被改过就不开工；标的数少于 5,800 的产物不落位；
    连续 3 天失败就停。起因：当天 15:08–15:27 底座里出现一个坏值（某行开盘价带 `%`），17 天接连读库失败。

产出：
  data/processed/history/rebuild_progress.json                 计划、每日结果、失败记录
  data/processed/history/rebuild_logs/rebuild_<日期>.log       每日脚本的输出
  data/processed/history/daily_backup_pre_rebuild_<计划日>/    被替换的旧文件
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'lab'))

HIST = os.path.join(ROOT, 'data', 'processed', 'history')
OUT = os.path.join(HIST, 'daily')
STAGE = os.path.join(HIST, 'rebuild_stage')
LOGS = os.path.join(HIST, 'rebuild_logs')
PROGRESS = os.path.join(HIST, 'rebuild_progress.json')
LOCK = os.path.join(HIST, 'rebuild.lock')
CAL_FILE = r'D:\new_tdx64\vipdoc\sh\lday\sh000001.day'      # 交易日历唯一来源（AQ-11 C1）

PLAN_FORMAT = 'identity-v1'        # 产物格式标记：state 含 big_id 等六个走势身份列
IDENTITY_COL = 'big_id'
FIRST_EST_S = 1200                 # 没有实测前的单日耗时估计
EST_LAST = 3                       # 用最近几次实测的最大值 × 1.25 估计下一次
MAX_ERRORS = 40                    # 只容忍 too_short（新上市）；非 too_short 的错误另有一律判失败的检查。
                                  # too_short 数随日期回看而增加（60 日窗口实测：越早的日期越多，15 → 33），
                                  # 2026-12-08 由 30 调为 40：09-07 / 09-04 两天只因 32 / 33 > 30 被判失败（T-127）
MIN_FRESH = 1000
MIN_ROWS = 4000
MIN_STOCKS = 5800                  # 标的数（含退市）：底座只写了一半时会明显变少
MAX_CONSEC_FAIL = 3                # 连续失败这么多天就停，不逐日空转（2026-12-07 下午 17 天连败的教训）
QUIESCENT_S = 600                  # 底座 K 线最近 10 分钟内被改过就不开工：防读到写了一半的文件
WORKERS_DEFAULT = 3                # 并行天数（用户 2026-12-07 裁决：3 并行；1 = 逐日串行）
BARS = os.path.join(ROOT, 'data', 'raw', 'history', 'bars_all_history.csv')   # 每日脚本的引擎输入
STALE_LOCK_S = 8 * 3600
DAILY_FILES = ['state_%s.csv', 'summary_%s.json', 'diff_%s.csv', 'diff_%s.json']


# ---------- 纯函数（tests/test_rebuild_history.py 覆盖） ----------
def plan_days(calendar, end, n):
    """截至 end 的最近 n 个交易日（降序）。calendar 是 YYYYMMDD 整数序列。"""
    end_i = int(end.replace('-', ''))
    days = [d for d in calendar if d <= end_i]
    if len(days) < n:
        sys.exit('日历里截至 %s 只有 %d 个交易日，不足 %d 个' % (end, len(days), n))
    return ['%04d-%02d-%02d' % (d // 10000, d // 100 % 100, d % 100) for d in days[-n:]][::-1]


def classify(exists, has_identity, asof, date):
    """某日的现状：missing / replace / done / as_run_current。"""
    if not exists:
        return 'missing'
    if has_identity and asof is None:
        return 'as_run_current'            # 当日实跑、已是新格式：不拿重建覆盖实跑
    if has_identity and asof == date:
        return 'done'
    return 'replace'


def check_output(header, summary, date, rows):
    """暂存产物能不能落位；返回问题清单（空 = 可以）。"""
    p = []
    if IDENTITY_COL not in header:
        p.append('缺 %s 列（仍是旧格式）' % IDENTITY_COL)
    if summary.get('date') != date:
        p.append('末根 %s ≠ %s' % (summary.get('date'), date))
    if summary.get('asof') != date:
        p.append('summary.asof = %r ≠ %s' % (summary.get('asof'), date))
    if rows < MIN_ROWS:
        p.append('行数 %d < %d' % (rows, MIN_ROWS))
    if (summary.get('stocks') or 0) < MIN_STOCKS:
        p.append('标的数 %s < %d（底座可能只写了一半）' % (summary.get('stocks'), MIN_STOCKS))
    if (summary.get('fresh') or 0) < MIN_FRESH:
        p.append('当日有效 %s < %d' % (summary.get('fresh'), MIN_FRESH))
    errs = summary.get('errors') or []
    if (summary.get('error_n') or 0) > MAX_ERRORS:
        p.append('错误数 %s > %d' % (summary.get('error_n'), MAX_ERRORS))
    other = [e for e in errs if not str(e[-1]).endswith('too_short')]
    if other:
        p.append('有非 too_short 的错误：%s' % other[0])
    return p


def fits(elapsed_s, est_s, budget_s):
    """预算内还放得下一天吗；budget_s ≤ 0 表示不限。"""
    return budget_s <= 0 or elapsed_s + est_s <= budget_s


def fits_parallel(elapsed_s, est_s, in_flight, budget_s):
    """并行下再发一天，预算够不够：已耗 + 在跑各一天的预计 + 新一天。budget_s ≤ 0 不限。"""
    if budget_s <= 0:
        return True
    return elapsed_s + est_s * (in_flight + 1) <= budget_s


def stage_dir(d):
    """某天的暂存目录：按天隔离，并行时互不覆盖。"""
    return os.path.join(STAGE, d)


def parse_avoid(text):
    """'HH:MM-HH:MM' → (起, 止)；None → None。"""
    if not text:
        return None
    try:
        a, b = text.split('-')
        h1, m1 = (int(x) for x in a.split(':'))
        h2, m2 = (int(x) for x in b.split(':'))
        lo, hi = dt.time(h1, m1), dt.time(h2, m2)
    except ValueError:
        lo = hi = None
    if lo is None or hi is None or lo >= hi:
        sys.exit('--avoid 要写成 HH:MM-HH:MM，例如 19:00-21:30：%r' % text)
    return lo, hi


def hits_avoid(now, est_s, avoid):
    """[现在, 现在 + 1.5 × 估计] 是否与避开时段相交。"""
    if not avoid:
        return False
    end = dt.datetime.combine(dt.date.today(), now) + dt.timedelta(seconds=est_s * 1.5)
    end_t = min(end.time(), dt.time(23, 59, 59))
    return end_t > avoid[0] and now < avoid[1]


def base_quiet(mtime, now):
    """底座 K 线是否已静默满 QUIESCENT_S 秒（没人正在写它）。"""
    return now - mtime >= QUIESCENT_S


def stop_after_failures(consec):
    """连续失败这么多天就停。"""
    return consec >= MAX_CONSEC_FAIL


def estimate(durations):
    """下一次单日耗时估计（秒）：没有实测用 1200，否则最近 3 次的最大值 × 1.25。"""
    if not durations:
        return FIRST_EST_S
    return int(max(durations[-EST_LAST:]) * 1.25)


# ---------- 现场 ----------
def calendar():
    if not os.path.exists(CAL_FILE):
        sys.exit('读不到交易日历 %s' % CAL_FILE)
    b = open(CAL_FILE, 'rb').read()
    out = []
    for i in range(len(b) // 32):
        d = struct.unpack('<i', b[i * 32:i * 32 + 4])[0]
        if d >= 19900101:
            out.append(d)
    return out


def _state(d):
    return os.path.join(OUT, 'state_%s.csv' % d)


def _summary(d):
    return os.path.join(OUT, 'summary_%s.json' % d)


def _load_json(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def day_status(d):
    """(现状, 说明)。现状：missing / replace / done / as_run_current。"""
    sp, jp = _state(d), _summary(d)
    if not os.path.exists(sp):
        return 'missing', '缺 state'
    with open(sp, encoding='utf-8-sig', newline='') as f:
        header = next(csv.reader(f), [])
    asof = _load_json(jp).get('asof') if os.path.exists(jp) else '<无 summary>'
    st = classify(True, IDENTITY_COL in header, asof, d)
    note = {'replace': '旧格式（%d 列%s），重建后替换' % (len(header), '' if asof is None else '，此前重建过'),
            'done': '已是新格式', 'as_run_current': '当日实跑、已是新格式，不动'}[st]
    return st, note


def latest_as_run():
    best = None
    for f in os.listdir(OUT) if os.path.isdir(OUT) else []:
        if not (f.startswith('state_') and f.endswith('.csv')):
            continue
        d = f[len('state_'):-len('.csv')]
        jp = _summary(d)
        if os.path.exists(jp) and _load_json(jp).get('asof') is None and (best is None or d > best):
            best = d
    return best or sys.exit('产线目录里没有「当日实跑」的 state，定不了计划日')


def load_progress():
    return _load_json(PROGRESS) if os.path.exists(PROGRESS) else None


def save_progress(prog):
    tmp = PROGRESS + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(prog, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PROGRESS)


def create_plan(a):
    end = a.end or latest_as_run()
    backup = os.path.join(HIST, 'daily_backup_pre_rebuild_%s' % end.replace('-', ''))
    return dict(
        plan=dict(created=dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), end=end, days_n=a.days,
                  format=PLAN_FORMAT, backup_dir=os.path.relpath(backup, ROOT).replace('\\', '/'),
                  days=plan_days(calendar(), end, a.days),
                  rule='从最近日期往前；缺文件或旧格式才重建；当日实跑的新格式不动'),
        done={}, failed={}, skipped={}, finalized={})


def _now():
    return dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')


def _rel(p):
    return os.path.relpath(p, ROOT).replace('\\', '/')


def _sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def backup_existing(d, prog):
    """把将被替换的旧文件复制到备份目录（已有的备份不覆盖）；返回备份了的文件名。"""
    bd = os.path.join(ROOT, prog['plan']['backup_dir'], 'daily')
    os.makedirs(bd, exist_ok=True)
    done = []
    for pat in DAILY_FILES:
        name = pat % d
        src, dst = os.path.join(OUT, name), os.path.join(bd, name)
        if os.path.exists(src) and not os.path.exists(dst):
            shutil.copy2(src, dst)
            done.append(name)
    return done


PROG_LOCK = threading.Lock()       # 并行时保护 prog 的读写与落盘


def build_one(prog, d):
    """重建一天：暂存 → 校验 → 备份旧文件 → 落位。成功返回 True。可在线程里并发调用。"""
    stage = stage_dir(d)
    if os.path.isdir(stage):
        shutil.rmtree(stage)
    os.makedirs(stage)
    os.makedirs(LOGS, exist_ok=True)
    log = os.path.join(LOGS, 'rebuild_%s.log' % d)
    t = time.time()
    with open(log, 'w', encoding='utf-8') as fh:
        rc = subprocess.call([sys.executable, os.path.join(ROOT, 'lab', 'daily_state.py'),
                              '--asof', d, '--out-dir', stage],
                             stdout=fh, stderr=subprocess.STDOUT, cwd=ROOT)
    entry = dict(at=_now(), elapsed_s=round(time.time() - t, 1), rc=rc, log=_rel(log))
    problems = ['退出码 %d' % rc] if rc else []
    sp, jp = os.path.join(stage, 'state_%s.csv' % d), os.path.join(stage, 'summary_%s.json' % d)
    summary, sha = None, None
    if not problems:
        if not (os.path.exists(sp) and os.path.exists(jp)):
            problems.append('暂存目录里没有 %s 的 state / summary' % d)
        else:
            with open(sp, encoding='utf-8-sig', newline='') as f:
                rd = csv.reader(f)
                header = next(rd, [])
                rows = sum(1 for _ in rd)
            summary = _load_json(jp)
            problems += check_output(header, summary, d, rows)
            if not problems:
                sha = _sha256(sp)
    if problems:
        with PROG_LOCK:
            prog['failed'][d] = dict(entry, problems=problems)
            save_progress(prog)
        print('  ✗ %s：%s（%.0f 秒，日志 %s）' % (d, '；'.join(problems), entry['elapsed_s'], entry['log']), flush=True)
        return False
    replaced = backup_existing(d, prog)
    os.replace(sp, _state(d))
    os.replace(jp, _summary(d))
    with PROG_LOCK:
        prog['done'][d] = dict(entry, stocks=summary.get('stocks'), fresh=summary.get('fresh'),
                               errors=summary.get('error_n'), sha256=sha, replaced=replaced)
        prog['failed'].pop(d, None)
        save_progress(prog)
    print('  ✓ %s：%s 只，当日有效 %s，错误 %s，%.0f 秒%s' % (
        d, summary.get('stocks'), summary.get('fresh'), summary.get('error_n'), entry['elapsed_s'],
        '；替换了旧文件并备份' if replaced else ''), flush=True)
    return True


def finalize(prog):
    """全部日期完成后：按日期升序补 diff；last_diff.json 若指向更新的当日实跑日则还原。
    不出日报：按 T-115 的 Q-8 / Q-9 裁决，历史日报不重出（日报的「行业指数」一节也只有最新截面）。"""
    from daily_diff import write_diff
    days = [d for d in prog['plan']['days'] if d in prog['done']]      # 降序
    if not days:
        return
    ld = os.path.join(OUT, 'last_diff.json')
    before = _load_json(ld) if os.path.exists(ld) else None
    prev_done, t0 = [], time.time()
    for d in reversed(days):
        if d not in prog['finalized']:
            prev = prev_done[-1] if prev_done else None
            write_diff(_state(d), OUT, verbose=False)      # oldest 没有更早的一天，返回 None
            prog['finalized'][d] = dict(diff=prev)
            save_progress(prog)
        prev_done.append(d)
    newer = before.get('cur', '') if before and before.get('cur', '') > days[0] else None
    if newer:
        with open(ld, 'w', encoding='utf-8') as f:
            json.dump(before, f, ensure_ascii=False, indent=1)
    print('收尾：%d 天的 diff 已按日期升序补齐（%.0f 秒）；last_diff.json 指向 %s' % (
        len(prog['finalized']), time.time() - t0, newer or days[0]), flush=True)


class _Lock:
    def __enter__(self):
        os.makedirs(HIST, exist_ok=True)
        if os.path.exists(LOCK) and time.time() - os.path.getmtime(LOCK) > STALE_LOCK_S:
            os.remove(LOCK)
        try:
            fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            sys.exit('已有一个重建在跑（%s）。确认没有之后删掉这个文件再试' % LOCK)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return self

    def __exit__(self, *exc):
        try:
            os.remove(LOCK)
        except OSError:
            pass


def _settled(prog):
    return all(d in prog['done'] or d in prog['skipped'] for d in prog['plan']['days'])


def mark_settled(prog, d, st):
    """把一个不需要重建的日期记进账本。

    两个账本各记一天会让进度分子翻倍（2026-12-07 实测打出 82 / 60），且「待做」被少算，
    所以约定同一天只在一个账本里：
      done    —— 有当日产物且已是新格式（本驱动建成，或此前就存在）
      skipped —— 不需要重建的外部产物（当日实跑保留）
    """
    if st == 'done':
        prog['done'].setdefault(d, dict(at='（此前已完成）', elapsed_s=None))
        prog['skipped'].pop(d, None)          # 擦掉旧进度文件里同日两本账的那一份
    else:
        prog['skipped'][d] = st


def _summary_line(prog):
    days = prog['plan']['days']
    done = set(prog['done'])
    # 本驱动建成的才有耗时；at=「（此前已完成）」的是文件本来就在，算保留不算建成
    built = {d for d in done if (prog['done'][d] or {}).get('elapsed_s') is not None}
    kept = (done - built) | {d for d in prog['skipped'] if d not in done}
    return '进度 %d / %d（本驱动建成 %d，保留原产物 %d，失败 %d，待做 %d）' % (
        len(done | set(prog['skipped'])), len(days), len(built), len(kept),
        sum(1 for d in days if d in prog['failed']),
        sum(1 for d in days if d not in done and d not in prog['skipped']))


def run(a):
    prog = load_progress()
    if prog is None:
        prog = create_plan(a)
        save_progress(prog)
        print('新建计划：截至 %s 的最近 %d 个交易日，%s → %s；备份目录 %s' % (
            prog['plan']['end'], a.days, prog['plan']['days'][-1], prog['plan']['days'][0],
            prog['plan']['backup_dir']))
    elif a.days != prog['plan']['days_n'] or (a.end and a.end != prog['plan']['end']):
        print('计划已存在（截至 %s 的 %d 日），--days / --end 按既有计划执行' % (
            prog['plan']['end'], prog['plan']['days_n']))
    days = prog['plan']['days']
    avoid = parse_avoid(a.avoid)
    budget_s = a.budget_minutes * 60
    workers = max(1, getattr(a, 'workers', WORKERS_DEFAULT))
    failed_now = 0
    consec_fail = 0
    with _Lock():
        t0 = time.time()
        queue = list(days)
        in_flight = {}
        stop_reason = None
        from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

        def try_dispatch():
            """把待做日期发进线程池，直到并行占满或撞上刹车。"""
            nonlocal stop_reason
            while queue and len(in_flight) < workers and stop_reason is None:
                d = queue[0]
                st, _ = day_status(d)
                if st in ('done', 'as_run_current'):
                    mark_settled(prog, d, st)
                    queue.pop(0)
                    continue
                built = [v.get('elapsed_s') for v in prog['done'].values() if v.get('elapsed_s')]
                est = estimate(built)
                if not fits_parallel(time.time() - t0, est, len(in_flight), budget_s):
                    print('预算用完，停在这里；下次接着从 %s 做' % d)
                    stop_reason = 'budget'
                    return
                if hits_avoid(dt.datetime.now().time(), est, avoid):
                    print('再做一天会撞上避开时段 %s，停在这里；下次接着从 %s 做' % (a.avoid, d))
                    stop_reason = 'avoid'
                    return
                if os.path.exists(BARS) and not base_quiet(os.path.getmtime(BARS), time.time()):
                    print('底座 %s 最近 %d 分钟内被改过，可能正在被重写；停在这里，下次接着从 %s 做'
                          % (_rel(BARS), QUIESCENT_S // 60, d))
                    stop_reason = 'bars'
                    return
                queue.pop(0)
                fut = pool.submit(build_one, prog, d)
                in_flight[fut] = d
                print('  → 开工 %s（在跑 %d 天）' % (d, len(in_flight)), flush=True)

        if workers > 1:
            print('并行 %d 天' % workers, flush=True)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            try_dispatch()
            while in_flight:
                done_set, _ = wait(set(in_flight), return_when=FIRST_COMPLETED)
                for fut in done_set:
                    d = in_flight.pop(fut)
                    ok = fut.result()
                    if ok:
                        consec_fail = 0
                    else:
                        failed_now += 1
                        consec_fail += 1
                        if stop_after_failures(consec_fail):
                            print('连续 %d 天失败，不再往下空转；先看 %s 里的日志，排除原因后再续跑'
                                  % (consec_fail, _rel(LOGS)))
                            stop_reason = 'consec_fail'
                try_dispatch()
        save_progress(prog)
        if _settled(prog) and not all(d in prog['finalized'] for d in prog['done']):
            finalize(prog)
            save_progress(prog)
        print(_summary_line(prog))
        if prog['failed']:
            print('失败日期：' + '，'.join('%s（%s）' % (d, '；'.join(v['problems'])) for d, v in prog['failed'].items()))
    return 3 if failed_now else 0


def plan_only(a):
    prog = load_progress() or create_plan(a)
    p = prog['plan']
    print('计划%s：截至 %s 的最近 %d 个交易日，%s → %s（从近到远）；备份目录 %s' % (
        '' if os.path.exists(PROGRESS) else '（尚未保存）', p['end'], len(p['days']), p['days'][0], p['days'][-1],
        p['backup_dir']))
    cnt = {}
    for d in p['days']:
        st, note = day_status(d)
        cnt[st] = cnt.get(st, 0) + 1
        if a.verbose or st in ('replace', 'done'):
            print('  %s  %-14s %s' % (d, st, note))
    print('合计：' + '，'.join('%s %d' % kv for kv in cnt.items()))
    if os.path.exists(PROGRESS):
        print(_summary_line(prog))
    return 0


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(description='左眼每日产物历史重建的排队驱动（可续跑）')
    ap.add_argument('--days', type=int, default=60, help='窗口长度（交易日，默认 60；只在新建计划时生效）')
    ap.add_argument('--end', default=None, help='窗口截止日 YYYY-MM-DD（缺省：产线最新的当日实跑日；只在新建计划时生效）')
    ap.add_argument('--budget-minutes', type=float, default=0, help='本次最多跑多久（0 = 不限）')
    ap.add_argument('--avoid', default=None, help='避开时段 HH:MM-HH:MM：快撞上就停（给每晚定时任务让路）')
    ap.add_argument('--workers', type=int, default=WORKERS_DEFAULT,
                    help='并行天数（默认 %d；1 = 逐日串行）' % WORKERS_DEFAULT)
    ap.add_argument('--plan-only', action='store_true', help='只列计划，不跑、不写文件')
    ap.add_argument('--verbose', action='store_true', help='--plan-only 时逐日列出')
    ap.add_argument('--finalize', action='store_true', help='只补 diff（需要全部日期已完成）')
    a = ap.parse_args()
    if a.plan_only:
        return plan_only(a)
    if a.finalize:
        prog = load_progress() or sys.exit('没有计划文件 %s' % _rel(PROGRESS))
        with _Lock():
            if not _settled(prog):
                return sys.exit('还有日期没完成，先跑完再收尾：%s' % _summary_line(prog))
            finalize(prog)
            save_progress(prog)
            print(_summary_line(prog))
        return 0
    return run(a)


if __name__ == '__main__':
    sys.exit(main())
