"""单基金策略：合成净值、临时库和固定费率，所有回测均离线。"""

from datetime import date, timedelta

import pytest

from zfundpilot import analysis, backtest, config, db, fetch_fund, strategy
from zfundpilot.fetch_fund import FeeRates, PurchaseTier, RedemptionTier
from zfundpilot.models import Fund, NavPoint, Position, Transaction

START = date(2024, 3, 1)
CODE = "000001"
OTHER = "000010"


def day(offset):
    return (START + timedelta(days=offset)).isoformat()


def bars(first=-60, last=0, changes=None):
    values = changes or {}
    return [{"date": day(i), "nav": values.get(i, 1.0)} for i in range(first, last + 1)]


def run(rows, *, end=15, code=CODE, rates=None):
    def provider(fund_code, start_date, end_date):
        assert (fund_code, start_date, end_date) == (code, day(-730), day(end))
        return rows, "synthetic"

    return strategy.run_strategy_backtest(
        code,
        day(0),
        day(end),
        nav_provider=provider,
        fee_rates=rates or FeeRates(code, ok=False),
    )


@pytest.fixture
def funds(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "strategy.db"))
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    db.init_db()
    db.upsert_fund(Fund(CODE, "甲", "混合型"))
    db.upsert_fund(Fund(OTHER, "乙", "指数型"))
    analysis.clear_analysis_cache()
    yield
    analysis.clear_analysis_cache()


@pytest.fixture
def weekly(funds):
    strategy.save_strategy(CODE, {"cadence": "week", "max_volatility_limit": 2})


@pytest.fixture
def cfg():
    defaults = strategy.default_strategy_config(Fund(CODE, "甲", "混合型"))
    return {**defaults, "max_volatility_limit": 2}


@pytest.mark.parametrize(
    ("kind", "goal", "years", "limits"),
    [
        ("货币型", "capital_preservation", 1, (0.01, 0.01, 0.005, 0.002)),
        ("债券型", "stable_income", 2, (0.06, 0.07, 0.03, 0.015)),
        ("混合型", "balanced_growth", 3, (0.3, 0.3, 0.15, 0.07)),
        ("指数型", "long_term_growth", 5, (0.35, 0.35, 0.15, 0.07)),
        ("股票型", "long_term_growth", 5, (0.4, 0.4, 0.18, 0.08)),
        ("QDII", "long_term_growth", 5, (0.4, 0.4, 0.18, 0.08)),
        ("未知", "balanced_growth", 3, (0.25, 0.25, 0.12, 0.06)),
    ],
)
def test_type_defaults(kind, goal, years, limits):
    cfg = strategy.default_strategy_config(Fund(CODE, "示例", kind))
    assert (cfg["goal"], cfg["horizon_years"]) == (goal, years)
    assert (cfg["budget_amount"], cfg["cadence"], cfg["note"]) == (1000, "month", "")
    assert (
        cfg["max_drawdown_limit"],
        cfg["max_volatility_limit"],
        cfg["pause_drawdown"],
        cfg["resume_drawdown"],
    ) == limits


@pytest.mark.parametrize(
    "invalid",
    [
        {"goal": "unknown"},
        {"cadence": "day"},
        {"horizon_years": 0.49},
        {"horizon_years": 30.01},
        {"budget_amount": 0},
        {"budget_amount": 0.004},
        {"budget_amount": 100_000_001},
        {"budget_amount": True},
        {"budget_amount": float("nan")},
        {"max_drawdown_limit": 1.01},
        {"max_volatility_limit": 0},
        {"max_volatility_limit": 2.01},
        {"pause_drawdown": 0},
        {"pause_drawdown": 0.3},
        {"resume_drawdown": 0.15},
        {"resume_drawdown": -0.01},
        {"note": "长" * 201},
    ],
)
def test_invalid_config(cfg, invalid):
    with pytest.raises(strategy.StrategyValidationError):
        strategy.validate_strategy_config({**cfg, **invalid})


