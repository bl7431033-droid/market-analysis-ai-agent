"""CLI: python main.py weekly|daily [--date YYYY-MM-DD] [--no-llm]"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, datetime

from market_agent.config import ET, ROOT, load_config


def main() -> int:
    p = argparse.ArgumentParser(description="股票市场分析 AI agent")
    p.add_argument("mode", choices=["weekly", "daily"])
    p.add_argument("--date", help="参考日期 YYYY-MM-DD（默认今天，美东时间）")
    p.add_argument("--no-llm", action="store_true", help="只拉数据层，不调用大模型")
    args = p.parse_args()
    for stream in (sys.stdout, sys.stderr):  # Windows 控制台默认 cp1252，中文会报错
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    (ROOT / "logs").mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(),
                  logging.FileHandler(ROOT / "logs" / f"{args.mode}.log", encoding="utf-8")],
    )
    ref = date.fromisoformat(args.date) if args.date else datetime.now(ET).date()
    cfg = load_config()

    if args.mode == "weekly":
        from market_agent import weekly
        out = weekly.run(cfg, ref, use_llm=not args.no_llm)
    else:
        from market_agent import daily
        out = daily.run(cfg, ref, use_llm=not args.no_llm)
    if out:
        print(f"报告已生成: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
