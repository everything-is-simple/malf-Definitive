# -*- coding: utf-8 -*-
"""IN-4 每日更新边界：输入指纹 + 三道闸。

关联：TODO §三·补-2 IN-4；TASK-LOG T-101。
不改引擎、不改 61 键、不改任何 *_version —— 只做"这次输入能不能接在上一轮后面"的判定。

三道闸
------
闸一 **历史段被改**（复权口径变更 / 数据修订）：该 symbol 中 date <= 上轮末根 的全部字节
     算 SHA256，与上轮指纹比。纯追加不改哈希，改一个字就变。
闸二 **数据倒退**：本轮该 symbol 末根早于上轮末根（数据源回滚 / 用了旧快照）。
闸三 **未来日期**：本轮出现晚于今天（或晚于给定上限）的根。

每只存两把哈希（2026-12-05 修订，T-102）
------------------------------------------
- hist_sha256：date <= 本次运行的上轮末根（闸一直接比的那一段）；
- full_sha256：该 symbol 本轮输入的全部行 = 引擎这次处理到的位置。
增量成功后引擎已处理到本轮末根，但只存 hist 的话，下一天的上轮末根前移一根，
hist 必然不同 → 会把"纯追加"误判成"历史段被改"（T-101 只测了单轮，未暴露；E-5 的
两轮端到端测试撞出）。故下次比对时，当前 hist 等于上轮的 hist（同一上轮重跑）
或等于上轮的 full（接着上轮往后）都算未变；两者都不等才是被改。
指纹只在增量成功后推进；失败 / 被拦 / --manifest-only 不推进（--manifest-only 原样落 hist）。
已知限制：重发"更早一轮"的增量（上轮末根早于指纹记录的两个位置）会被拦，
属罕见运维场景，用 --rebuild-fingerprint 重置或 --no-boundary 跳过。

为什么不能只比末根（2026-12-05 实测）
------------------------------------
后复权锚在上市首根，末根被累积因子放大：600519.SH 首根 2001-08-27 C=35.55 →
末根 2026-11-27 C=12567.11（353 倍）；600000.SH 27.75 → 183.48（6.6 倍）。
分红送股重算会改写"分红日之后"的行，末根也会变；但历史段被单独修正时末根可能不变。
⇒ 只比末根两头都会漏，必须比历史段。

判据选型（比过的三条路）
------------------------
- 抽样首/中/末三根：快，但漏改中间段，且无法定位到标的；
- 全库单哈希：能抓到任何变化，但无法区分"纯追加"与"历史被改"，也无法定位标的；
- **按 symbol 历史段哈希**（本实现）：能区分纯追加、能定位标的，成本 = 读一遍历史段
  （4.4GB，约 15–25 秒），相对每日 12 分钟可忽略。

用法
----
    from input_fingerprint import compute_into, compare, load, save, guard
    fp = compute_into(scan_result, spans, prev_index)   # 复用 scan_input 那一遍扫描
    report = guard(load(path), fp, prev_index)
    if not report["ok"]: 打印 report["message"]; raise SystemExit(2)
    save(path, fp)
"""
import json
import os

FINGERPRINT_VERSION = "input-fp-v1"
DEFAULT_NAME = "input_fingerprint.json"


def default_path(root):
    return os.path.join(root, "data", "state", DEFAULT_NAME)


def load(path):
    """读指纹；缺失或版本不符返回 None（视为首跑，不校验）。"""
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
    except (ValueError, OSError):
        return None
    if not isinstance(data, dict) or data.get("format") != FINGERPRINT_VERSION:
        return None
    if not isinstance(data.get("symbols"), dict):
        return None
    return data


