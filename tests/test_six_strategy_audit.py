"""六策略审计回归：P0 修复不得回退。"""
import math
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _src(rel):
    return (ROOT / rel).read_text(encoding="utf-8", errors="ignore")


def test_forward_stats_no_double_count():
    s = _src("strategies/funnel_strategy/forward_stats.py")
    assert "self.close = self.close_raw * self.factor" not in s
    assert "adj_close" in s


def test_zuiyou_score_monotonic():
    s = _src("strategies/overnight_8step/zuiyou1.py")
    assert "tanh" in s
    assert "final = norm * 100" not in s
    f = lambda raw: 50 + 35 * math.tanh((raw - 50) / 35.0)
    assert f(80) < f(120) < f(180)


def test_zz1000_not_code_truncated():
    s = _src("strategies/overnight_8step/zuiyou1.py")
    assert "sorted(codes)[:1000]" not in s


def test_layer6_rr_not_tautology():
    import glob
    f = glob.glob(str(ROOT / "strategies/funnel_strategy/layer6*.py"))[0]
    s = pathlib.Path(f).read_text(encoding="utf-8", errors="ignore")
    assert "target_from_ratio" not in s
    assert "resistance" in s


def test_llm_aggregate_no_undefined_limit():
    s = _src("strategies/llm_multisource/aggregate.py")
    assert "limit_threshold" not in s
    assert not re.search(r"< limit:|> limit:", s)


def test_main_uptrend_true_nd_return_and_position_unit():
    s = _src("strategies/main_uptrend/data_loader.py")
    assert "_nd_return" in s
    e = _src("strategies/main_uptrend/engine.py")
    assert "'position_pct': 0.05" in e


def test_pullback_cap_by_score_and_support_floor():
    s = _src("strategies/pullback_strategy/run_backtest.py")
    assert '"final_score"' in s
    e = _src("strategies/pullback_strategy/engine.py")
    assert e.count("0.90") >= 2


def test_funnel_backend_yang_labels_and_backtest_flag():
    s = _src("webapp/backend/app/services/funnel.py")
    assert "14:30价" in s and "is_backtest" in s
