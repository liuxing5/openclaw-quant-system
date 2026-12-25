# -*- coding: utf-8 -*-
"""博主动作共振（驾驶舱内部版）：VM 定时把雷达 live.json 精简后推送到 ingest 接口，
本模块内存保存最新一帧并按一期审计权重标注。公开版不调用本模块。
权重/展示名来自 2026-12-25 一期审计评分卡：游资名未核实 0.2、双号第二号 0、
零动作 0；事后晒单如实标注，不冒充事前信号。"""
from __future__ import annotations

import os
import threading
from datetime import datetime

# key: (展示名, 一期权重, 组) —— 2026-12-25 审计评分卡
AUDIT = {
    "aguqinglong": ("A股擒龙", 1.0, "aguqinglong"),
    "beijingchaojia": ("X·自称北京炒家（未核实）", 0.2, "beijingchaojia"),
    "beijingchaojia2": ("X·自称北京炒家·内德（未核实）", 0, "beijingchaojia"),
    "nanfang": ("A股超短线南方（零动作待核实）", 0, "nanfang"),
    "sangtianluliyousheng": ("X·自称桑田路·李友胜（未核实）", 0, "sangtianluliyousheng"),
    "zuoshouxinyi": ("X·自称作手新一（未核实）", 0.2, "zuoshouxinyi"),
    "dcidwso": ("A股短线小富婆", 1.0, "dcidwso"),
    "cps77777": ("上帝的操盘手", 1.0, "cps77777"),
    "aa02551o": ("A股小哥·实盘记录", 1.0, "aa02551o"),
    "Ali67654971": ("X·自称作手新一·Ali（未核实）", 0, "zuoshouxinyi"),
    "tusvdl": ("X·自称陈小群（未核实）", 0.2, "tusvdl"),
    "jiecokd": ("趋势掘金", 1.0, "jiecokd"),
    "kv2ncc4321": ("X·自称武汉紫阳路（未核实）", 0.2, "kv2ncc4321"),
    "as78978901": ("A股超短线（零动作待核实）", 0, "as78978901"),
    "xiaoshenxian888": ("短线牛股哥（零动作待核实）", 0, "xiaoshenxian888"),
    "parkash_14": ("X·自称著名刺客（未核实）", 0.2, "parkash_14"),
    "audimash": ("X·自称炒股养家（未核实）", 0.2, "audimash"),
    "gongwen888": ("X·自称章盟主（未核实）", 0.2, "gongwen888"),
    "skw1688": ("A股超短线圣手（零动作待核实）", 0, "skw1688"),
    "TheNewnxi7": ("波段趋势", 1.0, "TheNewnxi7"),
    "Tanya56321834": ("星辰趋势主升", 1.0, "Tanya56321834"),
    "TiagoSi38710836": ("短狙作手", 1.0, "TiagoSi38710836"),
    "Tarcianabezerr3": ("主升龙头空空龙", 1.0, "Tarcianabezerr3"),
    "lielong22": ("A股猎龙帮主", 1.0, "lielong22"),
}
# 疑似同源簇（审计未核实，仅提示）
SUSPECT_CLUSTER = {"cps77777", "tusvdl", "TheNewnxi7", "kv2ncc4321"}

_LOCK = threading.Lock()
_STATE: dict = {"asof": None, "received_at": None, "actions": [], "picks": []}


def ingest_token_ok(token: str | None) -> bool:
    expected = os.environ.get("BLOGGER_INGEST_TOKEN") or ""
    return bool(expected) and bool(token) and token == expected


def ingest_configured() -> bool:
    return bool(os.environ.get("BLOGGER_INGEST_TOKEN"))


def _timing(a: dict) -> str:
    """事前/盘中/盘后分类：发帖时间代理，不冒充真事前喊单。"""
    post = str(a.get("post") or "")
    date = str(a.get("date") or "")
    if len(post) >= 16 and date and post[:10] > date:
        return "postclose"  # 次日才发 = 事后晒单
    hm = post[11:16] if len(post) >= 16 else ""
    if hm and hm <= "09:25":
        return "pre"
    if hm and hm <= "15:00":
        return "intraday"
    return "postclose"


