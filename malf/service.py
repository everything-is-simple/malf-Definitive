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
    small_run_trace,
    small_waves,
)

CORE_RULE_VERSION = "malf-core-v3.1"
LIFESPAN_RULE_VERSION = "malf-lifespan-v3.1"
PIVOT_DETECTION_RULE_VERSION = "fractal_k2_v1.0"
CORE_EVENT_ORDERING_VERSION = "core-event-order-v1"
PRICE_COMPARE_POLICY = "hfq_x100_halfup_v1"
DEFAULT_SAMPLE_VERSION = "input-defined-v1"
SERVICE_VERSION = "malf-service-v1.0"
SCHEMA_VERSION = "wave-position-v1.0"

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
    "active_candidate_guard_pivot_id", "active_candidate_direction",
    "birth_bar_id", "confirmed_wave_id",
    "new_count", "no_new_span", "wave_age", "transition_span",
    "update_rank", "stagnation_rank",
    "birth_type", "consolidation_span", "void_count",
    "hl_count", "phase", "layer_relation", "small_below_big_high",
    "gap_bars", "ambiguous_intraday_event",
    "core_rule_version", "lifespan_rule_version",
    "pivot_detection_rule_version", "core_event_ordering_version",
    "price_compare_policy", "sample_version", "service_version",
    "schema_version", "source_run_id", "run_id",
)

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


def _small_wave_context(events, symbol, timeframe):
    births = {}
    deaths = {}
    previous_death = None
    current_birth = None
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


def _select_candidate(candidates, direction=None):
    matching = [c for c in candidates if direction is None or c["direction"] == direction]
    if not matching:
        matching = candidates
    return max(matching, key=lambda c: c["pivot_i"]) if matching else None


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
        record["active_candidate_guard_pivot_id"] = _pivot_id(
            symbol, timeframe, "small", active["guard_i"])
        record["active_candidate_direction"] = active["dir"]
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
            record["void_count"] = event["voids"]
            record["transition_span"] = event["trans"]
            record["birth_bar_id"] = _pivot_id(symbol, timeframe, "small", i)
            record["confirmed_wave_id"] = record["wave_id"]
            record["old_wave_id"] = prior[1] if prior is not None else None
            record["old_direction"] = prior[0]["dir"] if prior is not None else None
            record["break_dt"] = dates[prior[0]["i"]] if prior is not None else None
            record["active_candidate_guard_pivot_id"] = _pivot_id(
                symbol, timeframe, "small", active["guard_i"])
        _apply_common(record, relation, gap_bars)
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
        candidate = _select_candidate(trace["candidates"])
        if candidate is not None:
            record["active_candidate_guard_pivot_id"] = _pivot_id(
                symbol, timeframe, "small", candidate["pivot_i"])
            record["active_candidate_direction"] = candidate["direction"]
        record["transition_span"] = i - transition["i"]
        record["ambiguous_intraday_event"] = bool(transition.get("ambig"))
    _apply_common(record, relation, gap_bars)
    return record


def _big_pivot(P, start, end, high):
    values = range(start, end + 1)
    return (max if high else min)(values, key=lambda x: P[x])

def _big_guard_index(wave, i, H, L):
    direction = wave["dir"]
    values = L if direction == "UP" else H
    wanted = wave["guard"]
    matches = [j for j in range(wave["b"], i + 1) if values[j] == wanted]
    return matches[-1] if matches else wave["b"]

def _big_wave_at(waves, i):
    candidates = [w for w in waves if w.get("since", w["b"]) <= i and
                  (w.get("d") is None or i < w["d"])]
    return max(candidates, key=lambda w: w.get("since", w["b"])) if candidates else None


def _big_previous(waves, wave):
    for index, candidate in enumerate(waves):
        if candidate is wave:
            return waves[index - 1] if index else None
    return None



