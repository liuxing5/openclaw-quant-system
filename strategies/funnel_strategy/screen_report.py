"""GitHub Pages 静态报告页（大屏版）生成器。

2026-12-25 改版：深色玻璃、全动画、零表格少文字、每策略一个动画视觉。
命名同步：平台甄选策略 / 通用八步隔夜法 / 杨永兴八步隔夜法；无原版报告链接。
指标只用真实重跑数字（统一口径见 strategies/shared/backtest_convention.py），
样本不足/数据滞后必须标注，不编造。

用法（无 DB 也可跑，用仓库内产物）:
  python -m strategies.funnel_strategy.screen_report
输出: funnel/funnel.html
"""
from __future__ import annotations

import csv
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from html import escape as esc
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE))
BEIJING = timezone(timedelta(hours=8))


def _metrics():
    from strategies.shared.backtest_convention import unified_metrics
    out = {}
    rows = list(csv.DictReader(open(BASE / "docs/overnight_v2/v3_1_a_trades.csv",
                                     encoding="utf-8-sig")))
    out["eight"] = unified_metrics([float(r["net"]) for r in rows],
                                   [r["date"] for r in rows], horizon=1)
    p = json.load(open(BASE / "strategies/funnel_strategy/docs/pullback_backtest.json"))
    sigs = p["all_signals"]
    out["pullback"] = unified_metrics([s["exit_ret"] for s in sigs],
                                      [s["eval_date"] for s in sigs], horizon=5)
    out["pullback_range"] = (p["backtest_start"], p["backtest_end"])
    for key, f in (("funnel", "funnel_forward"), ("llm", "llm_forward")):
        d = json.load(open(BASE / f"strategies/funnel_strategy/docs/{f}.json"))
        out[key] = {"d10": d["forward"]["10"], "as_of": d["data_as_of"],
                    "range": d["sample_range"]}
    latest = json.load(open(BASE / "docs/overnight_v2/latest_1430.json"))
    out["latest_eight"] = latest
    return out


def _bar(pct: float, color: str) -> str:
    w = max(2.0, min(100.0, pct))
    return (f'<div class="bar"><i style="--w:{w:.1f}%;background:{color}"></i></div>')


def _card(name, sub, big, big_label, win, exp, n, note, hue, visual):
    exp_c = "#34d399" if exp >= 0 else "#f87171"
    return f"""
<section class="card" style="--hue:{hue}">
  <div class="glow"></div>
  <header><h2>{esc(name)}</h2><span>{esc(sub)}</span></header>
  <div class="visual">{visual}</div>
  <div class="big" style="color:{exp_c}">{big}</div>
  <div class="biglabel">{esc(big_label)}</div>
  <div class="rows">
    <div><label>胜率</label>{_bar(win*100, '#38bdf8')}<b>{win*100:.1f}%</b></div>
    <div><label>样本</label><b class="num">{n}</b></div>
  </div>
  <p class="note">{esc(note)}</p>
</section>"""


def _funnel_visual():
    layers = "".join(
        f'<div class="flayer" style="--i:{i};width:{92-i*11}%">L{i}</div>'
        for i in range(7))
    return f'<div class="funnel">{layers}</div>'


def _moon_visual():
    return ('<div class="orbit"><div class="moon"></div>'
            '<div class="star s1"></div><div class="star s2"></div>'
            '<div class="star s3"></div></div>')


def _wave_visual():
    return ('<svg class="wave" viewBox="0 0 200 60" preserveAspectRatio="none">'
            '<path d="M0,45 Q25,20 50,38 T100,30 T150,14 T200,6" '
            'fill="none" stroke="#a78bfa" stroke-width="3" stroke-linecap="round"/>'
            '<circle class="pulse" cx="200" cy="6" r="4" fill="#a78bfa"/></svg>')


def _dip_visual():
    return ('<svg class="wave" viewBox="0 0 200 60" preserveAspectRatio="none">'
            '<path d="M0,10 Q40,12 70,42 Q95,58 120,34 T200,16" '
            'fill="none" stroke="#fbbf24" stroke-width="3" stroke-linecap="round"/>'
            '<line x1="0" y1="46" x2="200" y2="46" stroke="#fbbf2455" '
            'stroke-dasharray="4 4"/></svg>')


def _brain_visual():
    dots = "".join(f'<i class="node" style="--i:{i}"></i>' for i in range(9))
    return f'<div class="net">{dots}</div>'