def test_save_isolated_by_code_preserves_omitted_fields_and_results(funds):
    rows = bars(-60, 15, {-1: 0.9})
    for code in (CODE, OTHER):
        db.upsert_nav_batch(NavPoint(code, row["date"], row["nav"]) for row in rows)
        strategy.save_strategy(code, {"cadence": "week", "max_volatility_limit": 2})
    before = strategy.get_strategy_detail(OTHER, day(-1))
    assert before["strategy"]["fund_name"] == "乙"
    assert before["evaluation"]["code"] == "drawdown_watch"
    simulation = run(rows, code=OTHER)
    assert simulation["result"]["executed_periods"] == 2
    assert simulation["result"]["review_periods"] == 1

    first, created = strategy.save_strategy(
        CODE, {"goal": "stable_income", "horizon_years": 4, "resume_drawdown": 0.11}
    )
    assert not created
    changed, _ = strategy.save_strategy(CODE, {"budget_amount": 50})
    assert changed == {**first, "budget_amount": 50, "updated_at": changed["updated_at"]}
    assert strategy.get_strategy_detail(CODE, day(-1))["evaluation"]["action"] == "dca"
    assert run(rows)["result"]["invested_capital"] == 150
    assert [s["fund_code"] for s in db.get_fund_strategies()] == [CODE, OTHER]
    assert strategy.get_strategy_detail(OTHER, day(-1)) == before
    assert run(rows, code=OTHER) == simulation
    with pytest.raises(strategy.StrategyValidationError):
        strategy.save_strategy(CODE, {"fund_code": OTHER})
    assert strategy.delete_strategy(CODE)
    assert strategy.get_strategy(OTHER) == before["strategy"]


def test_position_context_combines_only_same_fund_open_channels():
    positions = [
        Position(
            code,
            "示例",
            "混合型",
            "",
            channel=channel,
            held_shares=100,
            market_value=110,
            total_cost=100,
            unrealized_pnl=10,
            weight=0.2,
            latest_date=day(0),
        )
        for code, channel in [(CODE, "A"), (CODE, "B"), (OTHER, "A")]
    ]
    assert strategy.get_position_context(CODE, positions) == {
        "held": True,
        "shares": 200,
        "market_value": 220,
        "total_cost": 200,
        "unrealized_pnl": 20,
        "return_rate": 0.1,
        "weight": 0.4,
        "latest_nav_date": day(0),
    }


@pytest.mark.parametrize(
    ("latest", "action", "code"),
    [
        (1.0, "dca", "dca_ok"),
        (0.93, "dca", "dca_ok"),
        (0.9299999, "review", "drawdown_watch"),
        (0.90, "review", "drawdown_watch"),
        (0.8500001, "review", "drawdown_watch"),
        (0.85, "pause", "drawdown_pause"),
        (0.70, "pause", "drawdown_pause"),
        (0.6999999, "review", "risk_drawdown_exceeded"),
    ],
)
def test_drawdown_thresholds_and_signs(cfg, latest, action, code):
    result = strategy.evaluate_config(cfg, bars(changes={0: latest}), day(0))
    assert (result["action"], result["code"]) == (action, code)
    conditions = {c["key"]: c for c in result["conditions"]}
    for key in ("max_drawdown", "pause_drawdown", "resume_drawdown"):
        assert conditions[key]["actual"] == pytest.approx(1 - latest)
    for key in ("drawdown_from_high", "trailing_max_drawdown"):
        assert result["metrics"][key] == pytest.approx(latest - 1)
    assert (conditions["max_drawdown"]["status"] == "triggered") == (latest < 0.7)
    assert (conditions["pause_drawdown"]["status"] == "triggered") == (latest <= 0.85)
    assert (conditions["resume_drawdown"]["status"] == "ok") == (latest >= 0.93)


