# -*- coding: utf-8 -*-
"""MALF O7 read-only WavePosition Service.

The assembler publishes Core/Lifespan facts only.  It does not produce
signals, orders, weights, positions, or historical percentile ranks for a
single-symbol input.
"""

from collections.abc import Mapping
from json import dump
from types import MappingProxyType
import re

from malf.core import (
    _px,
    attach_gap_bars,
    big_final_span,
    big_run,
    big_snaps,
    cum_gap,
    layer_relation,
    small_run,
    small_run_trace,
    small_waves,
)
from malf import snapshot as snapshot_mod
from malf.percentile import pct

CORE_RULE_VERSION = "malf-core-v3.1"
LIFESPAN_RULE_VERSION = "malf-lifespan-v3.1"
PIVOT_DETECTION_RULE_VERSION = "fractal_k2_v1.0"
CORE_EVENT_ORDERING_VERSION = "core-event-order-v1"
PRICE_COMPARE_POLICY = "hfq_x100_halfup_v1"
DEFAULT_SAMPLE_VERSION = "input-defined-v1"
SERVICE_VERSION = "malf-service-v1.3"  # Phase 1: E-2 only (59 keys)
SCHEMA_VERSION = "wave-position-v1.3"  # Phase 1: +consolidation_birth_bar, box_type乙口径

# bar_dt 合法格式：真实数据为 ISO 日期；合成测试夹具另用两种确定性标签
#（YYYY-NNN 随机游走、golden fixture 的 dNN）。显式枚举，垃圾字符串一律拒。
_BAR_DT_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}|\d{4}-\d{3}|d\d+)$")

VERSION_METADATA = MappingProxyType({
    "core_rule_version": CORE_RULE_VERSION,
    "lifespan_rule_version": LIFESPAN_RULE_VERSION,
    "pivot_detection_rule_version": PIVOT_DETECTION_RULE_VERSION,
    "core_event_ordering_version": CORE_EVENT_ORDERING_VERSION,
    "price_compare_policy": PRICE_COMPARE_POLICY,
    "sample_version": DEFAULT_SAMPLE_VERSION,
    "service_version": SERVICE_VERSION,
    "schema_version": SCHEMA_VERSION,
})

WAVE_POSITION_KEYS = (
    "symbol", "timeframe", "bar_dt", "layer", "wave_id",
    "system_state", "wave_core_state", "direction", "old_wave_id",
    "old_direction", "break_dt",
    "broken_guard_pivot_id", "broken_guard_price",
    "old_final_progress_extreme_pivot_id", "old_final_progress_extreme_price",
    "transition_boundary_high", "transition_boundary_low",
    "active_guard_pivot_id", "active_guard_price",
    "progress_extreme_pivot_id", "progress_extreme_price",
    "candidate_count",
    "up_candidate_guard_pivot_id", "up_candidate_pivot_price",
    "up_candidate_gate_price", "up_candidate_void_count",
    "down_candidate_guard_pivot_id", "down_candidate_pivot_price",
    "down_candidate_gate_price", "down_candidate_void_count",
    "birth_bar_id", "confirmed_wave_id",
    "new_count", "no_new_span", "wave_age", "transition_span",
    "update_rank", "stagnation_rank",
    "birth_type", "consolidation_span", "consolidation_birth_bar", "void_count",
    "hl_count", "phase", "layer_relation", "small_below_big_high",
    "gap_bars", "ambiguous_intraday_event",
    # P32（v1.2）：过渡来向（派生自 old_direction）
    "prior_dir",
    # P33（v1.2）：小波段是否突破大波段前高（派生自 small_below_big_high，layer_relation == "same" 时有效）
    "beyond_frame",
    # P34（v1.3 乙口径）：盘整类型（闪破 = 成立根紧邻出生根，盘整 = 间隔 ≥2 根，无则 null）
    "box_type",
    "core_rule_version", "lifespan_rule_version",
    "pivot_detection_rule_version", "core_event_ordering_version",
    "price_compare_policy", "sample_version", "service_version",
    "schema_version", "source_run_id", "run_id",
)

BOX_TYPES = frozenset({"闪破", "盘整"})

FORBIDDEN_FIELDS = frozenset({
    "buy", "sell", "weight", "order", "position", "position_size",
    "portfolio_allocation", "target_exposure",
})
SYSTEM_STATES = frozenset({"uninitialized", "up_alive", "down_alive", "transition"})
DIRECTIONS = frozenset({"UP", "DN"})
PHASES = frozenset({"advance", "raised", "wait"})
RELATIONS = frozenset({"same", "counter", "small_gap", "none", "small_only"})
BIRTH_TYPES = frozenset({
    "initial", "same_direction_after_break", "opposite_direction_after_break",
})
# v1.1：候选平铺字段（方向由前缀表达；大层候选 = 小层候选原样，pivot_id 用 small 层标识）
CANDIDATE_PREFIXES = ("up", "down")
CANDIDATE_FIELDS = ("guard_pivot_id", "pivot_price", "gate_price", "void_count")
PRICE_FIELDS = ("active_guard_price", "progress_extreme_price",
                "up_candidate_pivot_price", "up_candidate_gate_price",
                "down_candidate_pivot_price", "down_candidate_gate_price",
                # Step 14 R1（2026-12-02）：过渡追溯四个价格此前不在校验范围
                "broken_guard_price", "old_final_progress_extreme_price",
                "transition_boundary_high", "transition_boundary_low")
RANK_FIELDS = ("update_rank", "stagnation_rank")
# Step 14 R1（2026-12-02）：确定性标识字段，str 或 null
ID_FIELDS = ("wave_id", "old_wave_id", "broken_guard_pivot_id",
             "old_final_progress_extreme_pivot_id",
             "active_guard_pivot_id", "progress_extreme_pivot_id",
             "birth_bar_id", "confirmed_wave_id")


