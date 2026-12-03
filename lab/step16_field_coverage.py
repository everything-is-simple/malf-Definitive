#!/usr/bin/env python3
"""Step 16（2026-12-02）：57 键 → 测试覆盖映射。

区分三档（字段"出现过"不等于"语义被覆盖"）：
  value    —— 在 assert* 调用里被断言取值 / null / 类型
  reject   —— 只在 assertRaises 的脏记录里出现（校验器拒绝）
  none     —— 完全没出现
用法：python lab/step16_field_coverage.py [out.md]
"""
import ast
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from malf.service import WAVE_POSITION_KEYS, CANDIDATE_PREFIXES  # noqa: E402

TESTS = sorted((ROOT / "tests").glob("test_*.py"))


def expand(key):
    """候选八字段的展开名；其它键原样。"""
    out = {key}
    if key == "candidate_count":
        return out
    if key.startswith(("up_candidate_", "down_candidate_")):
        out.add(key.replace("up_candidate_", "CANDIDATE_").replace("down_candidate_", "CANDIDATE_"))
        out.add(key.split("_")[1] + "_candidate_")  # 拼接式引用："up" + "_candidate_guard_pivot_id"
    return out


def main():
    cov = {k: {"value": set(), "reject": set(), "build": set()} for k in WAVE_POSITION_KEYS}
    for path in TESTS:
        src = io.open(path, encoding="utf-8").read()
        tree = ast.parse(src)
        for cls in [n for n in tree.body if isinstance(n, ast.ClassDef)]:
            for fn in [n for n in cls.body if isinstance(n, ast.FunctionDef)]:
                name = "%s.%s" % (cls.name, fn.name)
                # 把 assert* 调用、assertRaises 块、其它语句分开扫
                asserted, raised, other = [], [], []
                for node in ast.walk(fn):
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                        if node.func.attr.startswith("assert"):
                            if node.func.attr == "assertRaises":
                                raised.append(ast.get_source_segment(src, node) or "")
                            else:
                                asserted.append(ast.get_source_segment(src, node) or "")
                seg_all = ast.get_source_segment(src, fn) or ""
                for key in WAVE_POSITION_KEYS:
                    for token in expand(key):
                        if ('"%s"' % token) in seg_all or ('key="%s"' % token) in seg_all \
                                or ("'%s'" % token) in seg_all:
                            hit_r = any(('"%s"' % token) in s for s in raised)
                            hit_a = any(('"%s"' % token) in s for s in asserted)
                            if hit_a:
                                cov[key]["value"].add(name)
                            elif hit_r:
                                cov[key]["reject"].add(name)
                            else:
                                cov[key]["build"].add(name)
    rows = []
    tally = {"value": 0, "reject": 0, "build": 0, "none": 0}
    for i, key in enumerate(WAVE_POSITION_KEYS, 1):
        c = cov[key]
        if c["value"]:
            tier = "value"
        elif c["reject"]:
            tier = "reject"
        elif c["build"]:
            tier = "build"
        else:
            tier = "none"
        tally[tier] += 1
        tests = sorted(c["value"] or c["reject"] or c["build"])
        rows.append((i, key, tier, len(tests),
                     "; ".join(t.split(".", 1)[1] for t in tests[:4]) + (" …" if len(tests) > 4 else "")))
    lines = ["| # | 键 | 档 | 测试数 | 测试 |", "|---|---|---|---|---|"]
    lines += ["| %d | `%s` | %s | %d | %s |" % r for r in rows]
    lines.insert(0, "| 档 | 键数 |\n|---|---|\n| value 断言取值 | %d |\n| reject 只作脏值 | %d |\n| build 只被构造未断言 | %d |\n| none 完全没出现 | %d |\n"
                % (tally["value"], tally["reject"], tally["build"], tally["none"]))
    text = "\n".join(lines) + "\n"
    print(text)
    if len(sys.argv) > 1:
        io.open(sys.argv[1], "w", encoding="utf-8", newline="\n").write(text)


if __name__ == "__main__":
    main()