def _clean_action(a: dict) -> dict | None:
    key = str(a.get("key") or "")
    code = str(a.get("code") or "")
    if not key or not code.isdigit() or len(code) != 6:
        return None
    name, weight, group = AUDIT.get(key, (str(a.get("acc") or key), 0, key))
    return {
        "key": key, "display_name": name, "weight": weight, "group": group,
        "side": a.get("side"), "kind": a.get("kind"),
        "stock_name": a.get("name"), "code": code,
        "date": a.get("date"), "time": a.get("time"), "post": a.get("post"),
        "t_est": bool(a.get("t_est")), "timing": _timing(a),
        "px": a.get("px"), "source": a.get("source") or "",
    }


def ingest(payload: dict) -> dict:
    actions = [x for x in (_clean_action(a) for a in payload.get("actions") or []) if x]
    picks = []
    for p in payload.get("picks") or []:
        keys = [k for k in (p.get("keys") or []) if isinstance(k, str)]
        picks.append({"date": p.get("date"), "name": p.get("name"), "code": p.get("code"),
                      "keys": keys,
                      "display_names": [AUDIT.get(k, (k, 0, k))[0] for k in keys]})
    with _LOCK:
        _STATE.update({"asof": payload.get("asof"),
                       "received_at": datetime.now().isoformat(timespec="seconds"),
                       "actions": actions[:600], "picks": picks[:100]})
    return {"ok": True, "asof": _STATE["asof"], "actions": len(actions), "picks": len(picks)}


def _weighted(actions: list[dict], side: str) -> tuple[int, float]:
    seen: dict[str, float] = {}
    for a in actions:
        if a["side"] == side:
            seen[a["group"]] = max(seen.get(a["group"], 0), a["weight"])
    return len(seen), round(sum(seen.values()), 2)


def resonance(limit: int = 15) -> dict:
    with _LOCK:
        asof, received, actions, picks = (_STATE["asof"], _STATE["received_at"],
                                          list(_STATE["actions"]), list(_STATE["picks"]))
    if not actions:
        return {"ok": False, "asof": asof, "received_at": received, "rows": [], "picks": picks,
                "note": "博主动作暂无：等待雷达同步推送（ingest 未收到数据）"}
    latest_date = max((a["date"] or "") for a in actions)
    today = [a for a in actions if a["date"] == latest_date]
    by_code: dict[str, list[dict]] = {}
    for a in today:
        by_code.setdefault(a["code"], []).append(a)
    rows = []
    for code, acts in by_code.items():
        buy_n, buy_w = _weighted(acts, "buy")
        sell_n, sell_w = _weighted(acts, "sell")
        rows.append({
            "code": code, "name": acts[0]["stock_name"],
            "buy_n": buy_n, "buy_weight": buy_w, "sell_n": sell_n, "sell_weight": sell_w,
            "suspect_cluster": len({a["key"] for a in acts} & SUSPECT_CLUSTER) >= 2,
            "actions": sorted(acts, key=lambda x: x["post"] or "", reverse=True)[:8],
        })
    rows.sort(key=lambda r: max(r["buy_weight"], r["sell_weight"]), reverse=True)
    return {"ok": True, "asof": asof, "received_at": received, "trade_date": latest_date,
            "rows": rows[:limit], "picks": picks,
            "note": "权重为一期审计临时值（2026-12-25）：游资名未核实降权0.2、双号合并、零动作不计；"
                    "盘后晒单已标注，不代表事前信号；不构成投资建议"}


def for_stock(code: str) -> dict:
    with _LOCK:
        asof, actions = _STATE["asof"], list(_STATE["actions"])
    mine = [a for a in actions if a["code"] == code]
    mine.sort(key=lambda x: x["post"] or "", reverse=True)
    return {"asof": asof, "actions": mine[:12],
            "note": "博主动作来自本地雷达同步" if mine else "该股暂无博主动作记录"}
