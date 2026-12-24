# -*- coding: utf-8 -*-
"""匿名访问统计：四站（投研平台 / 需求中心 / 羊毛情报局 / 星图聚集地）共用埋点与汇总。

    POST /analytics/collect            公开免登录埋点（pageview/heartbeat/click）
    GET  /analytics/summary?days=7     汇总（需请求头 X-Analytics-Token）

隐私口径：
    * 只存随机 visitor_id / session_id、路径、来源、设备类型与停留时长；
    * IP 不存原文，只存 sha256(ip + 当日日期盐) —— 同日可粗略去重、跨日不可关联；
    * 不采集任何个人身份信息。
埋点接口任何情况下都不拖垮页面：DB 不可用时返回 200 降级（stored=false）。
汇总接口的 token 只存 sha256 哈希，原文不进仓库。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from fastapi import APIRouter, Header, HTTPException, Query, Request

from ..db import execute, query

router = APIRouter(prefix="/analytics", tags=["analytics"])

SITES = ("quant", "demand", "yangmao", "starmap")
EVENTS = ("pageview", "heartbeat", "click")

# 汇总接口 token 的 sha256（原文只在站长手里，不写进仓库）
_TOKEN_SHA256 = "5caecc5e512500890636be2251cfa43237af7acf54df5d647bcfd4a670a77204"

_TZ_CN = timezone(timedelta(hours=8))  # Asia/Shanghai（无夏令时，固定偏移即可）

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS analytics_events (
    id BIGSERIAL PRIMARY KEY,
    site TEXT NOT NULL,
    event TEXT NOT NULL,
    visitor_id TEXT,
    session_id TEXT,
    path TEXT,
    referrer TEXT,
    device TEXT,
    duration_sec INTEGER NOT NULL DEFAULT 0,
    target TEXT,
    ip_hash TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
)
"""
_CREATE_INDEX_SQL = [
    "CREATE INDEX IF NOT EXISTS idx_analytics_site_time "
    "ON analytics_events (site, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_analytics_session "
    "ON analytics_events (site, session_id)",
]

_table_ready = False
_table_lock = threading.Lock()


def _ensure_table() -> None:
    """懒建表：进程内只成功执行一次；失败抛错由调用方降级，下次重试。"""
    global _table_ready
    if _table_ready:
        return
    with _table_lock:
        if _table_ready:
            return
        execute(_CREATE_TABLE_SQL)
        for sql in _CREATE_INDEX_SQL:
            execute(sql)
        _table_ready = True


# ---------------------------------------------------------------------------
# 埋点采集
# ---------------------------------------------------------------------------

# 同 session 心跳限频：间隔不足 _HEARTBEAT_MIN_GAP 秒的心跳直接丢弃（仍返回 200）。
_HEARTBEAT_MIN_GAP = 5.0
_heartbeat_seen: dict[str, float] = {}
_heartbeat_lock = threading.Lock()


def _heartbeat_throttled(session_id: str) -> bool:
    if not session_id:
        return False
    now = time.monotonic()
    with _heartbeat_lock:
        last = _heartbeat_seen.get(session_id)
        if last is not None and now - last < _HEARTBEAT_MIN_GAP:
            return True
        _heartbeat_seen[session_id] = now
        if len(_heartbeat_seen) > 10000:  # 防内存无限涨：清掉过期记录
            stale = [k for k, v in _heartbeat_seen.items() if now - v > 3600]
            for k in stale:
                _heartbeat_seen.pop(k, None)
    return False


