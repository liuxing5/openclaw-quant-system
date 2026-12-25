# -*- coding: utf-8 -*-
"""大盘驾驶舱接口：GET /cockpit/frame 一帧聚合（60 秒缓存，失败降级明示）。"""
from fastapi import APIRouter

from ..services import cockpit

router = APIRouter(prefix="/cockpit", tags=["cockpit"])


@router.get("/frame")
def cockpit_frame():
    return cockpit.frame()