def _big_record(base, snap, waves, small_trace, small_events, i, dates, symbol, timeframe,
                relation, gap_bars, source_run_id, run_id, sample_version, H, L):
    record = dict(base)
    if snap is not None:
        wave = _big_wave_at(waves, i)
        direction = snap["dir"]
        record["system_state"] = "up_alive" if direction == "UP" else "down_alive"
        record["wave_core_state"] = "alive"
        record["direction"] = direction
        if wave is not None:
            record["wave_id"] = _wave_id(symbol, timeframe, "big", wave["b"])
            guard_index = _big_guard_index(wave, i, H, L)
            record["active_candidate_guard_pivot_id"] = _pivot_id(
                symbol, timeframe, "big", guard_index)
            record["active_candidate_direction"] = direction
            start = wave["b"]
            guard_index = None
            if wave["moves"]:
                moves = [m for m in wave["moves"] if m["i"] <= i]
                if moves:
                    move = moves[-1]
                    guard_index = _big_pivot(L if direction == "UP" else H,
                                             move["top"][0], move["i"], direction != "UP")
                    record["active_candidate_guard_pivot_id"] = _pivot_id(
                        symbol, timeframe, "big", guard_index)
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
                    record["void_count"] = birth_event["voids"]
                    if previous is None:
                        record["transition_span"] = birth_event["trans"]
        record.update(new_count=snap["n"], no_new_span=snap["no_new_span"],
                      wave_age=snap["wave_age"], hl_count=snap["hl_count"], phase=snap["phase"])
        _apply_common(record, relation, gap_bars)
        return record

    dead = next((w for w in waves if w.get("d") == i), None)
    if dead is not None:
        record["system_state"] = "transition"
        record["direction"] = dead["dir"]
        record["old_wave_id"] = _wave_id(symbol, timeframe, "big", dead["b"])
        record["old_direction"] = dead["dir"]
        record["break_dt"] = base["bar_dt"]
        guard_index = dead["b"]
        if dead["moves"]:
            moves = [m for m in dead["moves"] if m["i"] <= i]
            if moves:
                move = moves[-1]
                guard_index = _big_pivot(L if dead["dir"] == "UP" else H,
                                         move["top"][0], move["i"], dead["dir"] != "UP")
        record["broken_guard_pivot_id"] = _pivot_id(symbol, timeframe, "big", guard_index)
        record["broken_guard_price"] = dead["guard"]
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
            record["system_state"] = "transition"
            record["direction"] = last_dead["dir"]
            record["old_wave_id"] = _wave_id(symbol, timeframe, "big", last_dead["b"])
            record["old_direction"] = last_dead["dir"]
            record["break_dt"] = dates[last_dead["d"]]
            guard_index = last_dead["b"]
            if last_dead["moves"]:
                moves = [m for m in last_dead["moves"] if m["i"] <= last_dead["d"]]
                if moves:
                    move = moves[-1]
                    guard_index = _big_pivot(L if last_dead["dir"] == "UP" else H,
                                             move["top"][0], move["i"], last_dead["dir"] != "UP")
            record["broken_guard_pivot_id"] = _pivot_id(symbol, timeframe, "big", guard_index)
            record["broken_guard_price"] = last_dead["guard"]
            ext_index = _big_pivot(H if last_dead["dir"] == "UP" else L,
                                   last_dead["b"], last_dead["d"], last_dead["dir"] == "UP")
            record["old_final_progress_extreme_pivot_id"] = _pivot_id(
                symbol, timeframe, "big", ext_index)
            record["old_final_progress_extreme_price"] = (H[ext_index] if last_dead["dir"] == "UP"
                                                          else L[ext_index])
            record["transition_boundary_high"] = max(
                record["old_final_progress_extreme_price"], record["broken_guard_price"])
            record["transition_boundary_low"] = min(
                record["old_final_progress_extreme_price"], record["broken_guard_price"])
            record["transition_span"] = i - last_dead["d"]
            record["ambiguous_intraday_event"] = False
    _apply_common(record, relation, gap_bars)
    return record


def build_wave_positions(symbol, bars, *, source_run_id, run_id, timeframe="D1",
                         sample_version=DEFAULT_SAMPLE_VERSION, calendar=None):
    """Build deterministic small/big WavePosition records for one symbol."""
    source_run_id = _require_run_id(source_run_id, "source_run_id")
    run_id = _require_run_id(run_id, "run_id")
    if not isinstance(sample_version, str) or not sample_version.strip():
        raise ValueError("sample_version is required")
    rows = _normalize_bars(symbol, bars, timeframe)
    dates = [row[0] for row in rows]
    H = [_px(row[2]) for row in rows]
    L = [_px(row[3]) for row in rows]
    events, small_snaps, small_trace = small_run_trace(rows)
    births, deaths = _small_wave_context(events, symbol, timeframe)
    small_waves_list = small_waves(events)
    bigs, big_alive = big_run(H, L, small_waves_list)
    big_snaps_list = big_snaps(H, L, bigs, big_alive)
    all_big_waves = bigs + ([big_alive] if big_alive is not None else [])
    gap_small = gap_big = None
    if calendar is not None:
        cumulative = cum_gap(dates, calendar)
        gap_small = [None] * len(rows)
        gap_big = [None] * len(rows)
        attach_gap_bars(small_snaps, cumulative)
        attach_gap_bars(big_snaps_list, cumulative)
        for i, snap in enumerate(small_snaps):
            if snap is not None:
                gap_small[i] = snap["gap_bars"]
        for i, snap in enumerate(big_snaps_list):
            if snap is not None:
                gap_big[i] = snap["gap_bars"]

    records = []
    for i, date in enumerate(dates):
        base_small = _empty_record(symbol, timeframe, "small", date, source_run_id, run_id, sample_version)
        base_big = _empty_record(symbol, timeframe, "big", date, source_run_id, run_id, sample_version)
        relation = layer_relation(small_snaps[i], big_snaps_list[i])
        small_record = _small_record(
            base_small, small_trace[i], small_snaps[i], births, deaths, i, dates, symbol, timeframe,
            relation, None if gap_small is None else gap_small[i])
        big_record = _big_record(
            base_big, big_snaps_list[i], all_big_waves, small_trace[i], events, i, dates,
            symbol, timeframe, relation, None if gap_big is None else gap_big[i],
            source_run_id, run_id, sample_version, H, L)
        records.extend((small_record, big_record))
    validate_wave_positions(records)
    return records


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
                       sample_version=DEFAULT_SAMPLE_VERSION):
    """Write reproducibility metadata for a Service JSONL run."""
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
    with open(path, "w", encoding="utf-8", newline="\n") as stream:
        dump(metadata, stream, ensure_ascii=False, separators=(",", ":"))
        stream.write("\n")