def test_volatility_exact_limit_and_prior_drawdown_precedence(cfg):
    rows = bars(changes={-1: 0.9})
    vol = strategy.evaluate_config(cfg, rows, day(0))["metrics"]["annualized_volatility"]
    at_limit = {**cfg, "max_volatility_limit": vol}
    assert strategy.evaluate_config(at_limit, rows, day(0))["code"] == "dca_ok"
    tight = {**cfg, "max_volatility_limit": vol - 1e-8}
    assert strategy.evaluate_config(tight, rows, day(0))["code"] == "risk_volatility_exceeded"
    recovered = bars(changes={-1: 0.65})
    result = strategy.evaluate_config(tight, recovered, day(0))
    assert result["metrics"]["drawdown_from_high"] == 0
    assert result["code"] == "risk_drawdown_exceeded"


def test_history_cleaning_lookback_freshness_and_no_future(cfg):
    future = bars(1, 5)
    result = strategy.evaluate_config(cfg, future, day(0))
    assert result["action"] == "review" and result["code"] == "no_data"
    assert result["missing_data"] == ["nav_history"]
    assert result["metrics"]["latest_nav"] is None
    invalid = [{"date": day(-59), "nav": 0}, {"date": "bad-date", "nav": 1}]
    rows = bars(-58) + bars(-1) + invalid + future
    short = strategy.evaluate_config(cfg, rows, day(0))
    assert short["metrics"]["data_points"] == 59
    assert short["code"] == "insufficient_history" and short["missing_data"] == ["history_bars"]
    assert short["metrics"]["annualized_volatility"] is None
    assert strategy.evaluate_config(cfg, rows + bars(-59, -59), day(0))["code"] == "dca_ok"
    assert strategy.evaluate_config(cfg, bars(-59), day(10))["code"] == "dca_ok"
    stale = strategy.evaluate_config(cfg, bars(-59), day(11))
    assert stale["code"] == "stale_nav" and stale["missing_data"] == ["fresh_nav"]
    old_peak = strategy.evaluate_config(cfg, bars(-252, 0, {-252: 5}), day(0))
    assert old_peak["metrics"]["lookback_points"] == 252
    assert old_peak["metrics"]["lookback_start"] == day(-251)
    assert old_peak["code"] == "dca_ok"


def test_backtest_uses_only_prior_nav_and_never_writes_business_tables(weekly):
    rows = bars(-60, -1) + bars(2, 15)
    first = run(rows)["result"]
    assert first["status"] == "ok" and first["warmup_bars"] == 60
    for period in first["periods_detail"]:
        assert period["decision_data_end"] < period["actual_date"]
    original = first["periods_detail"][0]
    assert (original["planned_date"], original["actual_date"]) == (day(0), day(2))
    assert original["decision_data_end"] == day(-1)
    changed = run(bars(-60, -1) + bars(2, 16, {2: 0.5, 3: 0.3, 16: 9}))["result"]
    current = changed["periods_detail"][0]
    assert original["shares"] != current["shares"]
    for key in (
        "action",
        "code",
        "decision_data_end",
        "annualized_volatility",
        "drawdown_from_high",
    ):
        assert current[key] == original[key]
    assert current["action"] == "dca"
    assert changed["periods_detail"][1]["code"] == "risk_drawdown_exceeded"
    assert changed["valuation_date"] == day(15)
    with db.get_connection() as conn:
        for table in (
            "nav_history",
            "transactions",
            "auto_invest_plans",
            "notifications",
            "operation_proposals",
        ):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_fees_by_lot_and_comparisons_use_same_dates_and_dca_principal(weekly):
    rates = FeeRates(
        CODE,
        ok=True,
        purchase=[
            PurchaseTier(max_amount=2000, rate=0.01),
            PurchaseTier(min_amount=2000, rate=0.005),
        ],
        redemption=[RedemptionTier(max_days=6, rate=0.02), RedemptionTier(min_days=7, rate=0.01)],
    )
    payload = run(bars(-60, 15), end=16, rates=rates)
    result = payload["result"]
    dca, lump = (payload["comparisons"][key] for key in ("dca", "lumpsum"))
    for item in (result, dca, lump):
        assert item["fee_ok"] and item["invested_capital"] == 3000
        assert (item["period_start"], item["period_end"]) == (day(0), day(16))
        assert item["valuation_date"] == item["curve"][-1]["date"] == day(15)
        assert item["curve"][0]["date"] == day(0)
    assert [p["fee"] for p in result["periods_detail"]] == [10, 10, 10]
    # 三笔各 990 份，持有 15、8、1 天；最后一笔适用 2%，其余为 1%。
    assert result["redemption_fee"] == 39.6
    assert result["total_fees"] == dca["total_fees"] == 69.6
    assert result["net_final_value"] == 2930.4
    assert lump["total_fees"] == 44.85
    assert result["fee_note"] and result["decision_data_rule"] and result["nav_confirmation"]


