# -*- coding: utf-8 -*-
"""短线爆发雷达（1~3 日强势股雷达）API。

    GET  /radar/home                 作战面板：市场环境 + 统计 + 当日观察池
    GET  /radar/candidates           候选榜单（可过滤评级/分数/模型）
    GET  /radar/candidate/{ts_code}  个股分析卡（六维 + 策略证据 + 观察价 + 跟踪）
    GET  /radar/history              每日扫描记录与观察池事后表现
    GET  /radar/strategies           策略池（32 个旧策略 → 21 有效 + 11 不参与）
    POST /radar/scan                 手动触发扫描（date / stage）
    GET  /radar/backtests            历史回测列表
    POST /radar/backtests/run        运行回测（A 单策略 / B 组合 / C 分数分层）
    GET  /radar/backtests/{id}       回测详情
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from ..services import radar as svc
from ..services import radar_backtest as bt

router = APIRouter(prefix="/radar", tags=["radar"])


@router.get("/home")
def home(
    date: str | None = Query(None, description="交易日 YYYY-MM-DD，默认最新快照日"),
    stage: str = Query("auto", description="auto（盘中优先今日）/ pre / confirm / final"),
):
    return svc.radar_home(date, stage)


@router.get("/candidates")
def candidates(
    date: str | None = Query(None),
    stage: str = Query("final"),
    grade: str | None = Query(None),
    min_score: float = Query(0, ge=0, le=100),
    model: str | None = Query(None),
    limit: int = Query(50, ge=1, le=100),
):
    return svc.radar_candidates(date, stage, grade, min_score, model, limit)


@router.get("/candidate/{ts_code}")
def candidate(
    ts_code: str,
    date: str | None = Query(None),
    stage: str = Query("final", description="pre / confirm / final"),
):
    data = svc.radar_candidate(ts_code, date, stage)
    if not data:
        raise HTTPException(status_code=404, detail="该股不在雷达候选池中")
    return data


@router.get("/history")
def history(days: int = Query(30, ge=1, le=120), stage: str = Query("final")):
    return svc.radar_history(days, stage)


@router.get("/strategies")
def strategies():
    return svc.radar_strategies()


@router.post("/scan")
def scan(payload: dict | None = None):
    payload = payload or {}
    date = payload.get("date")
    stage = payload.get("stage") or "final"
    if stage not in ("pre", "confirm", "final"):
        raise HTTPException(status_code=400, detail="stage 仅支持 pre / confirm / final")
    try:
        res = svc.run_scan(date, stage, persist=True, refresh_snapshot=bool(payload.get("refresh", False)))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    # 扫描后顺带回填最近候选的次日表现
    fwd = svc.update_forward()
    return {
        "trade_date": res["trade_date"],
        "stage": res["stage"],
        "data_source": res.get("data_source"),
        "data_time": res["data_time"],
        "elapsed_ms": res["elapsed_ms"],
        "market": res["market"],
        "stats": res["stats"],
        "watch": res["watch"],
        "forward_updated": fwd.get("updated", 0),
    }


@router.get("/backtests")
def backtests(limit: int = Query(10, ge=1, le=50)):
    return bt.list_backtests(limit)


@router.post("/backtests/run")
def run_backtest(payload: dict | None = None):
    payload = payload or {}
    try:
        return bt.run_backtest(
            d_start=payload.get("start") or payload.get("d_start"),
            d_end=payload.get("end") or payload.get("d_end"),
            cost=float(payload.get("cost", bt.DEFAULT_COST)),
            persist=True,
            force=bool(payload.get("force", False)),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/backtests/{bt_id}")
def backtest_detail(bt_id: str):
    data = bt.get_backtest(bt_id)
    if not data:
        raise HTTPException(status_code=404, detail="回测记录不存在")
    return data