def _require_run_id(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("%s is required" % name)
    return value


def _pivot_id(symbol, timeframe, layer, index):
    return "%s:%s:%s:pivot:%d" % (symbol, timeframe, layer, index)


def _wave_id(symbol, timeframe, layer, birth_index):
    return "%s:%s:%s:%d" % (symbol, timeframe, layer, birth_index)


def _bar_values(bar, expected_symbol):
    if isinstance(bar, Mapping):
        date = bar.get("bar_dt", bar.get("date"))
        symbol = bar.get("symbol")
        try:
            high = bar["high"]
            low = bar["low"]
            open_price = bar["open"]
            close = bar["close"]
        except KeyError as exc:
            raise ValueError("bar is missing %s" % exc.args[0]) from exc
        if symbol is not None and symbol != expected_symbol:
            raise ValueError("bar symbols are inconsistent")
        if date is None:
            raise ValueError("bar date is required")
        return str(date), open_price, high, low, close
    if not isinstance(bar, (tuple, list)) or len(bar) != 5:
        raise ValueError("each bar must contain date, open, high, low, close")
    return str(bar[0]), bar[1], bar[2], bar[3], bar[4]


def _normalize_bars(symbol, bars, timeframe):
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("symbol is required")
    if timeframe != "D1":
        raise ValueError("timeframe must be D1")
    out = []
    previous = None
    for bar in bars:
        date, open_price, high, low, close = _bar_values(bar, symbol)
        if previous is not None and date <= previous:
            raise ValueError("bar dates must be strictly increasing")
        previous = date
        out.append((date, open_price, high, low, close))
    return out


def _empty_record(symbol, timeframe, layer, date, source_run_id, run_id, sample_version):
    record = {key: None for key in WAVE_POSITION_KEYS}
    record["layer"] = layer
    record.update(
        symbol=symbol,
        timeframe=timeframe,
        bar_dt=date,
        system_state="uninitialized",
        direction=None,
        layer_relation=None,
        small_below_big_high=None,
        gap_bars=None,
        update_rank=None,
        stagnation_rank=None,
        candidate_count=0,
        sample_version=sample_version,
        source_run_id=source_run_id,
        run_id=run_id,
        **{key: VERSION_METADATA[key] for key in (
            "core_rule_version", "lifespan_rule_version",
            "pivot_detection_rule_version", "core_event_ordering_version",
            "price_compare_policy", "service_version", "schema_version",
        )},
    )
    return record


def _apply_common(record, relation, gap_bars):
    record["layer_relation"] = relation["rel"]
    record["small_below_big_high"] = relation["small_below_big_high"]
    record["gap_bars"] = gap_bars

def _apply_derived(record):
    """P32/P33/P34/P34-乙（v1.3）：派生字段，所有记录均需调用，调用须在 _apply_common 之后。"""
    # P32 prior_dir：过渡区记录报旧波段方向，其他态为 null
    if record["system_state"] == "transition":
        record["prior_dir"] = record["old_direction"]
    # else: stays None (set by _empty_record)

    # P33 beyond_frame：仅小层、layer_relation=="same"、wave_core_state=="alive" 时有意义
    if (record["layer"] == "small"
            and record["layer_relation"] == "same"
            and record["wave_core_state"] == "alive"):
        below = record["small_below_big_high"]
        record["beyond_frame"] = (not below) if below is not None else None
    # else: stays None

    # P34 乙口径（v1.3）：consolidation_birth_bar（成立根 bar 计数，0 起 index）
    # 仅出生记录非空（从 zone[1] 派生），非出生记录为 null
    # consolidation_birth_bar 须在 _small_record / _big_record 出生分支里设置，这里不动它

    # P34 乙口径（v1.3）：box_type 判定（闪破 vs 盘整）
    # 判定依赖 consolidation_birth_bar + 出生根 bar 计数（即当前 i）
    # 由 _small_record / _big_record 在出生分支调用 _derive_box_type 完成
    # 此函数不再处理 box_type（已下放到记录生成处）


def _derive_box_type(birth_bar, consolidation_birth_bar):
    """P34 乙口径：闪破判定（成立根紧邻出生根 → 闪破，否则 → 盘整）。
    
    Args:
        birth_bar: 出生根 bar 计数（0 起 index，即当前 i）
        consolidation_birth_bar: 盘整成立根 bar 计数（0 起 index，来自 zone[1]）
    
    Returns:
        "闪破" | "盘整" （非出生记录在外层返回 None）
    """
    if consolidation_birth_bar is None:
        return None  # 非出生记录
    if birth_bar == consolidation_birth_bar + 1:
        return "闪破"
    else:
        return "盘整"

def _small_wave_context(events, symbol, timeframe, init=None):
    """出生/死亡事件 -> (births, deaths) 查表；E-1 续算时 init 供入边界前的上下文
    （previous_death / current_birth 来自快照）。"""
    births = {}
    deaths = {}
    previous_death = None
    current_birth = None
    if init is not None:
        previous_death = init.get("previous_death")
        current_birth = init.get("current_birth")
    for event in events:
        if event["kind"] == "born":
            births[event["i"]] = (event, previous_death)
            current_birth = event["i"]
        elif event["kind"] == "dead" and current_birth is not None:
            wave_id = _wave_id(symbol, timeframe, "small", current_birth)
            deaths[event["i"]] = (event, wave_id)
            previous_death = (event, wave_id)
            current_birth = None
    return births, deaths


def _apply_candidates(record, candidates, symbol, timeframe):
    """v1.1（B3 裁决 B）：过渡区双候选各发各的，不再选一个。候选只在 Core 无活波段时存在；
    未初始化阶段若已有盘整候选，同样发布。"""
    record["candidate_count"] = len(candidates)
    for candidate in candidates:
        prefix = "up" if candidate["direction"] == "UP" else "down"
        record[prefix + "_candidate_guard_pivot_id"] = _pivot_id(
            symbol, timeframe, "small", candidate["pivot_i"])
        record[prefix + "_candidate_pivot_price"] = candidate["pivot_price"]
        record[prefix + "_candidate_gate_price"] = candidate["gate_price"]
        record[prefix + "_candidate_void_count"] = candidate["void_count"]


def _small_record(base, trace, snap, births, deaths, i, dates, symbol, timeframe,
                  relation, gap_bars):
    record = dict(base)
    record["system_state"] = trace["system_state"]
    record["direction"] = trace["direction"]
    record["wave_core_state"] = "alive" if snap is not None else None
    active = trace["active"]
    birth_info = births.get(i)

    if snap is not None and active is not None:
        birth_index = active["birth"]
        record["wave_id"] = _wave_id(symbol, timeframe, "small", birth_index)
        record["new_count"] = snap["n"]
        record["no_new_span"] = snap["no_new_span"]
        record["wave_age"] = snap["wave_age"]
        record["hl_count"] = snap["hl_count"]
        record["phase"] = snap["phase"]
        # v1.1（B1 正名）：活波段的守护点 / 进度极值用自己的字段，不再寄存在"候选"字段里
        record["active_guard_pivot_id"] = _pivot_id(
            symbol, timeframe, "small", active["guard_i"])
        record["active_guard_price"] = active["guard"]
        record["progress_extreme_pivot_id"] = _pivot_id(
            symbol, timeframe, "small", active["ext_i"])
        record["progress_extreme_price"] = active["ext"]
        record["broken_guard_pivot_id"] = None
        record["broken_guard_price"] = None
        record["old_final_progress_extreme_pivot_id"] = None
        record["old_final_progress_extreme_price"] = None
        record["transition_boundary_high"] = None
        record["transition_boundary_low"] = None
        if birth_info is not None:
            event, prior = birth_info
            record["birth_type"] = (
                "initial" if prior is None else
                "same_direction_after_break" if event["same"] else
                "opposite_direction_after_break"
            )
            record["consolidation_span"] = event["zone"][1] - event["zone"][0] + 1
            record["consolidation_birth_bar"] = event["zone"][1]  # v1.3：成立根 bar 计数（0 起 index）
            record["void_count"] = event["voids"]
            record["transition_span"] = event["trans"]
            record["birth_bar_id"] = _pivot_id(symbol, timeframe, "small", i)
            record["confirmed_wave_id"] = record["wave_id"]
            record["old_wave_id"] = prior[1] if prior is not None else None
            record["old_direction"] = prior[0]["dir"] if prior is not None else None
            record["break_dt"] = dates[prior[0]["i"]] if prior is not None else None
            # v1.3 P34 乙口径：box_type 判定（闪破 vs 盘整）
            record["box_type"] = _derive_box_type(i, record["consolidation_birth_bar"])
        _apply_common(record, relation, gap_bars)
        _apply_derived(record)
        return record

    transition = trace["transition"]
    if trace["system_state"] == "transition" and transition is not None:
        death_event, old_wave_id = deaths.get(transition["i"], (transition, None))
        record["old_wave_id"] = old_wave_id
        record["old_direction"] = transition["dir"]
        record["break_dt"] = dates[transition["i"]]
        record["broken_guard_pivot_id"] = _pivot_id(
            symbol, timeframe, "small", transition["guard_i"])
        record["broken_guard_price"] = transition["guard"]
        record["old_final_progress_extreme_pivot_id"] = _pivot_id(
            symbol, timeframe, "small", transition["progress_extreme_i"])
        record["old_final_progress_extreme_price"] = transition["progress_extreme_price"]
        record["transition_boundary_high"] = transition["transition_boundary_high"]
        record["transition_boundary_low"] = transition["transition_boundary_low"]
        record["transition_span"] = i - transition["i"]
        record["ambiguous_intraday_event"] = bool(transition.get("ambig"))
    _apply_candidates(record, trace["candidates"], symbol, timeframe)
    _apply_common(record, relation, gap_bars)
    _apply_derived(record)
    return record


def _big_pivot(P, start, end, high):
    values = range(start, end + 1)
    return (max if high else min)(values, key=lambda x: P[x])

def _big_guard_index(wave, i, H, L, born_zone0=None):
    """大波段在第 i 根的守护点 (pivot_index, price)：按换位记录推「当根」值（v1.1 / A3 修正）。
    最后一次 i 根及之前的换位决定；尚无换位时 = 出生所依小波段的盘整低点/高点（zone[0]）。
    旧实现拿波段最终守护价在 [b, i] 里找，守护点上移过的波段前段全错（314 只实测错 99.97%）。"""
    up = wave["dir"] == "UP"
    P = L if up else H
    moves = [m for m in wave["moves"] if m["i"] <= i]
    if moves:
        move = moves[-1]
        # Step 16（2026-12-02）修正：守护枢轴 = 区间最低低点（上涨）/ 最高高点（下跌），
        # 此前误传 up，取成了区间内最高的低点 / 最低的高点——价格对、位置错。
        return _big_pivot(P, move["top"][0], move["i"], not up), move["g"]
    first = wave["b"] if born_zone0 is None else born_zone0.get(wave["b"], wave["b"])
    return first, P[first]


def _big_series(waves, H, L, n, born_zone0, start=0, init=None, return_fold=False):
    """大波段活波段逐根的 (守护点, 进度极值)，一次线性扫描，避免逐根回看 [b, i]。

    E-1 续算：waves[0]（边界活波段，b < start）用 init=(mi, ext_i, guard) 从 start 续折；
    start 之前的序列保持 None。return_fold 时导出末态（alive 为 None 时调用方应丢弃）。
    """
    guard_series = [None] * n
    ext_series = [None] * n
    for wi, wave in enumerate(waves):
        up = wave["dir"] == "UP"
        P = L if up else H
        X = H if up else L
        since = wave.get("since", wave["b"])
        end = wave["d"] if wave.get("d") is not None else n - 1
        moves = wave["moves"]
        mi = 0
        first = born_zone0.get(wave["b"], wave["b"])
        guard = (first, P[first])
        ext_i = wave["b"]
        begin = wave["b"]
        if wi == 0 and init is not None and wave["b"] < start:
            mi, ext_i, guard = init["mi"], init["ext_i"], tuple(init["guard"])
            begin = start
        for i in range(begin, end + 1):
            if i > wave["b"] and ((X[i] > X[ext_i]) if up else (X[i] < X[ext_i])):
                ext_i = i
            while mi < len(moves) and moves[mi]["i"] <= i:
                move = moves[mi]
                guard = (_big_pivot(P, move["top"][0], move["i"], not up), move["g"])  # Step 16 修正，见 _big_guard_index
                mi += 1
            if i >= since and i >= start:
                guard_series[i] = guard
                ext_series[i] = (ext_i, X[ext_i])
    if return_fold:
        fold = dict(mi=mi, ext_i=ext_i, guard=list(guard)) if waves else None
        return guard_series, ext_series, fold
    return guard_series, ext_series

def _big_wave_at(waves, i):
    candidates = [w for w in waves if w.get("since", w["b"]) <= i and
                  (w.get("d") is None or i < w["d"])]
    return max(candidates, key=lambda w: w.get("since", w["b"])) if candidates else None


def _big_previous(waves, wave):
    for index, candidate in enumerate(waves):
        if candidate is wave:
            return waves[index - 1] if index else None
    return None



def big_system_state(snap, waves, bar_index):
    """Return the v3.1 big-layer system state for one bar."""
    if snap is not None:
        return "up_alive" if snap["dir"] == "UP" else "down_alive"
    if any(wave.get("d") == bar_index for wave in waves):
        return "transition"
    if any(wave.get("d") is not None and wave["d"] < bar_index for wave in waves):
        return "transition"
    return "uninitialized"

def _big_record(base, snap, waves, small_trace, small_events, i, dates, symbol, timeframe,
                relation, gap_bars, source_run_id, run_id, sample_version, H, L,
                series=None, born_zone0=None):
    record = dict(base)
    record["system_state"] = big_system_state(snap, waves, i)
    guard_series, ext_series = series if series is not None else (None, None)
    if snap is not None:
        wave = _big_wave_at(waves, i)
        direction = snap["dir"]
        record["wave_core_state"] = "alive"
        record["direction"] = direction
        if wave is not None:
            record["wave_id"] = _wave_id(symbol, timeframe, "big", wave["b"])
            # v1.1（B1 正名 + A3 修正）：当根守护点与进度极值，用逐根预计算的序列
            if guard_series is not None and guard_series[i] is not None:
                guard_index, guard_price = guard_series[i]
            else:
                guard_index, guard_price = _big_guard_index(wave, i, H, L, born_zone0)
            record["active_guard_pivot_id"] = _pivot_id(symbol, timeframe, "big", guard_index)
            record["active_guard_price"] = guard_price
            if ext_series is not None and ext_series[i] is not None:
                ext_index, ext_price = ext_series[i]
            else:
                ext_index = _big_pivot(H if direction == "UP" else L, wave["b"], i, direction == "UP")
                ext_price = H[ext_index] if direction == "UP" else L[ext_index]
            record["progress_extreme_pivot_id"] = _pivot_id(symbol, timeframe, "big", ext_index)
            record["progress_extreme_price"] = ext_price
            birth_event = next((e for e in small_events
                                if e["kind"] == "born" and e["i"] == wave["b"]), None)
            if i == wave["since"]:
                previous = _big_previous(waves, wave)
                if previous is None:
                    record["birth_type"] = "initial"
                else:
                    record["old_wave_id"] = _wave_id(symbol, timeframe, "big", previous["b"])
                    record["old_direction"] = previous["dir"]
                    record["break_dt"] = dates[previous["d"]]
                    record["birth_type"] = (
                        "same_direction_after_break"
                        if direction == previous["dir"]
                        else "opposite_direction_after_break"
                    )
                    record["transition_span"] = i - previous["d"]
                record["birth_bar_id"] = _pivot_id(symbol, timeframe, "big", i)
                record["confirmed_wave_id"] = record["wave_id"]
                if birth_event is not None:
                    record["consolidation_span"] = birth_event["zone"][1] - birth_event["zone"][0] + 1
                    record["consolidation_birth_bar"] = birth_event["zone"][1]  # v1.3：大层继承小层成立根
                    record["void_count"] = birth_event["voids"]
                    if previous is None:
                        record["transition_span"] = birth_event["trans"]
                    # v1.3 P34 乙口径：大层出生的 box_type 判定（同样用小层 zone）
                    record["box_type"] = _derive_box_type(i, record["consolidation_birth_bar"])
        record.update(new_count=snap["n"], no_new_span=snap["no_new_span"],
                      wave_age=snap["wave_age"], hl_count=snap["hl_count"], phase=snap["phase"])
        _apply_common(record, relation, gap_bars)
        _apply_derived(record)
        return record

    dead = next((w for w in waves if w.get("d") == i), None)
    if dead is not None:
        record["direction"] = dead["dir"]
        record["old_wave_id"] = _wave_id(symbol, timeframe, "big", dead["b"])
        record["old_direction"] = dead["dir"]
        record["break_dt"] = base["bar_dt"]
        guard_index, guard_price = _big_guard_index(dead, i, H, L, born_zone0)
        record["broken_guard_pivot_id"] = _pivot_id(symbol, timeframe, "big", guard_index)
        record["broken_guard_price"] = guard_price
        ext_index = _big_pivot(H if dead["dir"] == "UP" else L, dead["b"], i, dead["dir"] == "UP")
        record["old_final_progress_extreme_pivot_id"] = _pivot_id(
            symbol, timeframe, "big", ext_index)
        record["old_final_progress_extreme_price"] = H[ext_index] if dead["dir"] == "UP" else L[ext_index]
        record["transition_boundary_high"] = max(
            record["old_final_progress_extreme_price"], record["broken_guard_price"])
        record["transition_boundary_low"] = min(
            record["old_final_progress_extreme_price"], record["broken_guard_price"])
        record["transition_span"] = 0
        record["ambiguous_intraday_event"] = i in dead.get("newbars", [])

    # A1: big death-gap — transition after death, before rebirth
    if snap is None and dead is None:
        last_dead = max((w for w in waves if w.get("d") is not None and w["d"] < i),
                        key=lambda w: w["d"], default=None)
        if last_dead is not None:
            record["direction"] = last_dead["dir"]
            record["old_wave_id"] = _wave_id(symbol, timeframe, "big", last_dead["b"])
            record["old_direction"] = last_dead["dir"]
            record["break_dt"] = dates[last_dead["d"]]
            guard_index, guard_price = _big_guard_index(
                last_dead, last_dead["d"], H, L, born_zone0)
            record["broken_guard_pivot_id"] = _pivot_id(symbol, timeframe, "big", guard_index)
            record["broken_guard_price"] = guard_price
            ext_index = _big_pivot(H if last_dead["dir"] == "UP" else L,
                                   last_dead["b"], last_dead["d"], last_dead["dir"] == "UP")
            record["old_final_progress_extreme_pivot_id"] = _pivot_id(
                symbol, timeframe, "big", ext_index)
            record["old_final_progress_extreme_price"] = (
                H[ext_index] if last_dead["dir"] == "UP" else L[ext_index])
            record["transition_boundary_high"] = max(
                record["old_final_progress_extreme_price"], record["broken_guard_price"])
            record["transition_boundary_low"] = min(
                record["old_final_progress_extreme_price"], record["broken_guard_price"])
            record["transition_span"] = i - last_dead["d"]
            # R8（乙）：过渡期全程带旧波死亡根的同根歧义标志，与大层口径一致。
            record["ambiguous_intraday_event"] = last_dead["d"] in last_dead.get("newbars", [])
    # v1.1（B3 裁决 B）：大层候选 = 小层候选原样（小候选一出生，大波段必在同一根出生）。
    # 调用方传入的是本根的小层 trace 条目（small_trace[i]）。
    _apply_candidates(record, small_trace["candidates"], symbol, timeframe)
    _apply_common(record, relation, gap_bars)
    _apply_derived(record)
    return record


def _born_zone0(events):
    return {e["i"]: e["zone"][0] for e in events if e["kind"] == "born"}


def collect_dead_waves(symbol, bars, timeframe="D1"):
    """v1.1：为跨标的分位池收集本标的已死波段（与 `python -m malf` 的 add_meta 同口径）。
    返回 dict(small=[...], big=[...])：每条带 dir / dd（死亡日）/ final_span，读数字段小层 n、大层 cnt。"""
    rows = _normalize_bars(symbol, bars, timeframe)
    H = [_px(row[2]) for row in rows]
    L = [_px(row[3]) for row in rows]
    events, small_snaps = small_run(rows)
    sw = small_waves(events)
    bigs, alive = big_run(H, L, sw)
    big_snaps_list = big_snaps(H, L, bigs, alive)
    small = [dict(dir=w["dir"], dd=rows[w["d"]][0], final_span=w["final_span"],
                  n=w["n"], hl=w.get("hl", 1))
             for w in sw if w["d"] is not None]
    big = [dict(dir=w["dir"], dd=rows[w["d"]][0], final_span=big_final_span(w, big_snaps_list),
                cnt=w["cnt"]) for w in bigs]
    return dict(small=small, big=big)


def build_rank_pools(dead_by_layer):
    """dead_by_layer: dict(small=[...], big=[...])（见 collect_dead_waves）
    → dict(small=ExpandingPool, big=ExpandingPool)。"""
    from malf.percentile import ExpandingPool
    return dict(small=ExpandingPool(dead_by_layer["small"], "n"),
                big=ExpandingPool(dead_by_layer["big"], "cnt"))


def _fill_rank(record, pool, date, snap):
    """4.3.3：活波段才有；池不足 30 条为 None。"""
    if snap is None:
        return
    sorted_n, sorted_span = pool.before(date, snap["dir"])
    record["update_rank"] = pct(sorted_n, snap["n"])
    record["stagnation_rank"] = pct(sorted_span, snap["no_new_span"])


def _gap_arrays(small_snaps, big_snaps_list, dates, calendar):
    """AQ-11：按交易日历给两层逐 bar 快照补 gap_bars，返回 (gap_small, gap_big)。"""
    if calendar is None:
        return None, None
    cumulative = cum_gap(dates, calendar)
    gap_small = [None] * len(dates)
    gap_big = [None] * len(dates)
    attach_gap_bars(small_snaps, cumulative)
    attach_gap_bars(big_snaps_list, cumulative)
    for i, snap in enumerate(small_snaps):
        if snap is not None:
            gap_small[i] = snap["gap_bars"]
    for i, snap in enumerate(big_snaps_list):
        if snap is not None:
            gap_big[i] = snap["gap_bars"]
    return gap_small, gap_big


def _emit_records(symbol, timeframe, dates, start, end, source_run_id, run_id,
                  sample_version, small_snaps, small_trace, births, deaths,
                  all_big_waves, small_events, big_snaps_list, guard_series,
                  ext_series, born_zone0, gap_small, gap_big, rank_pools, H, L):
    """逐根组装两层记录（全量与续算共用同一段代码，避免两套口径）。"""
    records = []
    for i in range(start, end):
        date = dates[i]
        base_small = _empty_record(symbol, timeframe, "small", date, source_run_id, run_id, sample_version)
        base_big = _empty_record(symbol, timeframe, "big", date, source_run_id, run_id, sample_version)
        relation = layer_relation(small_snaps[i], big_snaps_list[i])
        small_record = _small_record(
            base_small, small_trace[i], small_snaps[i], births, deaths, i, dates, symbol, timeframe,
            relation, None if gap_small is None else gap_small[i])
        big_record = _big_record(
            base_big, big_snaps_list[i], all_big_waves, small_trace[i], small_events, i, dates,
            symbol, timeframe, relation, None if gap_big is None else gap_big[i],
            source_run_id, run_id, sample_version, H, L,
            series=(guard_series, ext_series), born_zone0=born_zone0)
        if rank_pools is not None:
            _fill_rank(small_record, rank_pools["small"], date, small_snaps[i])
            _fill_rank(big_record, rank_pools["big"], date, big_snaps_list[i])
        records.extend((small_record, big_record))
    return records


def build_wave_positions(symbol, bars, *, source_run_id, run_id, timeframe="D1",
                         sample_version=DEFAULT_SAMPLE_VERSION, calendar=None,
                         rank_pools=None, collect_snapshot=False):
    """Build deterministic small/big WavePosition records for one symbol.

    rank_pools（v1.1）：可选 dict(small=ExpandingPool, big=ExpandingPool)，由调用方用全市场
    已死波段建好（build_rank_pools）。提供时按 4.3.3 给活波段填 update_rank / stagnation_rank：
    池 = 同级别、同方向、死亡日 <= 当日（含当日跨股），不足 30 条为 None。池按标的顺序使用：
    每只标的起始日 seek 一次，之后日期递增。

    collect_snapshot（E-1，2026-12-05）：True 时返回 (records, snapshot)。快照取自同一次
    全量运行的折叠终态，不另设"生成态"路径；61 键记录逐字节不变。"""
    source_run_id = _require_run_id(source_run_id, "source_run_id")
    run_id = _require_run_id(run_id, "run_id")
    if not isinstance(sample_version, str) or not sample_version.strip():
        raise ValueError("sample_version is required")
    rows = _normalize_bars(symbol, bars, timeframe)
    dates = [row[0] for row in rows]
    H = [_px(row[2]) for row in rows]
    L = [_px(row[3]) for row in rows]
    if collect_snapshot:
        events, small_snaps, small_trace, small_state = small_run_trace(
            rows, return_state=True, prices=(H, L))
    else:
        events, small_snaps, small_trace = small_run_trace(rows, prices=(H, L))
        small_state = None
    births, deaths = _small_wave_context(events, symbol, timeframe)
    small_waves_list = small_waves(events)
    if collect_snapshot:
        bigs, big_alive, big_state = big_run(H, L, small_waves_list, return_state=True)
    else:
        bigs, big_alive = big_run(H, L, small_waves_list)
        big_state = None
    all_big_waves = bigs + ([big_alive] if big_alive is not None else [])
    born_zone0 = _born_zone0(events)
    if collect_snapshot:
        big_snaps_list, snaps_fold = big_snaps(H, L, bigs, big_alive, return_fold=True)
        guard_series, ext_series, series_fold = _big_series(
            all_big_waves, H, L, len(rows), born_zone0, return_fold=True)
        if big_alive is None:
            snaps_fold = series_fold = None
        else:
            # 设计 2.5 自校验：折叠态必须复现全量路径边界快照的 (cnt, no_new_span)。
            last_snap = big_snaps_list[-1]
            if (last_snap is None
                    or snaps_fold["cnt"] != last_snap["n"]
                    or snaps_fold["span"] != last_snap["no_new_span"]):
                raise ValueError("snapshot snaps_fold self-check failed")
    else:
        big_snaps_list = big_snaps(H, L, bigs, big_alive)
        guard_series, ext_series = _big_series(all_big_waves, H, L, len(rows), born_zone0)
        snaps_fold = series_fold = None
    gap_small, gap_big = _gap_arrays(small_snaps, big_snaps_list, dates, calendar)
    if rank_pools is not None:
        for pool in rank_pools.values():
            pool.seek(dates[0])

    records = _emit_records(
        symbol, timeframe, dates, 0, len(dates), source_run_id, run_id, sample_version,
        small_snaps, small_trace, births, deaths, all_big_waves, events,
        big_snaps_list, guard_series, ext_series, born_zone0, gap_small, gap_big,
        rank_pools, H, L)
    validate_wave_positions(records)
    if not collect_snapshot:
        return records
    snapshot = _assemble_snapshot(
        symbol, timeframe, len(rows), dates, events, small_state, small_waves_list,
        bigs, big_alive, big_state, snaps_fold, series_fold, born_zone0)
    return records, snapshot


def _assemble_snapshot(symbol, timeframe, n, dates, events, small_state,
                       small_waves_list, bigs, big_alive, big_state,
                       snaps_fold, series_fold, born_zone0,
                       previous_death=None, current_birth=None, carry=None):
    """把一次运行的折叠终态组装成快照 dict（纯数据）。

    carry（续算用）：dict(previous_death, current_birth, transition_death_i,
    transition_wave_id, born_zone0) —— 边界之前、已不在 events 里的上下文。
    """
    deaths = {}
    prev = previous_death
    cur_birth = current_birth
    for event in events:
        if event["kind"] == "born":
            cur_birth = event["i"]
        elif event["kind"] == "dead" and cur_birth is not None:
            wave_id = _wave_id(symbol, timeframe, "small", cur_birth)
            deaths[event["i"]] = (event, wave_id)
            prev = (event, wave_id)
            cur_birth = None
    transition_wave_id = None
    last_dead = small_state["last_dead"]
    if small_state["state"] is None and last_dead is not None:
        if carry is not None and carry.get("transition_death_i") == last_dead["i"]:
            transition_wave_id = carry.get("transition_wave_id")
        else:
            entry = deaths.get(last_dead["i"])
            if entry is not None:
                transition_wave_id = entry[1]
    context = dict(
        previous_death=([prev[0], prev[1]] if prev is not None else None),
        current_birth=cur_birth,
        transition_wave_id=transition_wave_id,
    )
    k = big_state["k"]
    tail = ([small_waves_list[k]]
            if (k is not None and 0 <= k < len(small_waves_list)) else [])
    alive_born = None
    if tail and tail[0].get("d") is None:
        alive_born = next((e for e in events
                           if e["kind"] == "born" and e["i"] == tail[0]["b"]), None)
        if alive_born is None and carry is not None:
            alive_born = carry.get("alive_small_born_event")
    sw = dict(k=k, tail=tail, alive_small_born_event=alive_born)
    zone0 = dict(born_zone0)
    if carry is not None:
        for key, value in (carry.get("born_zone0") or {}).items():
            zone0.setdefault(int(key), value)
    if tail:
        # 未来从这条边界小波段倒算继承的大波段要用它的盘整低点/高点（zone[0]）。
        zone0.setdefault(tail[0]["b"], tail[0]["zone"][0])
    extra = {}
    for wave in bigs[-2:] + ([big_alive] if big_alive is not None else []):
        if wave["b"] in zone0:
            extra[wave["b"]] = zone0[wave["b"]]
    bigctx = dict(dead_tail=bigs[-2:], snaps_fold=snaps_fold,
                  series_fold=series_fold, born_zone0_extra=extra)
    return snapshot_mod.make_snapshot(
        symbol=symbol, bar_count=n, last_bar_dt=dates[-1],
        small=small_state, context=context, sw=sw, big=big_state, bigctx=bigctx)


def build_wave_positions_resume(symbol, bars, snapshot, *, source_run_id, run_id,
                                timeframe="D1", sample_version=DEFAULT_SAMPLE_VERSION,
                                calendar=None, rank_pools=None,
                                collect_dead=False, emit_records=True):
    """E-1：从快照续算新根，只产出 bars[B:] 的记录，并返回推进后的新快照。

    函数本身只负责"快照可用"的情形；symbol/版本/边界任一不符即抛 ValueError，
    由调用方回退整只回放（快照只影响速度，永不影响读数）。

    collect_dead（E-5，2026-12-05）：True 时多返回一项 dead = dict(small=[...], big=[...])，
    即**本段新死**的波段，条目格式与 collect_dead_waves 逐字段同口径
    （小层 dir/dd/final_span/n，大层 dir/dd/final_span/cnt，dd 为死亡日）。
    旧死波段 + dead == 对完整 bars 跑 collect_dead_waves 的结果（tests/test_dead_pool_equiv.py）。
    emit_records=False 时不算记录（只走 Core 与折叠，供"先收新死波段、后建池"的第一遍用）。
    两项都只增加返回、不改任何判定，61 键记录不受影响。
    """
    source_run_id = _require_run_id(source_run_id, "source_run_id")
    run_id = _require_run_id(run_id, "run_id")
    if not isinstance(sample_version, str) or not sample_version.strip():
        raise ValueError("sample_version is required")
    if snapshot.get("symbol") != symbol:
        raise ValueError("snapshot symbol mismatch")
    bad = snapshot_mod.version_mismatches(snapshot)
    if bad:
        raise ValueError("snapshot version mismatch: %s" % ",".join(bad))
    rows = _normalize_bars(symbol, bars, timeframe)
    dates = [row[0] for row in rows]
    boundary = snapshot["bar_count"]
    if len(rows) <= boundary:
        raise ValueError("no new bars after snapshot boundary")
    if dates[boundary - 1] != snapshot["last_bar_dt"]:
        raise ValueError("snapshot boundary date mismatch")
    H = [_px(row[2]) for row in rows]
    L = [_px(row[3]) for row in rows]

    # 小层：从边界续算；snaps/trace 与全量路径同长（边界前为 None）。
    small_init = snapshot["small"]
    events, small_snaps, small_trace, small_state = small_run_trace(
        rows, start=boundary, init=small_init, return_state=True, prices=(H, L))

    ctx = snapshot["context"]
    carry_prev = (ctx["previous_death"] if ctx.get("previous_death") is not None else None)
    births, deaths = _small_wave_context(
        events, symbol, timeframe,
        init=dict(previous_death=carry_prev, current_birth=ctx.get("current_birth")))
    last_dead = small_init["last_dead"]
    if (last_dead is not None and ctx.get("transition_wave_id") is not None
            and ctx.get("transition_wave_id") != ""):
        deaths.setdefault(last_dead["i"], (None, ctx["transition_wave_id"]))

    tail = snapshot["sw"]["tail"]
    sw_tail = tail[0] if tail else None
    small_waves_list = small_waves(events, tail=sw_tail)
    small_events = ([snapshot["sw"]["alive_small_born_event"]]
                    if snapshot["sw"].get("alive_small_born_event") is not None else [])
    small_events = small_events + events

    # 大层：SW 用截断列表（下标 0 = 边界小波段），k 同步重映射。
    big_init = dict(snapshot["big"])
    big_init["k"] = 0 if sw_tail is not None else -1
    if big_init["big"] is not None:
        big_init["big"] = dict(big_init["big"])
        big_init["big"]["sw"] = [0] if sw_tail is not None else []
    bigs_new, big_alive, big_state = big_run(
        H, L, small_waves_list, start=boundary, init=big_init, return_state=True)
    dead_tail = [dict(w) for w in snapshot["bigctx"]["dead_tail"]]
    all_big_waves = dead_tail + bigs_new + ([big_alive] if big_alive is not None else [])
    resume_waves = bigs_new + ([big_alive] if big_alive is not None else [])

    big_snaps_list, snaps_fold = big_snaps(
        H, L, bigs_new, big_alive, start=boundary,
        init=snapshot["bigctx"]["snaps_fold"], return_fold=True)
    born_zone0 = {}
    if sw_tail is not None:
        born_zone0[sw_tail["b"]] = sw_tail["zone"][0]
    for event in events:
        if event["kind"] == "born":
            born_zone0[event["i"]] = event["zone"][0]
    for key, value in (snapshot["bigctx"].get("born_zone0_extra") or {}).items():
        born_zone0.setdefault(int(key), value)
    guard_series, ext_series, series_fold = _big_series(
        resume_waves, H, L, len(rows), born_zone0, start=boundary,
        init=snapshot["bigctx"]["series_fold"], return_fold=True)
    if big_alive is None:
        snaps_fold = series_fold = None

    dead = None
    if collect_dead:
        # 本段新死：边界小波段若在旧跑里已死，已在旧池，这里按 d >= boundary 排除；
        # 大层 bigs_new 全部是本段死的（边界活大波段死在本段也在其中）。
        # big_final_span 读"击穿前一根"的未推进时长；边界活大波段若死在新段第一根，
        # 那一格在续算里是 None，会错冻成 0。用快照折叠态补这一格——E-1 自校验已保证
        # 折叠 span == 全量路径边界快照的 no_new_span，故与 collect_dead_waves 同值。
        snaps_final = big_snaps_list
        fold = snapshot["bigctx"].get("snaps_fold")
        if fold is not None and big_snaps_list[boundary - 1] is None:
            snaps_final = list(big_snaps_list)
            snaps_final[boundary - 1] = dict(no_new_span=fold["span"])
        dead = dict(
            small=[dict(dir=w["dir"], dd=dates[w["d"]], final_span=w["final_span"],
                        n=w["n"], hl=w.get("hl", 1))
                   for w in small_waves_list
                   if w["d"] is not None and w["d"] >= boundary],
            big=[dict(dir=w["dir"], dd=dates[w["d"]],
                      final_span=big_final_span(w, snaps_final), cnt=w["cnt"])
                 for w in bigs_new])

    carry = dict(
        previous_death=carry_prev,
        current_birth=ctx.get("current_birth"),
        transition_death_i=(last_dead["i"] if last_dead is not None else None),
        transition_wave_id=ctx.get("transition_wave_id"),
        alive_small_born_event=snapshot["sw"].get("alive_small_born_event"),
        born_zone0=snapshot["bigctx"].get("born_zone0_extra"),
    )
    snapshot_new = _assemble_snapshot(
        symbol, timeframe, len(rows), dates, events, small_state,
        small_waves_list, dead_tail + bigs_new, big_alive, big_state,
        snaps_fold, series_fold, born_zone0, previous_death=carry_prev,
        current_birth=ctx.get("current_birth"), carry=carry)
    if not emit_records:
        return ([], snapshot_new, dead) if collect_dead else ([], snapshot_new)

    gap_small, gap_big = _gap_arrays(small_snaps, big_snaps_list, dates, calendar)
    if rank_pools is not None:
        # 定位到第一根新根（而非边界前一根）：首次 before() 之后的前缀完全相同
        # （都是 dd <= dates[boundary]），但长期停牌后复牌的标的只需前跳一次，
        # 不必先退回几年前的边界日期再跳回来。
        for pool in rank_pools.values():
            pool.seek(dates[boundary])

    records = _emit_records(
        symbol, timeframe, dates, boundary, len(dates), source_run_id, run_id,
        sample_version, small_snaps, small_trace, births, deaths, all_big_waves,
        small_events, big_snaps_list, guard_series, ext_series, born_zone0,
        gap_small, gap_big, rank_pools, H, L)
    validate_wave_positions(records)
    return (records, snapshot_new, dead) if collect_dead else (records, snapshot_new)


def validate_wave_position(record):
    if not isinstance(record, dict):
        raise ValueError("WavePosition must be a dict")
    if set(record) != set(WAVE_POSITION_KEYS):
        missing = sorted(set(WAVE_POSITION_KEYS) - set(record))
        extra = sorted(set(record) - set(WAVE_POSITION_KEYS))
        raise ValueError("schema mismatch: missing=%s extra=%s" % (missing, extra))
    forbidden = FORBIDDEN_FIELDS.intersection(record)
    if forbidden:
        raise ValueError("forbidden Service field: %s" % sorted(forbidden)[0])
    if record["layer"] not in ("small", "big"):
        raise ValueError("invalid layer")
    if record["timeframe"] != "D1":
        raise ValueError("timeframe must be D1")
    if not record["source_run_id"] or not record["run_id"]:
        raise ValueError("source_run_id and run_id are required")
    if record["system_state"] not in SYSTEM_STATES:
        raise ValueError("invalid system_state")
    if record["direction"] is not None and record["direction"] not in DIRECTIONS:
        raise ValueError("invalid direction")
    if record["phase"] is not None and record["phase"] not in PHASES:
        raise ValueError("invalid phase")
    if record["layer_relation"] is not None and record["layer_relation"] not in RELATIONS:
        raise ValueError("invalid layer_relation")
    if record["birth_type"] is not None and record["birth_type"] not in BIRTH_TYPES:
        raise ValueError("invalid birth_type")
    if record["wave_core_state"] not in (None, "alive"):
        raise ValueError("invalid wave_core_state")
    for key, value in VERSION_METADATA.items():
        expected = record[key] if key != "sample_version" else record[key]
        if expected is None or not isinstance(expected, str) or not expected:
            raise ValueError("missing provenance: %s" % key)

    # A2: tighten contract validation
    # (1) numeric fields >= 0
    numeric_fields = ("new_count", "no_new_span", "wave_age", "hl_count",
                      "consolidation_span", "void_count", "transition_span")
    for field in numeric_fields:
        value = record[field]
        if value is not None and (not isinstance(value, int) or value < 0):
            raise ValueError("%s must be non-negative integer or null" % field)

    # (2) alive system_state ⇒ direction and wave_id present
    if record["system_state"] in ("up_alive", "down_alive"):
        if record["direction"] is None:
            raise ValueError("alive system_state requires direction")
        if record["wave_id"] is None:
            raise ValueError("alive system_state requires wave_id")

    # (3) bar_dt must be ISO calendar date or the YYYY-NNN synthetic-fixture format
    bar_dt = record["bar_dt"]
    if (bar_dt is None or not isinstance(bar_dt, str)
            or not _BAR_DT_RE.match(bar_dt)):
        raise ValueError("bar_dt must be YYYY-MM-DD (or synthetic fixture label)")

    # (4) registered version check (authority §4.2.10); single source = module
    # constants above (VERSION_METADATA), so a version bump cannot leave the
    # validator stale.
    for key in ("core_rule_version", "lifespan_rule_version",
                "pivot_detection_rule_version", "core_event_ordering_version",
                "price_compare_policy", "service_version", "schema_version"):
        expected = VERSION_METADATA[key]
        actual = record.get(key)
        if actual != expected:
            raise ValueError("%s must be '%s' (got '%s')" % (key, expected, actual))

    # v1.1 contract: candidates / active guard / progress extreme / rank
    # Step 14 R1（2026-12-02）：此前 15 键不查类型/枚举，脏值可过；以下补齐，不改 schema。
    for field in ID_FIELDS:
        value = record[field]
        if value is not None and not isinstance(value, str):
            raise ValueError("%s must be string or null" % field)
    symbol = record["symbol"]
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("symbol must be a non-empty string")
    if record["old_direction"] is not None and record["old_direction"] not in DIRECTIONS:
        raise ValueError("invalid old_direction")
    break_dt = record["break_dt"]
    if break_dt is not None and (not isinstance(break_dt, str) or not _BAR_DT_RE.match(break_dt)):
        raise ValueError("break_dt must be a date string or null")
    # small_below_big_high：只在 layer_relation == "same" 时有值（malf/core.py layer_relation）
    below = record["small_below_big_high"]
    if record["layer_relation"] == "same":
        if not isinstance(below, bool):
            raise ValueError("small_below_big_high must be boolean when layer_relation is same")
    elif below is not None:
        raise ValueError("small_below_big_high is only for layer_relation same")
    gap = record["gap_bars"]
    if gap is not None and (not isinstance(gap, int) or isinstance(gap, bool) or gap < 0):
        raise ValueError("gap_bars must be non-negative integer or null")
    ambig = record["ambiguous_intraday_event"]
    if ambig is not None and not isinstance(ambig, bool):
        raise ValueError("ambiguous_intraday_event must be boolean or null")

    count = record["candidate_count"]
    if not isinstance(count, int) or isinstance(count, bool) or count not in (0, 1, 2):
        raise ValueError("candidate_count must be 0, 1 or 2")
    present = 0
    for prefix in CANDIDATE_PREFIXES:
        pivot_id = record[prefix + "_candidate_guard_pivot_id"]
        companions = [record[prefix + "_candidate_" + f] for f in CANDIDATE_FIELDS[1:]]
        if pivot_id is None:
            if any(v is not None for v in companions):
                raise ValueError("%s candidate fields require guard_pivot_id" % prefix)
        else:
            present += 1
            if any(v is None for v in companions):
                raise ValueError("%s candidate is missing companion fields" % prefix)
    if present != count:
        raise ValueError("candidate_count does not match published candidates")
    for field in PRICE_FIELDS:
        value = record[field]
        if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
            raise ValueError("%s must be non-negative integer or null" % field)
    for prefix in CANDIDATE_PREFIXES:
        value = record[prefix + "_candidate_void_count"]
        if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
            raise ValueError("%s_candidate_void_count must be non-negative integer or null" % prefix)
    alive = record["system_state"] in ("up_alive", "down_alive")
    own = ("active_guard_pivot_id", "active_guard_price",
           "progress_extreme_pivot_id", "progress_extreme_price")
    if alive:
        if any(record[f] is None for f in own):
            raise ValueError("alive record requires active guard and progress extreme")
    elif any(record[f] is not None for f in own):
        raise ValueError("active guard / progress extreme only on alive records")
    for field in RANK_FIELDS:
        value = record[field]
        if value is not None and (not isinstance(value, (int, float)) or isinstance(value, bool)
                                  or not 0 <= value <= 1):
            raise ValueError("%s must be a number in [0, 1] or null" % field)
    # Step 14 R1：候选守护枢轴也是标识字段
    for prefix in CANDIDATE_PREFIXES:
        value = record[prefix + "_candidate_guard_pivot_id"]
        if value is not None and not isinstance(value, str):
            raise ValueError("%s_candidate_guard_pivot_id must be string or null" % prefix)
    # Step 14 R1：过渡追溯成组一致性
    # (a) 守护点 / 进度极值：标识与价格同有同无
    for id_field, price_field in (("broken_guard_pivot_id", "broken_guard_price"),
                                  ("old_final_progress_extreme_pivot_id",
                                   "old_final_progress_extreme_price")):
        if (record[id_field] is None) != (record[price_field] is None):
            raise ValueError("%s and %s must be both present or both null"
                             % (id_field, price_field))
    # (b) 过渡区上下边界 = 两条线的较大 / 较小；两条线同有同无、与边界同有同无
    lines = (record["broken_guard_price"], record["old_final_progress_extreme_price"])
    hi = record["transition_boundary_high"]
    lo = record["transition_boundary_low"]
    if any(v is not None for v in lines):
        if hi is None or lo is None or any(v is None for v in lines):
            raise ValueError("transition boundaries require both lines")
        if hi != max(lines) or lo != min(lines):
            raise ValueError("transition boundaries must equal max/min of the two lines")
    elif hi is not None or lo is not None:
        raise ValueError("transition boundaries without the two lines")
    # (c) 旧波段三元组同有同无
    trio = (record["old_wave_id"], record["old_direction"], record["break_dt"])
    if any(v is not None for v in trio) and not all(v is not None for v in trio):
        raise ValueError("old_wave_id, old_direction and break_dt must be present together")
    # (d) 出生根：birth_bar_id 与 confirmed_wave_id 同有同无，且后者 = wave_id
    if (record["birth_bar_id"] is None) != (record["confirmed_wave_id"] is None):
        raise ValueError("birth_bar_id and confirmed_wave_id must be both present or both null")
    if record["confirmed_wave_id"] is not None and record["confirmed_wave_id"] != record["wave_id"]:
        raise ValueError("confirmed_wave_id must equal wave_id")
    if record["system_state"] == "transition":
        if record["broken_guard_pivot_id"] is None or record["old_wave_id"] is None:
            raise ValueError("transition record requires broken guard and old wave")
        if record["direction"] != record["old_direction"]:
            raise ValueError("transition direction must be the old wave direction (L-T5)")
    if record["system_state"] in ("up_alive", "down_alive"):
        for field in ("broken_guard_pivot_id", "broken_guard_price",
                      "old_final_progress_extreme_pivot_id",
                      "old_final_progress_extreme_price",
                      "transition_boundary_high", "transition_boundary_low"):
            if record[field] is not None:
                raise ValueError("alive record must not carry transition trace: %s" % field)
    # P32 prior_dir：transition 时 = old_direction（非 null）；其他态 null
    prior_dir = record["prior_dir"]
    if record["system_state"] == "transition":
        if prior_dir not in DIRECTIONS:
            raise ValueError("prior_dir must be UP or DN for transition records")
        if prior_dir != record["old_direction"]:
            raise ValueError("prior_dir must equal old_direction")
    elif prior_dir is not None:
        raise ValueError("prior_dir must be null for non-transition records")
    # P33 beyond_frame：小层 layer_relation=="same" 且活波段时非 null 且 == !small_below_big_high；其余 null
    beyond = record["beyond_frame"]
    if (record["layer"] == "small"
            and record["layer_relation"] == "same"
            and record["wave_core_state"] == "alive"):
        if beyond is None:
            raise ValueError("beyond_frame must be non-null for small alive same-layer records")
        if not isinstance(beyond, bool):
            raise ValueError("beyond_frame must be boolean")
        below = record["small_below_big_high"]
        if below is not None and beyond != (not below):
            raise ValueError("beyond_frame must equal !small_below_big_high")
    elif beyond is not None:
        raise ValueError("beyond_frame must be null outside small/alive/same context")
    # P34 box_type：有 consolidation_span 时非 null 且值在 BOX_TYPES；无则 null
    box = record["box_type"]
    if record["consolidation_span"] is not None:
        if box not in BOX_TYPES:
            raise ValueError("box_type must be '闪破' or '盘整' when consolidation_span is set")
    elif box is not None:
        raise ValueError("box_type must be null when consolidation_span is null")
    return True


def validate_wave_positions(records):
    seen = set()
    for record in records:
        validate_wave_position(record)
        key = (record["symbol"], record["timeframe"], record["bar_dt"],
               record["layer"], record["service_version"])
        if key in seen:
            raise ValueError("duplicate natural key: %s" % (key,))
        seen.add(key)
    return True


def write_wave_positions(records, path, *, ordered=False):
    """Write validated JSON Lines; ordered mode is an explicit streaming option."""
    seen = set() if not ordered else None
    previous = None
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        for record in records:
            validate_wave_position(record)
            key = (record["symbol"], record["timeframe"], record["bar_dt"],
                   record["layer"], record["service_version"])
            if ordered:
                order_key = (record["symbol"], record["timeframe"], record["bar_dt"],
                             0 if record["layer"] == "small" else 1, record["service_version"])
                if previous is not None and order_key <= previous:
                    raise ValueError("ordered records must be unique and sorted")
                previous = order_key
            elif key in seen:
                raise ValueError("duplicate natural key: %s" % (key,))
            else:
                seen.add(key)
            ordered_record = {field: record[field] for field in WAVE_POSITION_KEYS}
            dump(ordered_record, stream, ensure_ascii=False, separators=(",", ":"))
            stream.write("\n")


def write_run_metadata(path, *, source_run_id, run_id, input_path, record_count,
                       symbol_count, first_bar_dt, last_bar_dt,
                       sample_version=DEFAULT_SAMPLE_VERSION, extra=None):
    """Write reproducibility metadata for a Service JSONL run.
    extra（v1.1）：可选 dict，并入 metadata（如分位池规模、rank 是否注入）。"""
    source_run_id = _require_run_id(source_run_id, "source_run_id")
    run_id = _require_run_id(run_id, "run_id")
    if not isinstance(sample_version, str) or not sample_version.strip():
        raise ValueError("sample_version is required")
    metadata = dict(VERSION_METADATA)
    metadata["sample_version"] = sample_version
    metadata.update(
        source_run_id=source_run_id,
        run_id=run_id,
        input_path=input_path,
        record_count=record_count,
        symbol_count=symbol_count,
        first_bar_dt=first_bar_dt,
        last_bar_dt=last_bar_dt,
    )
    if extra:
        metadata.update(extra)
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        dump(metadata, stream, ensure_ascii=False, separators=(",", ":"))
        stream.write("\n")