def _clip(value, limit: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text[:limit] or None


def _client_ip(request: Request) -> str:
    # Render 等反代后真实 IP 在 X-Forwarded-For 首段；只用于当日哈希，不落原文。
    forwarded = request.headers.get("x-forwarded-for") or ""
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else ""


def _ip_hash(request: Request) -> str | None:
    ip = _client_ip(request)
    if not ip:
        return None
    salt = datetime.now(_TZ_CN).strftime("%Y-%m-%d")
    return hashlib.sha256(f"{ip}:{salt}".encode()).hexdigest()


def _device_from_ua(request: Request) -> str:
    ua = (request.headers.get("user-agent") or "").lower()
    if any(k in ua for k in ("bot", "spider", "crawler", "headless")):
        return "bot"
    if "ipad" in ua or "tablet" in ua:
        return "tablet"
    if any(k in ua for k in ("mobi", "android", "iphone", "ipod")):
        return "mobile"
    return "desktop"


@router.post("/collect")
async def collect(request: Request):
    """公开埋点。兼容 fetch JSON 与 sendBeacon(text/plain) 两种发送方式。"""
    try:
        payload = json.loads(await request.body() or b"{}")
    except Exception:  # noqa: BLE001 埋点脏数据不报错给页面
        return {"ok": True, "stored": False, "reason": "bad_json"}
    if not isinstance(payload, dict):
        return {"ok": True, "stored": False, "reason": "bad_payload"}

    site = _clip(payload.get("site"), 16)
    event = _clip(payload.get("event"), 16)
    if site not in SITES or event not in EVENTS:
        raise HTTPException(status_code=400, detail="invalid site or event")

    visitor_id = _clip(payload.get("visitor_id"), 64)
    session_id = _clip(payload.get("session_id"), 64)
    path = _clip(payload.get("path"), 512)
    referrer = _clip(payload.get("referrer"), 512)
    device = _clip(payload.get("device"), 64) or _device_from_ua(request)
    target = _clip(payload.get("target"), 128)
    try:
        duration = int(float(payload.get("duration_sec") or 0))
    except (TypeError, ValueError):
        duration = 0
    duration = max(0, min(duration, 86400))

    if event == "heartbeat" and _heartbeat_throttled(session_id or ""):
        return {"ok": True, "stored": False, "reason": "throttled"}

    try:
        _ensure_table()
        execute(
            "INSERT INTO analytics_events "
            "(site, event, visitor_id, session_id, path, referrer, device, "
            " duration_sec, target, ip_hash) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (
                site, event, visitor_id, session_id, path, referrer,
                device, duration, target, _ip_hash(request),
            ),
        )
    except Exception:  # noqa: BLE001 DB 不可用时降级，埋点不能拖垮页面
        return {"ok": True, "stored": False, "reason": "db_unavailable"}
    return {"ok": True, "stored": True}


# ---------------------------------------------------------------------------
# 汇总（token 鉴权）
# ---------------------------------------------------------------------------

def _check_token(token: str | None) -> None:
    digest = hashlib.sha256((token or "").encode()).hexdigest()
    if not token or not hmac.compare_digest(digest, _TOKEN_SHA256):
        raise HTTPException(status_code=401, detail="invalid analytics token")


def _domain(referrer: str | None) -> str:
    if not referrer:
        return "direct"
    host = urlparse(referrer).hostname
    if not host:  # referrer 本身可能就是域名
        host = referrer.split("/")[0].split(":")[0].strip().lower()
    return host or "direct"


def _num(value, digits: int = 1):
    if value is None:
        return None
    return round(float(value), digits)


