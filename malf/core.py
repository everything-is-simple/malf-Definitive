# -*- coding: utf-8 -*-
"""Core 引擎：单根标的的事件流。规则 = 已签裁决（见包 docstring）。

事件（与 lab/p20_real_c.py 同结构，便于核对）：
  born  新波段出生：i, dir, guard(=盘整低点/高点=HL(1)/LH(1)), zone, level(门禁价),
        voids(作废次数), trans(过渡bar数), same(同向重生), below_prev(同向且没过前顶)
  new   推进一只：i, dir, n
  guard 守护点上移：i, dir, g(新守护点), at(被确认的HL那根)
  dead  死亡：i, dir, n(冻结读数), guard
snaps：逐 bar 快照 dict(dir, n, no_new_span, wave_age, hl_count, phase)；无活波段或死亡那根为 None。
每根顺序（O2）：记新值 -> 确认 k=2 分形并上移守护点 -> 判击穿。
两层关系（P30，2026-11-27 裁决乙）：layer_relation() 把同一根上的两张快照对上，只描述位置，不打分。
"""

PHASE_ADV, PHASE_RAISED, PHASE_WAIT = 'advance', 'raised', 'wait'


def phase(span, last_hl, last_new):
    """同层三态（P30）：advance = 本根刷新极值；raised = 停顿中，且最近确认的 HL / LH 那根
    （分形所在那根，不是确认那根；2026-11-28 勘误写明）在最近一次新高之后；
    wait = 停顿中，没有。只是位置描述，不是信号（全市场实测是二阶信息，见定稿 4.6.8）。"""
    if span == 0:
        return PHASE_ADV
    return PHASE_RAISED if last_hl > last_new else PHASE_WAIT


def layer_relation(s, b):
    """同一根上两张快照的关系（P30，裁决乙）。s、b 是小、大波段的快照（没有波段时为 None）。
    rel：same 两层同向活着；counter 小波段与大波段反向（大波段里的回调小波段）；
         small_gap 小波段刚死、大波段还在；none 两层都没有；
         small_only 小波段活着、大波段没有——结构上不出现（全市场 0 根），留着作自检。
    small_below_big_high：只在 same 时有值。True = 这条小波段出生以来，大波段一次都没刷新过自己的极值，
         即小波段的新高没过大波段的前高（反弹不过前高）；False = 已经超过。
         推导：大波段上一次刷新在第 (i - b.no_new_span) 根，小波段出生在第 (i - s.wave_age) 根。"""
    if b is None:
        return dict(rel='none' if s is None else 'small_only', small_below_big_high=None)
    if s is None:
        return dict(rel='small_gap', small_below_big_high=None)
    if s['dir'] != b['dir']:
        return dict(rel='counter', small_below_big_high=None)
    return dict(rel='same', small_below_big_high=b['no_new_span'] > s['wave_age'])


