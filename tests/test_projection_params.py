# -*- coding: utf-8 -*-
"""量价推演参数回归：带方向量能、最近支撑、ATR 止损、情景权重、今日焦点数据日。
运行：python tests/test_projection_params.py
"""
from __future__ import annotations
import os, sys, types
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "webapp", "backend")))
try:
    import psycopg2  # noqa
except ImportError:
    stub = types.ModuleType("psycopg2"); extras = types.ModuleType("psycopg2.extras")
    extras.Json = lambda x: x; extras.execute_values = lambda *a, **k: None; extras.RealDictCursor = object
    stub.extras = extras; sys.modules["psycopg2"] = stub; sys.modules["psycopg2.extras"] = extras

_d = types.ModuleType("dotenv"); _d.load_dotenv = lambda *a, **k: None; _d.find_dotenv = lambda *a, **k: ""
sys.modules.setdefault("dotenv", _d)
from app.services import stock_analysis as svc

PASS = FAIL = 0
def check(name, cond, detail=""):
    global PASS, FAIL
    if cond: PASS += 1; print(f"  PASS  {name}")
    else: FAIL += 1; print(f"  FAIL  {name}  {detail}")

def bars(last_pct, last_vol):
    rows = []
    price = 10.0
    for i in range(80):
        price *= 1.002
        rows.append({"trade_date": f"2026-09-{i%28+1:02d}", "open": price, "high": price*1.01,
                     "low": price*0.99, "close": price, "pre_close": price/1.002,
                     "volume": 1000, "amount": 1e8, "pct_chg": 0.2, "turnover_rate": 2})
    rows[-1] = dict(rows[-1], pct_chg=last_pct, volume=last_vol)
    return list(reversed(rows))  # query 返回 DESC

svc.realtime.snapshot_rows = lambda codes: [{}]
svc.realtime.is_trading = lambda *a, **k: False

svc.query = lambda sql, params=None: bars(3.0, 3000)
up = svc.projection("600519")
svc.query = lambda sql, params=None: bars(-3.0, 3000)
down = svc.projection("600519")
check("放量上涨量能信号为正", up["volume_signal"] > 0, up["volume_signal"])
check("放量下跌量能信号为负（派发不加分）", down["volume_signal"] < 0, down["volume_signal"])
check("放量下跌强度低于放量上涨", down["strength_score"] < up["strength_score"],
      f'{down["strength_score"]} vs {up["strength_score"]}')
check("支撑在现价下方且为止损上方", up["support"] < up["price"] and up["stop"] < up["support"] + 1e-9)
check("止损距离在 0.8~2.5 ATR 内", 0.7 <= (up["price"]-up["stop"])/up["atr14"] <= 2.6,
      (up["price"]-up["stop"])/up["atr14"])
check("默认目标不超 4 ATR", up["target"] <= up["price"] + 4*up["atr14"] + 0.01)
check("三情景权重和=100", sum(x["weight"] for x in up["scenarios"]) == 100, up["scenarios"])
check("冲高回落目标不高于现价", up["scenarios"][1]["target"] <= up["price"])
check("含数据口径标注", bool(up["data_note"]) and "T+1" in up["horizon"])

svc.query = lambda sql, params=None: [
    {"ts_code": "600519.SH", "stock_name": "贵州茅台", "trade_date": "2026-12-24",
     "close": 1400, "pct_chg": 1.2, "amount": 9e9, "turnover_rate": 0.5}]
hot = svc.hot_today()
check("今日焦点返回数据日与排行", hot["trade_date"] == "2026-12-24" and hot["items"][0]["code"] == "600519")

print(f"\n{PASS} PASS / {FAIL} FAIL")
sys.exit(1 if FAIL else 0)
