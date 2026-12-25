"""策略回测/前向收益一键重跑（需 DB 环境：Render 或 PC，VM 无凭据跑不了）。

统一口径见 strategies/shared/backtest_convention.py。依次执行：
  1. 前向收益更新（漏斗/LLM/八步）→ strategies/funnel_strategy/docs/*_forward.json
  2. 回调买入回测（支撑容差修复后信号集已变，旧 pullback_backtest.json 作废）
  3. 主升浪回测（此前无结果文件，不可复现；跑完落 results/ 并核对 B 层漏斗日志）
用法: python scripts/rerun_strategy_backtests.py [--only forward|pullback|main]
"""
import argparse
import subprocess
import sys

JOBS = {
    "forward": [sys.executable, "-m", "strategies.funnel_strategy.forward_stats"],
    "pullback": [sys.executable, "-m", "strategies.pullback_strategy.run_backtest"],
    "main": [sys.executable, "-m", "strategies.main_uptrend.run_backtest",
             "--start", "2025-01-01"],
}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=list(JOBS), default=None)
    args = ap.parse_args()
    for name, cmd in JOBS.items():
        if args.only and name != args.only:
            continue
        print(f"\n=== {name}: {' '.join(cmd)} ===", flush=True)
        rc = subprocess.call(cmd)
        print(f"=== {name} exit={rc} ===", flush=True)
        if rc != 0:
            sys.exit(rc)