def test_review_pause_and_resume_do_not_change_benchmark_budget(weekly):
    payload = run(bars(-60, 22, {6: 0.85, 13: 0.9}), end=22)
    result = payload["result"]
    assert [p["action"] for p in result["periods_detail"]] == ["dca", "pause", "review", "dca"]
    assert [p["amount"] for p in result["periods_detail"]] == [1000, 0, 0, 1000]
    assert result["invested_capital"] == 2000
    assert payload["comparisons"]["dca"]["invested_capital"] == 4000
    assert payload["comparisons"]["lumpsum"]["invested_capital"] == 4000


def test_partial_coverage_deferred_duplicate_and_missing_nav(weekly):
    rows = bars(-60, -1) + bars(7, 9) + bars(16, 17)
    result = run(rows)["result"]
    assert (result["status"], result["code"]) == ("partial", "partial_coverage")
    assert result["action_counts"] == {
        "dca": 1,
        "pause": 0,
        "review": 0,
        "duplicate": 1,
        "no_nav": 1,
    }
    assert result["invested_capital"] == 1000 and result["skipped_periods"] == 2
    assert [p["actual_date"] for p in result["periods_detail"]] == [day(7), day(7), ""]
    assert result["valuation_date"] == day(9)


def test_first_investment_on_valuation_date_has_no_annualized_return(weekly):
    result = run(bars(-59, 7), end=7)["result"]
    assert [p["action"] for p in result["periods_detail"]] == ["review", "dca"]
    assert result["annualized_return"] is None and result["sharpe_ratio"] is None


@pytest.mark.parametrize(
    ("rows", "code"),
    [
        ([], "insufficient_nav"),
        (bars(-60, 0), "insufficient_nav"),
        (bars(-60, -1), "no_periods"),
        (bars(0, 15), "no_investments"),
        (bars(-60, -1) + bars(14, 15), "no_investments"),
    ],
)
def test_failed_simulations_do_not_report_returns(weekly, rows, code):
    payload = run(rows)
    result = payload["result"]
    assert result["status"] == "failed" and result["code"] == code
    assert result["message"] and not result["curve"]
    for key in (
        "invested_capital",
        "total_fees",
        "final_value",
        "redemption_fee",
        "net_final_value",
        "total_return",
        "annualized_return",
        "max_drawdown",
        "sharpe_ratio",
    ):
        assert result[key] is None
    assert sum(result["action_counts"].values()) == len(result["periods_detail"])
    if code == "no_investments":
        assert result["review_periods"] > 0 and result["missing_data"]
        assert payload["comparisons"]["dca"]["invested_capital"] > 0
    else:
        assert payload["comparisons"] == {"dca": None, "lumpsum": None}


@pytest.mark.parametrize("partial", [False, True])
def test_unknown_fees_explicit_and_known_fees_still_applied(weekly, partial):
    rates = FeeRates(CODE, ok=partial, purchase=[PurchaseTier(rate=0.01)] if partial else [])
    payload = run(bars(-60, 15), rates=rates)
    for item in (payload["result"], *payload["comparisons"].values()):
        assert not item["fee_ok"]
        assert any("赎回费" in text and "0" in text for text in item["caveats"])
        assert item["total_fees"] == (30 if partial else 0)


