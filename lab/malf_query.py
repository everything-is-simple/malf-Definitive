#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MALF 按需查询报告

用法：
  python lab/malf_query.py --symbols 000001,600519
  python lab/malf_query.py --symbols 平安银行,贵州茅台
  python lab/malf_query.py --industry 银行
  python lab/malf_query.py --industry 医药生物,电子
  python lab/malf_query.py --index 种植业
  python lab/malf_query.py --index 881101.TI,881102.TI
  python lab/malf_query.py --symbols 000001 --industry 银行 --index 银行
  python lab/malf_query.py --industry 银行 --date 2026-11-30
  python lab/malf_query.py --industry 银行 --out reports/query_银行.md

输出默认写入 reports/YYYY/MM/WXX/YYYY-MM-DD/05_按需_<标签>.md。
--out 指定则额外写该路径（stdout 加 --print）。
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "lab"))

from malf_report_builder import (
    available_state_dates, load_state, report_dir,
    render_on_demand,
)


def main():
    parser = argparse.ArgumentParser(description="MALF 按需查询报告")
    parser.add_argument("--date",     default=None, help="日期 YYYY-MM-DD（默认最新）")
    parser.add_argument("--symbols",  default=None, help="股票代码或名称，逗号分隔")
    parser.add_argument("--industry", default=None, help="申万一级行业名子串，逗号分隔")
    parser.add_argument("--index",    default=None, help="同花顺行业指数代码或名称子串，逗号分隔")
    parser.add_argument("--out",      default=None, help="额外写入的文件路径")
    parser.add_argument("--print",    action="store_true", help="同时输出到 stdout")
    args = parser.parse_args()

    if not any([args.symbols, args.industry, args.index]):
        parser.error("至少指定一个：--symbols / --industry / --index")

    dates = available_state_dates()
    if not dates:
        sys.exit("找不到任何 state_*.csv")
    date_str = args.date or dates[-1]
    if date_str not in dates:
        sys.exit(f"state_{date_str}.csv 不存在")

    rows = load_state(date_str)
    from malf_report_builder import load_dead_pool_freq
    pool_freq = load_dead_pool_freq(date_str)

    symbols       = [s.strip() for s in args.symbols.split(",")]  if args.symbols  else None
    industry_names= [s.strip() for s in args.industry.split(",")]  if args.industry else None
    index_tokens  = [s.strip() for s in args.index.split(",")]     if args.index    else None

    text = render_on_demand(date_str, rows,
                            symbols=symbols,
                            industry_names=industry_names,
                            index_tokens=index_tokens,
                            pool_freq=pool_freq)

    # 写入报告目录
    rdir = report_dir(date_str)
    # 生成标签
    parts = []
    if symbols:
        parts.append("个股_" + "_".join(symbols[:3]))
    if industry_names:
        parts.append("行业_" + "_".join(industry_names[:2]))
    if index_tokens:
        parts.append("指数_" + "_".join(index_tokens[:2]))
    label = "_".join(parts)[:60]
    out_default = rdir / f"05_按需_{label}.md"
    out_default.write_text(text, encoding="utf-8")
    print(f"-> {out_default}")

    if args.out:
        p = Path(args.out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        print(f"-> {p}")

    if args.print or (not args.out):
        print(text, end="")


if __name__ == "__main__":
    main()
