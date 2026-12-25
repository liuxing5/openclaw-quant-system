# -*- coding: utf-8 -*-
"""大盘驾驶舱接口：一帧聚合 + 板块个股下钻 + 个股详情（60 秒缓存，失败降级明示）。"""
from fastapi import APIRouter

from ..services import cockpit

router = APIRouter(prefix="/cockpit", tags=["cockpit"])


@router.get("/frame")
def cockpit_frame():
    return cockpit.frame()


@router.get("/sector/{code}")
def cockpit_sector(code: str):
    return cockpit.sector_stocks(code)


@router.get("/stock/{symbol}")
def cockpit_stock(symbol: str):
    return cockpit.stock_detail(symbol)