def test_default_window_and_warmup_cutoff(weekly):
    strategy.save_strategy(CODE, {"horizon_years": 1})
    db.upsert_nav_batch([NavPoint(CODE, day(365), 1)])

    def provider(code, start, end):
        assert (code, start, end) == (CODE, day(-730), day(365))
        return bars(-731, -730) + bars(-60, 365), "synthetic"

    payload = strategy.run_strategy_backtest(CODE, nav_provider=provider, fee_rates=FeeRates(CODE))
    result = payload["result"]
    assert (result["period_start"], result["period_end"]) == (day(0), day(365))
    assert result["warmup_start"] == day(-730) and result["warmup_bars"] == 61


def test_budget_accepts_exact_upper_limit_and_normalizes_to_cents(cfg):
    for raw, expected in [(100_000_000, 100_000_000), (0.006, 0.01), (123.456, 123.46)]:
        saved = strategy.validate_strategy_config({**cfg, "budget_amount": raw})
        assert saved["budget_amount"] == expected


def test_span_limit_precedes_schedule_generation_and_data_loading(weekly, monkeypatch):
    def unexpected(*args):
        pytest.fail("跨度越界后不应生成计划或取数")

    monkeypatch.setattr(backtest, "_generate_investment_dates", unexpected)
    for start, end in [("0003-01-01", "9998-12-31"), (day(0), day(366 * 30 + 1))]:
        with pytest.raises(strategy.StrategyValidationError, match="跨度"):
            strategy.run_strategy_backtest(
                CODE, start, end, nav_provider=unexpected, fee_rates=FeeRates(CODE)
            )


def test_weekly_max_span_and_plan_cap(weekly, monkeypatch):
    # 用稀疏净值验证完整计划长度，避免为测试计算 30 年的每日指标。
    result = run(bars(-60, 8), end=366 * 30)["result"]
    assert result["status"] == "partial"
    assert result["scheduled_periods"] == (366 * 30) // 7 + 1
    assert result["executed_periods"] == 2
    monkeypatch.setattr(strategy, "MAX_PLANNED_PERIODS", 2)
    with pytest.raises(strategy.StrategyValidationError, match="不能超过 2 期"):
        run(bars(-60, 15))


def test_default_provider_fills_in_memory_and_fee_failure_is_explicit(weekly, monkeypatch):
    db.upsert_nav_batch([NavPoint(CODE, day(-1), 1.0)])
    db.add_transaction(Transaction(CODE, "buy", day(-1), amount=10, shares=10, nav=1))
    db.add_notification(
        source_type="dividend",
        source_id="1",
        dedupe_key="test:strategy",
        title_code="dividend_detected",
        title_params={"fund_code": CODE},
    )
    with db.get_connection(write=True) as conn:
        conn.execute(
            "INSERT INTO auto_invest_plans(fund_code, amount, cadence, day_of_week) "
            "VALUES (?, 100, 'week', 1)",
            (CODE,),
        )

    def snapshot():
        tables = (
            "nav_history",
            "transactions",
            "auto_invest_plans",
            "notifications",
            "operation_proposals",
            "fund_strategies",
        )
        with db.get_connection() as conn:
            return {
                table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid")]
                for table in tables
            }

    def fetch_nav(code):
        return [NavPoint(code, row["date"], row["nav"]) for row in bars(-60, 15)]

    def fee_failure(code):
        raise RuntimeError("synthetic fee failure")

    monkeypatch.setattr(fetch_fund, "fetch_nav_history", fetch_nav)
    monkeypatch.setattr(fetch_fund, "fetch_fund_fee_rates", fee_failure)
    before = snapshot()
    payload = strategy.run_strategy_backtest(CODE, day(0), day(15), nav_provider=None)
    assert snapshot() == before
    result = payload["result"]
    assert result["status"] == "ok" and result["data_source"] == "database+remote"
    assert result["executed_periods"] == 3 and result["fee_ok"] is False
    assert any("费率表获取失败" in text for text in result["caveats"])
