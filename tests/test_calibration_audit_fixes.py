# -*- coding: utf-8 -*-
"""2026-12-25 开源调研/校准审计落地修复的单元测试（纯函数，不依赖 DB）。

运行：python tests/test_calibration_audit_fixes.py
覆盖：
1. 成交量单位统一（东财手→股、新浪股原样、异常不猜）
2. live 实时判定（盘前昨收不算实时）
3. 公开 history 暴露 n_d1/n_d2/n_d3 与口径说明
4. 校准样本落库 SQL 含合格池全量 + D 级抽样（源码断言）
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "webapp", "backend"))

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def test_volume_shares():
    print("\n[1] 成交量单位统一 _volume_shares")
    # quotes 模块 import 会连 DB 环境，改为源码级提取纯函数执行，避免副作用
    src = open(os.path.join(ROOT, "core/market_data/quotes.py"), encoding="utf-8").read()
    start = src.index("def _volume_shares")
    end = src.index("\ndef ", start + 10)
    ns = {}
    import pandas as pd

    ns["pd"] = pd
    exec(src[start:end], ns)  # noqa: S102 测试内提取纯函数
    f = ns["_volume_shares"]
    # 东财：33470 手，成交额 5,044,425,977，价 1516.44 → 股
    check("东财手→股", f(33470, 5044425977, 1516.44) == 3347000, f(33470, 5044425977, 1516.44))
    # 新浪：3347004 股原样
    check("新浪股原样", f(3347004, 5044425977, 1516.44) == 3347004)
    check("零量原样", f(0, 0, 10) == 0)
    check("缺失返回None", f(None, 100, 10) is None)
    check("无成交额不猜(按股)", f(12345, None, 10) == 12345)


def test_live_available():
    print("\n[2] live 实时判定")
    from app.services import live_market, live_snapshot

    today_bj = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    orig = live_snapshot.get_snapshot
    try:
        live_snapshot.get_snapshot = lambda: {"count": 5213, "quote_date": "2020-01-01"}
        check("昨收快照不算实时", live_market.available() is False)
        live_snapshot.get_snapshot = lambda: {"count": 5213, "quote_date": today_bj}
        check("今日行情算实时", live_market.available() is True)
        live_snapshot.get_snapshot = lambda: {"count": 100, "quote_date": today_bj}
        check("快照不足不算实时", live_market.available() is False)
    finally:
        live_snapshot.get_snapshot = orig


def test_public_history():
    print("\n[3] 公开 history 样本量与口径")
    from app.routers import public as pub

    orig = pub.radar_svc.radar_history
    try:
        pub.radar_svc.radar_history = lambda days=10: {
            "items": [{"trade_date": "2026-12-24", "avg_d1": 0.01, "n_d1": 10,
                       "n_d2": 9, "n_d3": 8, "ts_code": "600519.SH"}]
        }
        out = pub._history()
        item = out["items"][0]
        check("暴露 n_d1/n_d2/n_d3", (item["n_d1"], item["n_d2"], item["n_d3"]) == (10, 9, 8))
        check("不泄露个股", "ts_code" not in item)
        check("带口径说明", "0.25%" in out["methodology"] and "T+1" in out["methodology"])
    finally:
        pub.radar_svc.radar_history = orig


def test_calibration_sql():
    print("\n[4] 校准样本落库（源码断言）")
    src = open(os.path.join(ROOT, "webapp/backend/app/services/radar.py"), encoding="utf-8").read()
    check("合格池全量", "total_score >= 55" in src)
    check("D级抽样150", "grade = 'D' AND srn <= 150" in src)
    check("确定性抽样 md5", "md5(r.ts_code" in src)
    check("规则版本常量", "SCORE_RULE_VERSION" in src)
    schema = open(os.path.join(ROOT, "webapp/backend/app/db_schema.py"), encoding="utf-8").read()
    check("校准表建表", "app_radar_calibration_samples" in schema)
    quotes = open(os.path.join(ROOT, "core/market_data/quotes.py"), encoding="utf-8").read()
    check("302/303 代码段", "'302', '303'" in quotes)


if __name__ == "__main__":
    test_volume_shares()
    test_live_available()
    test_public_history()
    test_calibration_sql()
    print(f"\n结果: PASS={PASS} FAIL={FAIL}")
    sys.exit(1 if FAIL else 0)
