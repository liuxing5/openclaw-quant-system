# -*- coding: utf-8 -*-
"""FastAPI 入口：统一挂载 /api/v1/*，并可直接托管构建后的 React 前端。

启动：
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --app-dir webapp/backend

前端两种访问方式：
    * 开发：cd webapp/frontend && npm run dev  →  http://127.0.0.1:5173/dashboard
    * 生产：npm run build 后，本服务直接托管 dist  →  http://127.0.0.1:8000/dashboard
"""
import math
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.routing import APIRouter

from .db import shutdown
from .db_schema import init_schema
from .routers import (
    admin,
    analysis,
    analytics,
    anomaly,
    auth,
    cockpit,
    content,
    dashboard,
    feedback,
    finance,
    market,
    portfolio,
    public,
    radar,
    realtime,
    recommend,
    review,
    simulation,
    strategy,
    system,
)
from .services import auth as _auth_svc
from .warmup import start_warmup, stop_warmup

# webapp/frontend/dist（app/main.py -> app -> backend -> webapp）
DIST_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"

def _finite_json(value):
    """把 pandas/numpy 产生的 NaN/Infinity 转成 null，避免接口 500。"""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {k: _finite_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite_json(v) for v in value]
    return value


class SafeJSONResponse(JSONResponse):
    def render(self, content) -> bytes:
        return super().render(_finite_json(content))


app = FastAPI(
    title="投研平台",
    description="本地 PostgreSQL 数据底座驱动的股票投研看板",
    version="1.0.0",
    default_response_class=SafeJSONResponse,
)

app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

api = APIRouter(prefix="/api/v1")
api.include_router(auth.router)
api.include_router(public.router)
api.include_router(analytics.router)
api.include_router(system.router)
api.include_router(dashboard.router)
api.include_router(cockpit.router)
api.include_router(market.router)
api.include_router(analysis.router)
api.include_router(recommend.router)
api.include_router(realtime.router)
api.include_router(portfolio.router)
api.include_router(simulation.router)
api.include_router(strategy.router)
api.include_router(radar.router)
api.include_router(review.router)
api.include_router(anomaly.router)
api.include_router(feedback.router)
api.include_router(content.router)
api.include_router(finance.router)
api.include_router(admin.router)
app.include_router(api)

# ---------------------------------------------------------------------------
# 会员付费墙（服务端）：免费层只开放公开聚合/内容/埋点，会员层接口
# 需有效 token 且会员状态为 trial/active。前端订阅墙只是展示，
# 真正的权限边界在这里——未登录直调接口拿不到会员数据。
# ---------------------------------------------------------------------------
_MEMBER_PREFIXES = (
    "/api/v1/cockpit", "/api/v1/dashboard", "/api/v1/radar",
    "/api/v1/strategies", "/api/v1/stock-analysis", "/api/v1/ai/",
    "/api/v1/anomaly", "/api/v1/reviews", "/api/v1/sentiment",
    "/api/v1/recommend", "/api/v1/market-data", "/api/v1/market-env",
    "/api/v1/watchlists", "/api/v1/holdings", "/api/v1/alerts",
    "/api/v1/simulation", "/api/v1/finance", "/api/v1/index/",
    "/api/v1/data/", "/api/v1/boards", "/api/v1/limit-ladder",
    "/api/v1/workbench", "/api/v1/system", "/api/v1/permissions",
    "/api/v1/profile", "/api/v1/settings/all", "/api/v1/feedbacks",
)
_MEMBER_EXEMPT = (
    "/api/v1/cockpit/bloggers/ingest",  # 自带 X-Ingest-Token 校验
)


