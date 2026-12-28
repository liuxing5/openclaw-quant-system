# -*- coding: utf-8 -*-
"""大盘驾驶舱接口：一帧聚合 + 板块个股下钻 + 个股详情（60 秒缓存，失败降级明示）。
博主共振明细只进内部版：读取需登录 token，ingest 需环境变量 BLOGGER_INGEST_TOKEN。"""
from fastapi import APIRouter, Header, HTTPException, Request

from ..services import auth, bigmoney, blogger, cockpit, pipeline

router = APIRouter(prefix="/cockpit", tags=["cockpit"])


@router.get("/frame")
def cockpit_frame():
    return cockpit.frame()


@router.get("/bigmoney")
def cockpit_bigmoney():
    """盘中大资金异动实时监测（公开行情口径）+ 龙虎榜对账 + 次日溢价回填。"""
    return bigmoney.payload()


@router.get("/sector/{code}")
def cockpit_sector(code: str):
    return cockpit.sector_stocks(code)


@router.get("/stock/{symbol}")
def cockpit_stock(symbol: str, authorization: str | None = Header(default=None)):
    return cockpit.stock_detail(symbol, blogger_data=_bloggers_for(symbol, authorization))


def _require_user(authorization: str | None) -> None:
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else None
    if not auth.parse_token(token):
        raise HTTPException(status_code=401, detail="博主明细需登录后查看")


def _bloggers_for(symbol: str, authorization: str | None):
    token = authorization[7:] if authorization and authorization.startswith("Bearer ") else None
    if not auth.parse_token(token):
        return None
    return blogger.for_stock(symbol[2:] if len(symbol) == 8 else symbol)


@router.get("/pipeline")
def cockpit_pipeline(authorization: str | None = Header(default=None)):
    """串联融合流水线：雷达→环境定仓→共振校验→回填裁判+DSR。含观察池，需登录。"""
    _require_user(authorization)
    return pipeline.pipeline()


@router.post("/pipeline/trial")
async def cockpit_pipeline_trial(request: Request,
                                 authorization: str | None = Header(default=None)):
    """登记一次策略试错（新变体/参数组），DSR 门槛随之抬高。"""
    _require_user(authorization)
    payload = await request.json()
    name = str((payload or {}).get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="name 必填：这次试了什么")
    return pipeline.register_trial(name, str((payload or {}).get("note") or ""))


@router.get("/bloggers")
def cockpit_bloggers(authorization: str | None = Header(default=None)):
    _require_user(authorization)
    return blogger.resonance()


@router.post("/bloggers/ingest")
async def cockpit_bloggers_ingest(request: Request,
                                  x_ingest_token: str | None = Header(default=None)):
    if not blogger.ingest_configured():
        raise HTTPException(status_code=503, detail="服务端未配置 BLOGGER_INGEST_TOKEN")
    if not blogger.ingest_token_ok(x_ingest_token):
        raise HTTPException(status_code=403, detail="ingest token 不正确")
    payload = await request.json()
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="payload 须为 JSON 对象")
    return blogger.ingest(payload)