def render() -> str:
    m = _metrics()
    now = datetime.now(BEIJING).strftime("%Y-%m-%d %H:%M")
    e, pb = m["eight"], m["pullback"]
    fn, llm = m["funnel"], m["llm"]
    latest = m["latest_eight"]
    cands = latest.get("candidates", [])[:6]
    cand_html = "".join(
        f'<span class="chip">{esc(str(c.get("stock_name") or c["ts_code"]))} '
        f'<b>{esc(str(c.get("sources", {}).get("grade", "")))}</b></span>'
        for c in cands) or '<span class="chip">今日无候选</span>'
    cards = "".join([
        _card("平台甄选策略", "七层漏斗 · 防雷→趋势→动能→风控",
              f"{fn['d10']['mean']*100:+.2f}%", "前向10日期望（净）",
              fn["d10"]["win_rate"], fn["d10"]["mean"], fn["d10"]["count"],
              f"数据截止 {fn['as_of']}（滞后，待更新）；负期望，优化观察中",
              199, _funnel_visual()),
        _card("通用八步隔夜法", "全市场 14:30 · A/B/C 分级",
              f"{e['expectancy']*100:+.2f}%", "A级单笔期望（净）",
              e["win_rate"], e["expectancy"], e["n"],
              f"现行次日早盘离场显著为负（t={e['t']:.2f}），新离场待回测验证",
              262, _moon_visual()),
        _card("杨永兴八步隔夜法", "主板尾盘 · VWAP上方回踩不破",
              "—", "无独立回测结果文件",
              0, 0, "样本不足",
              "不可复现：不引用任何历史收益数字，待补回测",
              330, _moon_visual()),
        _card("主升浪检测", "启动→持续→趋势",
              "—", "回测结果文件缺失",
              0, 0, "样本不足",
              "不可复现，B层信号待核实；不调参",
              265, _wave_visual()),
        _card("回调买入法", "强势股回踩支撑 · 缩量确认",
              f"{pb['expectancy']*100:+.2f}%", "单笔期望（净，旧参数信号）",
              pb["win_rate"], pb["expectancy"], pb["n"],
              f"{m['pullback_range'][0]}~{m['pullback_range'][1]}；容差修复后待重跑，t={pb['t']:.2f}不显著",
              43, _dip_visual()),
        _card("LLM多源策略", "多源共识 · 概念共振",
              f"{llm['d10']['mean']*100:+.2f}%", "前向10日期望（净）",
              llm["d10"]["win_rate"], llm["d10"]["mean"], llm["d10"]["count"],
              f"数据截止 {llm['as_of']}（滞后，待更新）；负期望，优化观察中",
              160, _brain_visual()),
    ])
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>策略大屏 · {now[:10]}</title>
<style>
*{{box-sizing:border-box;margin:0}}
body{{background:#05070f;color:#e5e9f5;font-family:system-ui,"PingFang SC","Microsoft YaHei",sans-serif;min-height:100vh;overflow-x:hidden}}
.bg{{position:fixed;inset:0;background:radial-gradient(60% 50% at 20% 0%,#1d2a5e88,transparent),radial-gradient(50% 40% at 90% 20%,#3b145e77,transparent),radial-gradient(60% 60% at 50% 110%,#06303a88,transparent);animation:bgmove 14s ease-in-out infinite alternate}}
@keyframes bgmove{{from{{filter:hue-rotate(0)}}to{{filter:hue-rotate(24deg)}}}}
main{{position:relative;max-width:1280px;margin:auto;padding:28px 20px 40px}}
h1{{font-size:clamp(26px,4vw,42px);letter-spacing:.04em}}
.sub{{color:#93a0c2;margin:6px 0 22px;font-size:14px}}
.today{{background:#ffffff10;border:1px solid #ffffff22;backdrop-filter:blur(14px);border-radius:18px;padding:16px 18px;margin-bottom:22px;animation:rise .7s both}}
.today b{{color:#7dd3fc}}
.chip{{display:inline-block;margin:8px 8px 0 0;padding:6px 12px;border-radius:999px;background:#ffffff12;border:1px solid #ffffff22;font-size:13px;animation:rise .7s both}}
.chip b{{color:#fbbf24}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:18px}}
.card{{position:relative;background:#ffffff0d;border:1px solid #ffffff1f;border-radius:22px;padding:20px;backdrop-filter:blur(16px);overflow:hidden;animation:rise .8s both;transition:transform .35s,border-color .35s}}
.card:hover{{transform:translateY(-5px);border-color:hsl(var(--hue) 90% 65%/.6)}}
@keyframes rise{{from{{opacity:0;transform:translateY(18px)}}to{{opacity:1;transform:none}}}}
.glow{{position:absolute;width:220px;height:220px;border-radius:50%;background:hsl(var(--hue) 90% 60%/.22);filter:blur(50px);top:-90px;right:-60px;animation:float 6s ease-in-out infinite alternate}}
@keyframes float{{to{{transform:translate(-24px,20px)}}}}
header{{display:flex;justify-content:space-between;align-items:baseline;gap:10px;position:relative}}
h2{{font-size:20px}} header span{{color:#93a0c2;font-size:12px;text-align:right}}
.visual{{height:86px;display:grid;place-items:center;margin:10px 0 2px;position:relative}}
.big{{font-size:46px;font-weight:800;line-height:1.05}}
.biglabel{{color:#93a0c2;font-size:13px;margin-bottom:14px}}
.rows>div{{display:flex;align-items:center;gap:10px;margin:8px 0;font-size:13px}}
.rows label{{width:36px;color:#93a0c2}} .rows b{{min-width:52px;text-align:right}}
.bar{{flex:1;height:8px;border-radius:99px;background:#ffffff14;overflow:hidden}}
.bar i{{display:block;height:100%;width:0;border-radius:99px;animation:fill 1.2s .3s both}}
@keyframes fill{{to{{width:var(--w)}}}}
.note{{color:#aab6d8;font-size:12.5px;line-height:1.6;margin-top:12px}}
.funnel{{width:78%}}
.flayer{{margin:3px auto;height:9px;border-radius:5px;background:linear-gradient(90deg,#38bdf8,#818cf8);opacity:.9;animation:layer 2.6s ease-in-out infinite;animation-delay:calc(var(--i)*.18s);font-size:0}}
@keyframes layer{{0%,100%{{transform:scaleX(.94);opacity:.55}}50%{{transform:scaleX(1);opacity:1}}}}
.orbit{{position:relative;width:74px;height:74px;border:1px dashed #ffffff33;border-radius:50%;animation:spin 9s linear infinite}}
.moon{{position:absolute;top:-9px;left:50%;width:18px;height:18px;margin-left:-9px;border-radius:50%;background:radial-gradient(circle at 35% 35%,#fff,#c4b5fd);box-shadow:0 0 18px #a78bfa}}
.star{{position:absolute;width:4px;height:4px;border-radius:50%;background:#fde68a;animation:tw 1.6s ease-in-out infinite alternate}}
.s1{{left:8px;top:20px}}.s2{{right:6px;top:38px;animation-delay:.5s}}.s3{{left:26px;bottom:6px;animation-delay:1s}}
@keyframes spin{{to{{transform:rotate(360deg)}}}} @keyframes tw{{from{{opacity:.2}}to{{opacity:1}}}}
.wave{{width:86%;height:64px}} .wave path{{stroke-dasharray:320;stroke-dashoffset:320;animation:draw 2.4s ease forwards}}
@keyframes draw{{to{{stroke-dashoffset:0}}}}
.net{{position:relative;width:150px;height:70px}}
.node{{position:absolute;width:9px;height:9px;border-radius:50%;background:#34d399;box-shadow:0 0 12px #34d399;left:calc(8% + var(--i)*11%);top:calc(18% + (var(--i)%3)*30%);animation:tw 1.4s ease-in-out infinite alternate;animation-delay:calc(var(--i)*.16s)}}
footer{{color:#6b7799;font-size:12px;line-height:1.8;margin-top:24px}}
@media (prefers-reduced-motion:reduce){{*{{animation:none!important}}}}
</style></head><body><div class="bg"></div><main>
<h1>策略大屏</h1>
<div class="sub">{now} 北京时间 · 统一口径：T+1开盘买入 · 成本0.25%含滑点 · 沪深两市 · 样本不足如实标注</div>
<div class="today"><b>今日通用八步隔夜法候选</b>（{esc(str(latest.get('trade_date','—')))} 14:30 全市场扫描）<br>{cand_html}</div>
<div class="grid">{cards}</div>
<footer>指标为真实回测/前向重算数字；参数与评估同区间调优过的 p 值偏乐观。负期望策略不包装、不荐股。数据滞后项已在卡片标注，更新后自动刷新本页。</footer>
</main></body></html>"""


if __name__ == "__main__":
    out = BASE / "funnel" / "funnel.html"
    out.parent.mkdir(exist_ok=True)
    out.write_text(render(), encoding="utf-8")
    print(f"written {out} ({out.stat().st_size} bytes)")