def _site_summary(site: str, days: int) -> dict:
    since = "created_at >= now() - (%s || ' days')::interval"
    params = (site, days)

    overview = query(
        f"""
        SELECT
            count(*) FILTER (WHERE event = 'pageview') AS pv,
            count(DISTINCT visitor_id) FILTER (
                WHERE visitor_id IS NOT NULL AND visitor_id <> '') AS uv,
            count(DISTINCT session_id) FILTER (
                WHERE session_id IS NOT NULL AND session_id <> '') AS sessions
        FROM analytics_events
        WHERE site = %s AND {since}
        """,
        params,
    )[0]

    # 停留：每 session 取 max(duration_sec)（心跳累计值），再算均值/中位/总和
    stay = query(
        f"""
        SELECT
            avg(d) AS avg_sec,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY d) AS median_sec,
            coalesce(sum(d), 0) AS total_sec,
            count(*) FILTER (WHERE d > 0) AS sessions_with_duration
        FROM (
            SELECT session_id, max(duration_sec) AS d
            FROM analytics_events
            WHERE site = %s AND {since}
              AND session_id IS NOT NULL AND session_id <> ''
            GROUP BY session_id
        ) s
        """,
        params,
    )[0]

    referrer_rows = query(
        f"""
        SELECT referrer, count(*) AS n
        FROM analytics_events
        WHERE site = %s AND {since} AND event = 'pageview'
        GROUP BY referrer ORDER BY n DESC LIMIT 200
        """,
        params,
    )
    domain_counts: dict[str, int] = {}
    for row in referrer_rows:
        domain = _domain(row.get("referrer"))
        domain_counts[domain] = domain_counts.get(domain, 0) + int(row["n"])
    referrers_top = [
        {"domain": d, "count": n}
        for d, n in sorted(domain_counts.items(), key=lambda kv: -kv[1])[:10]
    ]

    devices = [
        {"device": r["device"] or "unknown", "count": int(r["n"])}
        for r in query(
            f"""
            SELECT device, count(*) AS n
            FROM analytics_events
            WHERE site = %s AND {since} AND event = 'pageview'
            GROUP BY device ORDER BY n DESC LIMIT 10
            """,
            params,
        )
    ]

    top_paths = [
        {"path": r["path"], "count": int(r["n"])}
        for r in query(
            f"""
            SELECT path, count(*) AS n
            FROM analytics_events
            WHERE site = %s AND {since} AND event = 'pageview'
              AND path IS NOT NULL AND path <> ''
            GROUP BY path ORDER BY n DESC LIMIT 10
            """,
            params,
        )
    ]

    top_clicks = [
        {"target": r["target"], "count": int(r["n"])}
        for r in query(
            f"""
            SELECT target, count(*) AS n
            FROM analytics_events
            WHERE site = %s AND {since} AND event = 'click'
              AND target IS NOT NULL AND target <> ''
            GROUP BY target ORDER BY n DESC LIMIT 10
            """,
            params,
        )
    ]

    # 按日趋势（北京时间）：PV/UV 按事件日，平均停留按 session 开始日
    daily_pv = {
        str(r["day"]): r
        for r in query(
            f"""
            SELECT (created_at AT TIME ZONE 'Asia/Shanghai')::date AS day,
                   count(*) FILTER (WHERE event = 'pageview') AS pv,
                   count(DISTINCT visitor_id) FILTER (
                       WHERE visitor_id IS NOT NULL AND visitor_id <> '') AS uv
            FROM analytics_events
            WHERE site = %s AND {since}
            GROUP BY day
            """,
            params,
        )
    }
    daily_stay = {
        str(r["day"]): r["avg_sec"]
        for r in query(
            f"""
            SELECT day, avg(d) AS avg_sec FROM (
                SELECT (min(created_at) AT TIME ZONE 'Asia/Shanghai')::date AS day,
                       max(duration_sec) AS d
                FROM analytics_events
                WHERE site = %s AND {since}
                  AND session_id IS NOT NULL AND session_id <> ''
                GROUP BY session_id
            ) s GROUP BY day
            """,
            params,
        )
    }
    today = datetime.now(_TZ_CN).date()
    daily = []
    for offset in range(days - 1, -1, -1):
        day = str(today - timedelta(days=offset))
        row = daily_pv.get(day) or {}
        daily.append(
            {
                "date": day,
                "pv": int(row.get("pv") or 0),
                "uv": int(row.get("uv") or 0),
                "avg_duration_sec": _num(daily_stay.get(day)),
            }
        )

    recent_sessions = []
    for r in query(
        f"""
        SELECT
            min(created_at) AS started_at,
            max(duration_sec) AS duration_sec,
            (array_agg(referrer ORDER BY created_at))[1] AS referrer,
            (array_agg(device ORDER BY created_at))[1] AS device,
            (array_agg(path ORDER BY created_at))[1] AS path,
            (array_agg(visitor_id ORDER BY created_at))[1] AS visitor_id
        FROM analytics_events
        WHERE site = %s AND {since}
          AND session_id IS NOT NULL AND session_id <> ''
        GROUP BY session_id
        ORDER BY started_at DESC
        LIMIT 20
        """,
        params,
    ):
        visitor = r.get("visitor_id") or ""
        started = r.get("started_at")
        recent_sessions.append(
            {
                "site": site,
                "started_at": started.isoformat() if started else None,
                "duration_sec": int(r.get("duration_sec") or 0),
                "referrer": r.get("referrer"),
                "referrer_domain": _domain(r.get("referrer")),
                "device": r.get("device"),
                "path": r.get("path"),
                # visitor 只给短哈希，不回原文
                "visitor": hashlib.sha256(visitor.encode()).hexdigest()[:8]
                if visitor
                else None,
            }
        )

    return {
        "site": site,
        "pv": int(overview.get("pv") or 0),
        "uv": int(overview.get("uv") or 0),
        "sessions": int(overview.get("sessions") or 0),
        "avg_duration_sec": _num(stay.get("avg_sec")),
        "median_duration_sec": _num(stay.get("median_sec")),
        "total_duration_sec": int(stay.get("total_sec") or 0),
        "sessions_with_duration": int(stay.get("sessions_with_duration") or 0),
        "referrers_top": referrers_top,
        "devices": devices,
        "top_paths": top_paths,
        "top_clicks": top_clicks,
        "daily": daily,
        "recent_sessions": recent_sessions,
    }


@router.get("/summary")
def summary(
    days: int = Query(default=7, ge=1, le=90),
    x_analytics_token: str | None = Header(default=None),
):
    """四站汇总：PV/UV/会话/停留/来源/设备/热门路径与点击/按日趋势/最近会话。"""
    _check_token(x_analytics_token)
    try:
        _ensure_table()
        sites = {site: _site_summary(site, days) for site in SITES}
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"analytics db unavailable: {exc}") from exc

    recent = sorted(
        (s for site in sites.values() for s in site["recent_sessions"]),
        key=lambda s: s["started_at"] or "",
        reverse=True,
    )[:20]
    return {
        "days": days,
        "generated_at": datetime.now(_TZ_CN).isoformat(),
        "sites": sites,
        "recent_sessions": recent,
    }