def save(path, fingerprint, run_id=None, processed=True):
    """原子写。目录不存在就建。

    processed：本次运行引擎是否处理到了本轮末根。True 存 full（增量成功后的正常情形）；
    False（--manifest-only，没跑引擎）把 full 压成 hist——引擎没处理过的新根不算"已处理"。
    """
    symbols = fingerprint["symbols"] if processed else {
        symbol: dict(entry, full_sha256=entry.get("hist_sha256"),
                     full_rows=entry.get("hist_rows"),
                     full_last_bar_dt=entry.get("prev_last_bar_dt"))
        for symbol, entry in fingerprint["symbols"].items()}
    payload = dict(format=FINGERPRINT_VERSION, run_id=run_id,
                   symbol_count=len(symbols), symbols=symbols)
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8", newline="\n") as stream:
        json.dump(payload, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    os.replace(temp, path)
    return payload


def compare(old, new, prev_index):
    """比对上轮与本轮指纹。old 为 None 时表示首跑。

    返回 dict(ok, changed, vanished, appeared, first_run, detail)
    - changed  : 历史段哈希变了（复权/修订）→ 闸一
    - vanished : 上轮有、本轮 CSV 里整只消失（不是退市，退市仍留在 CSV）
    - appeared : 本轮新出现且上轮 index 里没有 → 新股，正常
    """
    symbols_new = new["symbols"]
    if old is None:
        return dict(ok=True, first_run=True, changed=[], vanished=[], appeared=[],
                    detail="首跑：生成指纹基线，本次不做历史段校验")
    symbols_old = old["symbols"]
    changed, vanished, appeared = [], [], []
    for symbol, entry in symbols_old.items():
        current = symbols_new.get(symbol)
        if current is None:
            vanished.append(symbol)
            continue
        now = current.get("hist_sha256")
        # 同一上轮重跑（== 上轮 hist）或接着上轮往后（== 上轮 full）都算历史段未变
        if now == entry.get("hist_sha256"):
            continue
        if entry.get("full_sha256") and now == entry.get("full_sha256"):
            continue
        changed.append(symbol)
    for symbol in symbols_new:
        if symbol not in symbols_old and symbol not in prev_index:
            appeared.append(symbol)
    return dict(ok=not changed and not vanished, first_run=False,
                changed=sorted(changed), vanished=sorted(vanished),
                appeared=sorted(appeared), detail="")


def guard(old, new, prev_index, today=None, symbols_limit=10):
    """三道闸统一入口。返回 dict(ok, blocked_by, report, message)。

    today: 'YYYY-MM-DD'，闸三的上限；None 表示不查未来日期。
    """
    base = compare(old, new, prev_index)
    report = dict(base)
    report["regressed"] = sorted(new.get("regressed") or [])
    report["future"] = sorted(new.get("future") or [])

    blocks = []
    if report["changed"]:
        blocks.append("历史段被改（复权口径变更或数据修订）")
    if report["vanished"]:
        blocks.append("标的在本轮输入里整只消失")
    if report["regressed"]:
        blocks.append("数据倒退（本轮末根早于上轮末根）")
    if report["future"]:
        blocks.append("出现未来日期")

    report["ok"] = not blocks
    report["blocked_by"] = blocks
    if report["ok"]:
        report["message"] = report["detail"] or "输入边界校验通过"
        return report

    lines = ["输入边界校验未通过：", ""]
    for item in blocks:
        lines.append("  - %s" % item)
    lines.append("")
    for key, label in (("changed", "历史段被改"),
                       ("vanished", "整只消失"),
                       ("regressed", "数据倒退"),
                       ("future", "未来日期")):
        items = report[key]
        if not items:
            continue
        shown = items[:symbols_limit]
        more = "" if len(items) <= symbols_limit else " …共 %d 只" % len(items)
        lines.append("%s（%d 只）：%s%s" % (label, len(items), ", ".join(shown), more))
    lines.append("")
    lines.append("读数会混入两套复权口径，增量已中止，未写任何产物。")
    lines.append("确认后重跑全量（约 85 分钟）：")
    lines.append("  python lab/build_service_history.py <bars.csv> data/processed/<新run> "
                 "--source-run-id <源> --run-id <新id> --workers 4 --snapshots data/state/snapshots")
    lines.append("全量完成后用新指纹覆盖：--rebuild-fingerprint")
    report["message"] = "\n".join(lines)
    return report


def summary_line(report):
    """一行摘要，写进 manifest 与终端。"""
    if report.get("first_run"):
        return "首跑：指纹基线已生成（%s）" % report.get("detail", "")
    if report["ok"]:
        return "边界校验通过：历史段未变，新股 %d 只" % len(report.get("appeared") or [])
    return "边界校验未通过：%s" % "；".join(report["blocked_by"])