def _px(x):
    """P2/P25 价格比较域（price_compare_policy = hfq_x100_halfup_v1）：
    后复权价 × 100，四舍五入（half-up，非银行家舍入）取整。
    用 str(x) 中转，避免二进制浮点把恰好的 .5 落成 .4999…。"""
    from decimal import Decimal, ROUND_HALF_UP
    return int((Decimal(str(x)) * 100).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def _small_run(bars, park_min=1, frac_k=2, collect_trace=False,
               start=0, init=None, return_state=False, prices=None):
    """Run the signed small-wave rules, optionally retaining Service trace data.

    E-1 续算（2026-12-05）：判定逻辑零改动，只把逐根循环的起点与折叠态参数化。
    - bars 始终是**完整**序列（历史回看走原路径）；H/L 也从完整序列构建。
    - start > 0 时必须给 init（同 `return_state` 导出的 small 折叠态），循环从 start 起。
    - 返回的 snaps/trace 与全量路径同长，start 之前的位置为 None。
    - return_state 时追加导出终态（可 JSON 化，供 malf/snapshot.py 使用）。
    """
    if start > 0 and init is None:
        raise ValueError("start > 0 requires init")
    n = len(bars)
    if prices is None:
        H = [_px(b[2]) for b in bars]
        L = [_px(b[3]) for b in bars]
    else:
        H, L = prices
    ev = []
    snaps = [None] * n
    state = None                    # dir, n, guard, ext, birth, last_frac, hl
    d = 0                           # 上次死亡那根（过渡起点）
    up = {'low': 0, 'consol': None, 'voids': 0, 'zone': None}
    dn = {'high': 0, 'consol': None, 'voids': 0, 'zone': None}
    last_dir = last_ext = None
    last_dead = None
    prev_no_new_span = None
    if init is not None:
        state = dict(init['state']) if init['state'] is not None else None
        d = init['d']
        up = dict(init['up'])
        dn = dict(init['dn'])
        last_dir = init['last_dir']
        last_ext = init['last_ext']
        last_dead = dict(init['last_dead']) if init['last_dead'] is not None else None
        prev_no_new_span = init['prev_no_new_span']
    trace = [None] * n if collect_trace else None

    def reset(i):
        up.update(low=i, consol=None, voids=0, zone=None)
        dn.update(high=i, consol=None, voids=0, zone=None)

    for i in range(start, n):
        if state is None:
            if L[i] < L[up['low']]:
                up['low'] = i
                if up['consol'] is not None:
                    up['consol'] = None
                    up['voids'] += 1
            elif up['consol'] is None and i >= park_min and \
                    all(H[t] <= H[t - 1] for t in range(i - park_min + 1, i + 1)):
                up['consol'] = max(H[up['low']:i + 1])
                up['zone'] = (up['low'], i)
            if H[i] > H[dn['high']]:
                dn['high'] = i
                if dn['consol'] is not None:
                    dn['consol'] = None
                    dn['voids'] += 1
            elif dn['consol'] is None and i >= park_min and \
                    all(L[t] >= L[t - 1] for t in range(i - park_min + 1, i + 1)):
                dn['consol'] = min(L[dn['high']:i + 1])
                dn['zone'] = (dn['high'], i)
            up_break = up['consol'] is not None and H[i] > up['consol']
            dn_break = dn['consol'] is not None and L[i] < dn['consol']
            if up_break:            # 同一根两边都破：上破优先（实跑 0 次）
                state = dict(dir='UP', n=1, guard=L[up['low']], guard_i=up['low'],
                             ext=H[i], ext_i=i, birth=i, last_frac=i, last_new=i, hl=1)
                ev.append(dict(kind='born', i=i, dir='UP', guard=state['guard'], zone=list(up['zone']),
                               level=up['consol'], voids=up['voids'], trans=i - d,
                               below_prev=(last_dir == 'UP' and H[i] <= last_ext),
                               same=(last_dir == 'UP')))
            elif dn_break:
                state = dict(dir='DN', n=1, guard=H[dn['high']], guard_i=dn['high'],
                             ext=L[i], ext_i=i, birth=i, last_frac=i, last_new=i, hl=1)
                ev.append(dict(kind='born', i=i, dir='DN', guard=state['guard'], zone=list(dn['zone']),
                               level=dn['consol'], voids=dn['voids'], trans=i - d,
                               below_prev=(last_dir == 'DN' and L[i] >= last_ext),
                               same=(last_dir == 'DN')))
            if state is not None:
                snaps[i] = dict(dir=state['dir'], n=1, no_new_span=0, wave_age=0,
                                hl_count=1, phase=PHASE_ADV)
        else:
            u = state['dir'] == 'UP'
            previous_span = (snaps[i - 1]['no_new_span'] if i > start
                             else prev_no_new_span)
            advanced = (H[i] > state['ext']) if u else (L[i] < state['ext'])
            if advanced:
                state['n'] += 1
                state['ext'] = H[i] if u else L[i]
                state['ext_i'] = i
                state['last_new'] = i
                ev.append(dict(kind='new', i=i, dir=state['dir'], n=state['n']))
            if i - frac_k >= frac_k and i - frac_k > state['last_frac'] and \
                    (all(L[i - frac_k] < L[t] for t in range(i - 2 * frac_k, i + 1) if t != i - frac_k) if u else
                     all(H[i - frac_k] > H[t] for t in range(i - 2 * frac_k, i + 1) if t != i - frac_k)):
                cand = L[i - frac_k] if u else H[i - frac_k]
                state['last_frac'] = i - frac_k
                if (cand > state['guard']) if u else (cand < state['guard']):
                    state['guard'] = cand
                    state['guard_i'] = i - frac_k
                    state['hl'] += 1
                    ev.append(dict(kind='guard', i=i, dir=state['dir'], g=state['guard'], at=i - frac_k))
            dead = (L[i] < state['guard']) if u else (H[i] > state['guard'])
            span = 0 if advanced else previous_span if dead else previous_span + 1
            snaps[i] = dict(dir=state['dir'], n=state['n'], no_new_span=span,
                            wave_age=i - state['birth'] - int(dead), hl_count=state['hl'],
                            phase=phase(span, state['last_frac'], state['last_new']))
            if dead:
                dead_event = dict(kind='dead', i=i, dir=state['dir'], n=state['n'], guard=state['guard'],
                                  final_span=span, wave_age=snaps[i]['wave_age'], ambig=bool(advanced))
                ev.append(dead_event)
                snaps[i] = None
                last_dir, last_ext = state['dir'], state['ext']
                if collect_trace:
                    last_dead = dict(dead_event, guard_i=state['guard_i'],
                                     progress_extreme_i=state['ext_i'],
                                     progress_extreme_price=state['ext'],
                                     transition_boundary_high=max(state['ext'], state['guard']),
                                     transition_boundary_low=min(state['ext'], state['guard']))
                state = None
                d = i
                reset(i)
        if collect_trace:
            candidates = []
            if state is None:
                if up['consol'] is not None:
                    candidates.append(dict(direction='UP', pivot_i=up['low'],
                                           pivot_price=L[up['low']], gate_price=up['consol'],
                                           void_count=up['voids']))
                if dn['consol'] is not None:
                    candidates.append(dict(direction='DN', pivot_i=dn['high'],
                                           pivot_price=H[dn['high']], gate_price=dn['consol'],
                                           void_count=dn['voids']))
            system_state = ('up_alive' if state['dir'] == 'UP' else 'down_alive') if state is not None \
                else ('transition' if last_dead is not None else 'uninitialized')
            trace[i] = dict(
                system_state=system_state,
                direction=state['dir'] if state is not None else (last_dead.get('dir') if last_dead else None),
                active=(None if state is None else dict(dir=state['dir'], birth=state['birth'],
                                                        guard_i=state['guard_i'], guard=state['guard'],
                                                        ext_i=state['ext_i'], ext=state['ext'])),
                transition=last_dead if state is None else None,
                candidates=candidates)
    if return_state:
        if state is not None:
            out_prev_span = (snaps[n - 1]['no_new_span'] if n > start
                             else prev_no_new_span)
        else:
            out_prev_span = None
        final = dict(
            state=dict(state) if state is not None else None,
            d=d,
            up=dict(up),
            dn=dict(dn),
            last_dir=last_dir,
            last_ext=last_ext,
            last_dead=dict(last_dead) if last_dead is not None else None,
            prev_no_new_span=out_prev_span,
        )
        if collect_trace:
            return ev, snaps, trace, final
        return ev, snaps, final
    if collect_trace:
        return ev, snaps, trace
    return ev, snaps


def small_run(bars, park_min=1, frac_k=2, start=0, init=None, return_state=False,
              prices=None):
    """现行兼容入口：只返回事件和旧版快照。prices=(H,L) 可复用调用方已算好的价格域。"""
    return _small_run(bars, park_min, frac_k, start=start, init=init,
                      return_state=return_state, prices=prices)


def small_run_trace(bars, park_min=1, frac_k=2, start=0, init=None, return_state=False,
                    prices=None):
    """返回事件、旧版快照和 O7 Service 所需的逐 bar Core trace。"""
    return _small_run(bars, park_min, frac_k, collect_trace=True,
                      start=start, init=init, return_state=return_state,
                      prices=prices)


def small_waves(ev, tail=None):
    """事件流 -> 小波段列表（b/d 为 bar 下标，d=None 表示数据结束时仍活着）。
    每条小波段带 hl = 它的 HL(m) / LH(m)（出生守护点记第 1 个，之后每确认一个新的加 1）。
    E-1 续算：tail 为边界上最后一条小波段（其出生早于续算起点），新事件继续作用在它上面。"""
    sw, cur = [], None
    if tail is not None:
        cur = dict(tail)
        sw.append(cur)
    for e in ev:
        if e['kind'] == 'born':
            cur = dict(dir=e['dir'], b=e['i'], d=None, guard=e['guard'], n=1,
                       zone=e['zone'], level=e['level'], same=e['same'], hl=1)
            sw.append(cur)
        elif e['kind'] == 'new' and cur is not None:
            cur['n'] = e['n']
        elif e['kind'] == 'guard' and cur is not None:
            cur['hl'] += 1
        elif e['kind'] == 'dead' and cur is not None:
            cur['d'] = e['i']
            cur['final_span'] = e['final_span']
            cur = None
    return sw


def _refresh_count(P, b, e, up):
    """P[b..e] 里刷新"到目前为止极值"的根数，出生那根记第 1 只（新值记录法）。up：上涨比最高价，下跌比最低价。"""
    ext = P[b]
    c = 1
    for t in range(b + 1, e + 1):
        if (P[t] > ext) if up else (P[t] < ext):
            ext = P[t]
            c += 1
    return c


def big_final_span(w, snaps):
    """大波段临终冻结的未推进时长（L6/L-T4 + 2026-11-28 裁决甲）：
    击穿那根同时刷新了大波段极值（同根推进+击穿，P26）→ 冻 0，与小波段同口径（先记后死，P15 d）；
    否则冻结值 = 击穿前一根收盘时的未推进时长（P24）。"""
    if w['d'] in w['newbars']:
        return 0
    prev = snaps[w['d'] - 1] if w['d'] - 1 >= w['since'] else None
    return prev['no_new_span'] if prev is not None else 0


def big_run(H, L, SW, start=0, init=None, return_state=False):
    """大波段从小波段推（八步 + 已签细则；前顶 = 上一条同向小波段）。

    返回 (bigs, alive)。每条 big：dir, b, since, d, guard, cnt, nsw, by_kill, ext,
    sw(小波段下标), moves(换位记录), newbars, tops, cnt0。
    b = 出生那根（倒算继承时早于 since，只作追溯起点）；since = 可知日（P28）：
      非倒算的波段 since = b；倒算继承的波段 since = 旧大波段死的那根，这天之前它不存在。

    E-1 续算（2026-12-05）：SW 可传截断列表（下标 0 = 边界上最后一条小波段，其后为新根
    生成的波段）；init 提供 k / big / tops / pend_top_idx / pend_guard / maxtop_idx。
    此时 bigs 只含本次新增死亡的波段；return_state 追加导出终态。
    """
    if start > 0 and init is None:
        raise ValueError("start > 0 requires init")
    n = len(H)
    bigs, big, tops, pend, maxtop, k = [], None, [], None, None, -1
    if init is not None:
        k = init['k']
        big = dict(init['big']) if init['big'] is not None else None
        tops = [tuple(t) for t in init['tops']]
        pend_idx = init['pend_top_idx']
        pend = ((tops[pend_idx], init['pend_guard'])
                if pend_idx is not None else None)
        maxtop_idx = init['maxtop_idx']
        maxtop = tops[maxtop_idx] if maxtop_idx is not None else None
    for i in range(start, n):
        if k + 1 < len(SW) and SW[k + 1]['b'] == i:
            k += 1
            w = SW[k]
            if big is None:
                big = dict(dir=w['dir'], b=i, since=i, guard=w['guard'], cnt=1, nsw=1, by_kill=False,
                           ext=H[i] if w['dir'] == 'UP' else L[i], sw=[k], moves=[], newbars=[], tops=[], cnt0=1)
                tops, pend, maxtop = [], None, None
            elif w['dir'] == big['dir']:
                big['nsw'] += 1
                big['sw'].append(k)
                pend = (tops[-1], w['guard']) if tops else None
        if big is None:
            continue
        u = big['dir'] == 'UP'
        if i > big['since'] and (H[i] > big['ext'] if u else L[i] < big['ext']):
            big['cnt'] += 1
            big['ext'] = H[i] if u else L[i]
            big['newbars'].append(i)
        if pend is not None and (H[i] > pend[0][1] if u else L[i] < pend[0][1]):
            g = min(L[pend[0][0]:i + 1]) if u else max(H[pend[0][0]:i + 1])
            big['moves'].append(dict(i=i, g=g, top=list(pend[0]), cnt=big['cnt'],
                                     is_max=pend[0] is maxtop, same_low=(g == pend[1])))
            big['guard'] = g
            pend = None
        dead = L[i] < big['guard'] if u else H[i] > big['guard']
        if dead:
            big['d'] = i
            bigs.append(big)
            cur = SW[k] if k >= 0 and SW[k]['b'] <= i and (SW[k]['d'] is None or SW[k]['d'] >= i) else None
            if cur is not None and cur['dir'] != big['dir']:
                cu = cur['dir'] == 'UP'
                # P28：继承的读数 = 旧大波段死这一根，小波段已经记到第几只。
                # 从它的出生那根数到这一根，不取它的最终只数（最终只数含这一根之后的新值）。
                cnt0 = _refresh_count(H if cu else L, cur['b'], i, cu)
                big = dict(dir=cur['dir'], b=cur['b'], since=i, guard=cur['guard'], cnt=cnt0, nsw=1, by_kill=True,
                           ext=max(H[cur['b']:i + 1]) if cu else min(L[cur['b']:i + 1]),
                           sw=[k], moves=[], newbars=[], tops=[], cnt0=cnt0)
                tops, pend, maxtop = [], None, None
            else:
                big = None
        if big is not None and k >= 0 and SW[k]['d'] == i and SW[k]['dir'] == big['dir']:
            bu = big['dir'] == 'UP'
            j = (max if bu else min)(range(SW[k]['b'], i + 1), key=lambda t: H[t] if bu else L[t])
            top = (j, H[j] if bu else L[j], SW[k]['n'])
            is_max = (H[j] >= big['ext'] if bu else L[j] <= big['ext'])
            tops.append(top)
            big['tops'].append(dict(j=j, price=top[1], n=top[2], is_max=is_max))
            if is_max:
                maxtop = top
    if return_state:
        pend_idx = None
        if pend is not None:
            pend_idx = next((j for j, t in enumerate(tops) if t is pend[0]), None)
            if pend_idx is None:
                raise ValueError("pend top is not in tops")
        max_idx = None
        if maxtop is not None:
            max_idx = next((j for j, t in enumerate(tops) if t is maxtop), None)
            if max_idx is None:
                raise ValueError("maxtop is not in tops")
        return bigs, big, dict(k=k, big=big, tops=[list(t) for t in tops],
                               pend_top_idx=pend_idx,
                               pend_guard=(pend[1] if pend is not None else None),
                               maxtop_idx=max_idx)
    return bigs, big


def big_snaps(H, L, bigs, alive=None, start=0, init=None, return_fold=False):
    """大波段逐 bar 快照，按时点（P28）。每根 dict(dir, n, no_new_span, wave_age, hl_count, phase)；
    没有大波段状态的 bar 为 None。

    读数：从出生那根起，每根刷新大波段极值的日线记一只，出生那根记第 1 只（与 big_run 的 cnt 同口径）。
    时点：倒算继承的波段（by_kill）在旧大波段死之前不可知，从可知日 since 起才写；
    [b, since) 那几根仍是旧大波段的快照。出生那根未推进时长为 0，与小波段一致。
    死亡那根不写快照（与小波段一致，用户 2026-11-27 裁决）：旧大波段死、没有反向小波段当场
    接管时，这根为空；有倒算继承的新波段时，这根是新波段从 since 起的第一根。
    活到数据末的波段（alive）写到最后一根。
    hl_count = 大波段的 HL(m) / LH(m)：1 + 到这根为止已确认的换位次数（P30 补齐输出）；
    phase = 同层三态（见 phase()）。

    E-1 续算：waves[0]（边界活波段，b < start）可用 init=(ext,cnt,span,last_new,last_hl,mi)
    从 start 续折；start 之前的快照保持 None。return_fold 时导出末态折叠（alive 为 None 则 None）。
    """
    if start > 0 and init is not None and not bigs and alive is None:
        raise ValueError("start > 0 with init requires a wave")
    n = len(H)
    snaps = [None] * n
    waves = bigs + ([alive] if alive is not None else [])
    for wi, w in enumerate(waves):
        P = H if w['dir'] == 'UP' else L
        Q = L if w['dir'] == 'UP' else H
        up = w['dir'] == 'UP'
        d = w.get('d')
        end = d if d is not None else n - 1
        ext = P[w['b']]
        cnt = span = 0
        mv, mi, last_new, last_hl = w['moves'], 0, w['b'], w['b']
        begin = w['b']
        if wi == 0 and init is not None and w['b'] < start:
            ext, cnt, span = init["ext"], init["cnt"], init["span"]
            last_new, last_hl, mi = init["last_new"], init["last_hl"], init["mi"]
            begin = start
        for i in range(begin, end + 1):
            refresh = i == w['b'] or (P[i] > ext if up else P[i] < ext)
            if refresh:
                ext = P[i]
                cnt += 1
                span = 0
                last_new = i
            else:
                span += 1
            while mi < len(mv) and mv[mi]['i'] <= i:
                t = mv[mi]['top'][0]
                last_hl = (min if up else max)(range(t, mv[mi]['i'] + 1), key=lambda x: Q[x])
                mi += 1
            if i >= w['since'] and i != d and i >= start:
                snaps[i] = dict(dir=w['dir'], n=cnt, no_new_span=span, wave_age=i - w['b'], hl_count=1 + mi,
                                phase=phase(span, last_hl, last_new))
    if return_fold:
        fold = None
        if alive is not None:
            fold = dict(ext=ext, cnt=cnt, span=span, last_new=last_new,
                        last_hl=last_hl, mi=mi)
        return snaps, fold
    return snaps


# ---------- AQ-11 v1 审计字段（只标注，不参与任何判定） ----------

def cum_gap(dates, calendar, strict=False):
    """逐根累计停牌交易日数（gap_bars 的输入）。

    dates: 该标的逐根日期（'YYYY-MM-DD' 或 int YYYYMMDD），严格递增；
    calendar: 交易日历（int YYYYMMDD，严格递增，AQ-11 C1 唯一来源）。
    返回 list[int] 长度同 dates：cum_gap[i] = 首根到第 i 根之间累计缺失的日历交易日数。
    日期不在日历内：覆盖外（早于首日/晚于末日）与本日历有洞（早期交易日不全）都
    **断开连续段、按 0 计**，不静默猜测；strict=True 时改为抛 ValueError（数据校验用）。
    calendar 也接受 {YYYYMMDD: pos} 映射（批量调用时预建，避免每只重建）。
    """
    idx = calendar if isinstance(calendar, dict) else {d: k for k, d in enumerate(calendar)}
    cal_first = min(idx) if idx else 0
    cal_last = max(idx) if idx else 0

    def _i(x):
        return int(str(x).replace('-', ''))

    out = [0] * len(dates)
    acc = 0
    prev = None
    for i, s in enumerate(dates):
        d = _i(s)
        k = idx.get(d)
        if k is None:
            if strict:
                raise ValueError('date %s 不在交易日历内' % d)
            out[i] = acc
            prev = None
            continue
        if prev is not None and k - prev - 1 > 0:
            acc += k - prev - 1
        out[i] = acc
        prev = k
    return out


def attach_gap_bars(snaps, cg):
    """给逐 bar 快照补 `gap_bars`（AQ-11 v1 审计字段）：只增字段，不改判定字段。

    gap_bars = cg[i] - cg[i - wave_age]；snaps[i] 为 None 时跳过。
    原地修改并返回同一 list；未提供日历时调用方不应调用本函数，读数为 0 语义。
    """
    for i, s in enumerate(snaps):
        if s is None:
            continue
        s['gap_bars'] = cg[i] - cg[i - s['wave_age']]
    return snaps