@app.middleware("http")
async def membership_gate(request: Request, call_next):
    path = request.url.path
    if path.startswith(_MEMBER_PREFIXES) and not path.startswith(_MEMBER_EXEMPT):
        header = request.headers.get("authorization") or ""
        token = header[7:].strip() if header.lower().startswith("bearer ") else None
        try:
            status = _auth_svc.membership_status_for_token(token)
        except Exception:  # noqa: BLE001 DB 不可用时 fail-closed，不放行会员数据
            return JSONResponse(
                {"detail": "会员状态校验暂不可用，请稍后重试", "code": "membership_check_unavailable"},
                status_code=503,
            )
        if status not in ("trial", "active"):
            return JSONResponse(
                {
                    "detail": "该功能为会员功能：注册享 7 天免费试用，到期订阅后继续使用",
                    "code": "membership_required",
                    "membership_status": status or "anonymous",
                },
                status_code=401 if status is None else 403,
            )
    return await call_next(request)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"detail": str(exc)[:300], "path": request.url.path},
    )


def _bootstrap() -> None:
    """后台初始化：建表（短超时、最多重试 3 次）→ 启动预热/大资金线程。

    全部在守护线程里跑，uvicorn 先绑端口对外服务；DB 慢/锁等待
    只会让后台初始化降级，不会再拖死 Render 健康检查。
    """
    t0 = time.time()
    print("[boot] bootstrap thread started", flush=True)
    for attempt in range(1, 4):
        try:
            result = init_schema(force=attempt > 1)
            system.ensure_settings_table()
            print(f"[boot] init_schema attempt={attempt} ok={result.get('ok')} "
                  f"errors={len(result.get('errors') or [])} "
                  f"elapsed={time.time() - t0:.1f}s", flush=True)
            if result.get("ok"):
                break
        except Exception as exc:  # noqa: BLE001
            print(f"[boot] init_schema attempt={attempt} failed: {exc!r:.200} "
                  f"elapsed={time.time() - t0:.1f}s", flush=True)
        if attempt < 3:
            time.sleep(5 * attempt)
    try:
        start_warmup()
        print(f"[boot] warmup/bigmoney threads started elapsed={time.time() - t0:.1f}s", flush=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[boot] start_warmup failed: {exc!r:.200}", flush=True)
    print(f"[boot] bootstrap done elapsed={time.time() - t0:.1f}s", flush=True)


@app.on_event("startup")
def _on_startup():
    print("[boot] startup event: serving immediately, bootstrap in background", flush=True)
    threading.Thread(target=_bootstrap, name="bootstrap", daemon=True).start()


@app.on_event("shutdown")
def _on_shutdown():
    stop_warmup()
    try:
        shutdown()
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------
# SPA 托管：/api 之外的路径全部回退到 index.html，交给前端路由处理
# ---------------------------------------------------------------------------
# Windows 注册表常把 .js 的 Content-Type 记成 text/plain，浏览器会拒绝执行
# type="module" 脚本；显式给出前端产物的 MIME，避免整页白屏。
_MIME = {
    ".js": "application/javascript",
    ".mjs": "application/javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".map": "application/json",
}


@app.get("/{full_path:path}", include_in_schema=False)
def spa(full_path: str):
    if full_path.startswith(("api/", "docs", "openapi.json", "redoc")):
        return JSONResponse({"detail": "Not Found"}, status_code=404)
    if DIST_DIR.is_dir():
        index = DIST_DIR / "index.html"
        target = (DIST_DIR / full_path).resolve() if full_path else index
        try:
            inside = target.is_relative_to(DIST_DIR.resolve())
        except AttributeError:  # Python < 3.9
            inside = str(target).startswith(str(DIST_DIR.resolve()))
        if inside and target.is_file():
            # 带 hash 的构建产物可长缓存；index 不缓存保证发版即生效
            headers = {"Cache-Control": "public, max-age=31536000, immutable"} if "assets" in target.parts else {"Cache-Control": "no-cache"}
            return FileResponse(target, media_type=_MIME.get(target.suffix.lower()), headers=headers)
        if index.is_file():
            return FileResponse(index, media_type="text/html", headers={"Cache-Control": "no-cache"})
    return JSONResponse(
        {
            "service": "quant-webapp",
            "api": "/api/v1",
            "docs": "/docs",
            "hint": "前端尚未构建：cd webapp/frontend && npm run build",
        },
        status_code=200,
    )
