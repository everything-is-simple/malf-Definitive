# -*- coding: utf-8 -*-
"""E-1 引擎状态快照：JSON 序列化 / 版本捆绑 / 原子写 / manifest。

快照只存引擎折叠态，不存价格；续算时调用方仍按 span 读完整 K 线，所有历史回看走
原代码路径（见 docs/04-设计/15-E1引擎状态快照设计-2026-12-05.md）。
版本任一不符即整只失效，由调用方回退整只回放——快照只影响速度，永不影响读数。
"""
import json
import os

SNAPSHOT_FORMAT = "e1-v1"
MANIFEST_NAME = "snapshot_manifest.json"

# 与 VERSION_METADATA 同源；snapshot_format 是快照结构自身版本，独立于此前的字段合同。
VERSION_KEYS = (
    "core_rule_version",
    "lifespan_rule_version",
    "pivot_detection_rule_version",
    "core_event_ordering_version",
    "price_compare_policy",
    "service_version",
    "schema_version",
)


def current_versions():
    """当前引擎的版本捆绑（含 snapshot_format）。"""
    from malf.service import VERSION_METADATA
    bundle = {key: VERSION_METADATA[key] for key in VERSION_KEYS}
    bundle["snapshot_format"] = SNAPSHOT_FORMAT
    return bundle


def version_mismatches(snapshot, versions=None):
    """返回不相符的版本键列表；空列表 = 可用。"""
    want = versions if versions is not None else current_versions()
    got = snapshot.get("versions") or {}
    return [key for key in want if got.get(key) != want[key]]


def make_snapshot(*, symbol, bar_count, last_bar_dt, small, context, sw, big,
                  bigctx, versions=None):
    """组装快照 dict（纯数据，无对象引用）。"""
    return {
        "snapshot_format": SNAPSHOT_FORMAT,
        "versions": dict(versions if versions is not None else current_versions()),
        "symbol": symbol,
        "bar_count": bar_count,
        "last_bar_dt": last_bar_dt,
        "small": small,
        "context": context,
        "sw": sw,
        "big": big,
        "bigctx": bigctx,
    }


def snapshot_path(directory, symbol):
    return os.path.join(directory, "%s.json" % symbol)


def write_snapshot(directory, snapshot):
    """原子写：临时文件 + os.replace（失败不动旧快照）。"""
    path = snapshot_path(directory, snapshot["symbol"])
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(snapshot, stream, ensure_ascii=False, separators=(",", ":"),
                  sort_keys=True)
        stream.write("\n")
    os.replace(temp, path)
    return path


def read_snapshot(path):
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def load_snapshot(directory, symbol):
    """读取单只快照；缺失或损坏返回 None（调用方按"无快照"回退）。"""
    path = snapshot_path(directory, symbol)
    if not os.path.exists(path):
        return None
    try:
        return read_snapshot(path)
    except (OSError, ValueError):
        return None


def manifest_path(directory):
    return os.path.join(directory, MANIFEST_NAME)


def read_manifest(directory):
    path = manifest_path(directory)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as stream:
        return json.load(stream)


def write_manifest(directory, entries, *, run_id, versions=None):
    """原子写 manifest：版本捆绑 + 每标的 bar_count / last_bar_dt + 生成 run_id。

    entries: {symbol: {bar_count, last_bar_dt}}
    """
    bundle = dict(versions if versions is not None else current_versions())
    payload = {
        "snapshot_format": SNAPSHOT_FORMAT,
        "versions": bundle,
        "run_id": run_id,
        "snapshot_count": len(entries),
        "symbols": entries,
    }
    path = manifest_path(directory)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(payload, stream, ensure_ascii=False, separators=(",", ":"),
                  sort_keys=True)
        stream.write("\n")
    os.replace(temp, path)
    return path
