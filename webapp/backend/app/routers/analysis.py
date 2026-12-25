# -*- coding: utf-8 -*-
"""个股分析增强接口：AI 量价推演。"""
from fastapi import APIRouter, HTTPException

from ..db import query
from ..services import ai_research
from ..services import llm_consult
from ..services import minute
from ..services import strategy_skills
from ..services import stock_analysis as svc
from ..services import technical

router = APIRouter(tags=["analysis"])


@router.get("/stock-analysis/hot-today")
def hot_today():
    """今日市场焦点：最新交易日成交额排行，含数据日与是否今日标注。"""
    return svc.hot_today()


@router.get("/stock-analysis/{code}/multi-level")
def multi_level(code: str):
    ts_code = svc._norm(code)
    data = minute.multi_level(ts_code)
    if not data.get("daily") and not data.get("m30"):
        raise HTTPException(status_code=404, detail="该标的分钟/日线数据不足")
    return data


@router.get("/ai/skills")
def list_ai_skills():
    return {"items": strategy_skills.load_skills()}


@router.get("/ai/skills/{name}")
def get_ai_skill(name: str):
    for skill in strategy_skills.load_skills():
        if skill["name"] == name:
            return skill
    raise HTTPException(status_code=404, detail="策略技能不存在")


@router.get("/ai/llm-status")
def llm_status():
    """多模型会诊配置状态（只报是否配置/模型/今日用量，绝不回显 Key）。"""
    return llm_consult.provider_status()


@router.get("/stock-analysis/{code}/research")
def multi_agent_research(code: str, llm: int = 0):
    """规则会诊（默认）+ 融合解读/证据链/事后归因；llm=1 时并行多模型交叉会诊。

    多模型只作交叉验证不改分；未配置 Key 或调用失败时在 multi_model 里
    明示降级原因，规则结论照常返回。
    """
    data = ai_research.research(code, include_llm=bool(llm))
    if not data:
        raise HTTPException(status_code=404, detail="该标的日线数据不足，无法会诊")
    return data


@router.get("/stock-analysis/{code}/technical")
def technical_detail(code: str):
    ts_code = svc._norm(code)
    rows = query(
        "SELECT trade_date, high, low, close FROM daily_quotes WHERE ts_code = %s "
        "ORDER BY trade_date DESC LIMIT 260",
        (ts_code,),
    )
    if not rows or len(rows) < 26:
        raise HTTPException(status_code=404, detail="该标的日线数据不足")
    rows = list(reversed(rows))
    highs = [float(r["high"]) for r in rows if r.get("high") is not None]
    lows = [float(r["low"]) for r in rows if r.get("low") is not None]
    closes = [float(r["close"]) for r in rows if r.get("close") is not None]
    return {
        "ts_code": ts_code,
        "trade_date": str(rows[-1]["trade_date"]),
        "bars": len(closes),
        "macd": technical.macd(closes),
        "chan": technical.chan(highs, lows, closes),
    }


@router.post("/stock-analysis/{code}/projection")
def projection(code: str, payload: dict | None = None):
    target = (payload or {}).get("target")
    try:
        data = svc.projection(code, target)
    except ValueError:
        raise HTTPException(status_code=400, detail="target 必须是数字") from None
    if not data:
        raise HTTPException(status_code=404, detail="该标的日线数据不足，无法推演")
    return data
