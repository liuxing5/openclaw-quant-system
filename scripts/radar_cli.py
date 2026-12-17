# -*- coding: utf-8 -*-
"""短线爆发雷达命令行入口（每日定时任务 / 手动补数 / 回测）。

用法：
    python scripts/radar_cli.py scan                 # 扫描最新交易日并落库
    python scripts/radar_cli.py scan --date 2026-12-15
    python scripts/radar_cli.py backfill --days 10   # 回填最近 N 个交易日快照
    python scripts/radar_cli.py forward              # 回填候选股 T+1~T+3 真实表现
    python scripts/radar_cli.py backtest             # 默认最近 20 个交易日回测
    python scripts/radar_cli.py backtest --start 2026-11-01 --end 2026-12-11 --cost 0.0025
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, timedelta

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "webapp", "backend"))


def _print(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_scan(args) -> int:
    from app.services import radar

    try:
        res = radar.run_scan(args.date, args.stage, persist=True, refresh_snapshot=bool(getattr(args, "refresh", False)))
    except ValueError as exc:
        if "非交易日" in str(exc):
            _print({"skipped": str(exc), "stage": args.stage})
            return 0
        raise
    fwd = radar.update_forward()
    _print({
        "trade_date": res["trade_date"],
        "stage": res["stage"],
        "data_source": res.get("data_source"),
        "data_time": res["data_time"],
        "elapsed_ms": res["elapsed_ms"],
        "market": {
            "state": res["market"]["state"],
            "score": res["market"]["score"],
            "risk_level": res["market"]["risk_level"],
            "position_advice": res["market"]["position_advice"],
        },
        "stats": res["stats"],
        "watch": [
            {
                "rank": w["rank"], "ts_code": w["ts_code"], "name": w["name"],
                "score": w["score"], "grade": w["grade"], "model": w["model"],
                "close": w["close"], "pct_chg": w["pct_chg"],
                "watch_price": w["watch_price"], "obs_low": w["obs_low"], "obs_high": w["obs_high"],
                "invalidation": w["invalidation"], "tags": w["tags"],
            }
            for w in res["watch"]
        ],
        "forward_updated": fwd.get("updated", 0),
    })
    return 0


def cmd_backfill(args) -> int:
    from app.db import query
    from app.services import radar

    rows = query(
        "SELECT trade_date FROM trade_calendar WHERE trade_date <= (SELECT MAX(trade_date) FROM daily_quotes) "
        "ORDER BY trade_date DESC LIMIT %s",
        (args.days,),
    )
    days = sorted(r["trade_date"] for r in rows)
    out = []
    for d in days:
        t0 = time.time()
        res = radar.run_scan(d, "final", persist=True)
        out.append({
            "trade_date": d.isoformat(),
            "market_state": res["market"]["state"],
            "watch_cnt": res["stats"]["watch_cnt"],
            "elapsed_s": round(time.time() - t0, 1),
        })
        print(f"[backfill] {d} {res['market']['state']} watch={res['stats']['watch_cnt']} {out[-1]['elapsed_s']}s", flush=True)
    fwd = radar.update_forward()
    _print({"days": out, "forward": fwd})
    return 0


def cmd_forward(args) -> int:
    from app.services import radar

    _print(radar.update_forward(days=args.days))
    return 0


def cmd_backtest(args) -> int:
    from app.services import radar_backtest as bt

    res = bt.run_backtest(args.start, args.end, cost=args.cost, persist=True, force=args.force)
    _print({
        "id": res.get("id"),
        "run_key": res["run_key"],
        "d_start": res["d_start"],
        "d_end": res["d_end"],
        "d_data_end": res["d_data_end"],
        "elapsed_ms": res["elapsed_ms"],
        "summary": res["summary"],
        "tests": res["tests"],
    })
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="短线爆发雷达 CLI")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="扫描指定交易日（默认最新；pre/confirm 默认北京时间当日）并落库")
    s.add_argument("--date", default=None)
    s.add_argument("--stage", default="final", choices=["pre", "confirm", "final"])
    s.add_argument("--refresh", action="store_true", help="盘中阶段强制重新抓取实时快照（默认复用已落库快照）")
    s.set_defaults(fn=cmd_scan)

    b = sub.add_parser("backfill", help="回填最近 N 个交易日快照")
    b.add_argument("--days", type=int, default=10)
    b.set_defaults(fn=cmd_backfill)

    f = sub.add_parser("forward", help="回填候选股 T+1~T+3 真实表现")
    f.add_argument("--days", type=int, default=15)
    f.set_defaults(fn=cmd_forward)

    t = sub.add_parser("backtest", help="运行历史回测（A/B/C）")
    t.add_argument("--start", default=None)
    t.add_argument("--end", default=None)
    t.add_argument("--cost", type=float, default=0.0025)
    t.add_argument("--force", action="store_true")
    t.set_defaults(fn=cmd_backtest)

    args = p.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
