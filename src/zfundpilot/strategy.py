"""单基金投资策略：配置、当前判断与历史回测。

本模块只做分析、模拟和提醒：

- 每只基金一份策略，全部读写以 ``fund_code`` 为键，互不影响；
- 当前判断只使用评估日及之前已确认的净值，数据不足或过期时明确标注；
- 回测复用 ``backtest.py`` 的日期/费用/净值/XIRR 口径与 ``risk.py`` 的
  回撤/波动率计算，并且每个计划期只使用确认净值日之前的已确认净值；
- 回测不写账本、定投计划、提醒或提案，只读数据源可用于 Agent 场景。
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import re
from collections.abc import Callable
from typing import Any

import pandas as pd

from . import analysis, backtest, config, db, fetch_fund, risk
from .models import BacktestResult
from .returns import xirr

logger = logging.getLogger(__name__)

GOALS = (
    "capital_preservation",
    "stable_income",
    "balanced_growth",
    "long_term_growth",
)
CADENCES = ("month", "biweek", "week")
LOOKBACK_BARS = 252
MIN_HISTORY_BARS = 60
STALE_AFTER_DAYS = 10
WARMUP_DAYS = 730
MAX_BACKTEST_DAYS = 366 * 30
MAX_PLANNED_PERIODS = 2000

STRATEGY_FIELDS = (
    "goal",
    "horizon_years",
    "budget_amount",
    "cadence",
    "max_drawdown_limit",
    "max_volatility_limit",
    "pause_drawdown",
    "resume_drawdown",
    "note",
)

# 仅在创建策略时按类型给出目标与期限，不覆盖用户已保存的配置。
TYPE_GOAL_DEFAULTS = {
    "货币型": ("capital_preservation", 1.0),
    "债券型": ("stable_income", 2.0),
    "混合型": ("balanced_growth", 3.0),
    "指数型": ("long_term_growth", 5.0),
    "股票型": ("long_term_growth", 5.0),
    "QDII": ("long_term_growth", 5.0),
    "其它": ("balanced_growth", 3.0),
}

# 按基金类型给出的起始默认值：最大回撤上限、年化波动上限、暂停线、恢复线。
# 这些只是起点，用户应根据自身风险承受能力调整；判断规则不以基金类型自动放宽。
TYPE_RISK_DEFAULTS: dict[str, tuple[float, float, float, float]] = {
    "货币型": (0.01, 0.01, 0.005, 0.002),
    "债券型": (0.06, 0.07, 0.03, 0.015),
    "混合型": (0.30, 0.30, 0.15, 0.07),
    "指数型": (0.35, 0.35, 0.15, 0.07),
    "股票型": (0.40, 0.40, 0.18, 0.08),
    "QDII": (0.40, 0.40, 0.18, 0.08),
    "其它": (0.25, 0.25, 0.12, 0.06),
}
FALLBACK_RISK_DEFAULTS = TYPE_RISK_DEFAULTS["其它"]

ACTION_DCA = "dca"
ACTION_PAUSE = "pause"
ACTION_REVIEW = "review"

FEE_NOTE_BASE = (
    "每期申购费按单期预算与费率表分档计算（不累计档位）；"
    "期末赎回费按 FIFO 持有期估算；费率缺失时按 0 计并在 fee_ok 与 caveats 标注。"
)
NAV_CONFIRMATION = (
    "计划扣款日遇非净值日时，顺延到之后首个可用净值日并按该净值确认；"
    "同一净值日只执行首个已触发的计划期，不做未知净值的 T+1 模拟。"
)
DECISION_DATA_RULE = (
    "每个计划期仅使用其确认净值日之前（严格早于确认日）的已确认净值，不使用确认日当天或之后的净值。"
)
ASSUMPTIONS = [
    "策略回测只模拟按规则新增定投、暂停与复核，不模拟主动卖出、止盈止损、分红、拆分与红利再投资，仅使用单位净值。",
    "回测为历史模拟，不代表未来收益，也不构成投资建议；实际交易由用户决定并执行。",
    "每期按策略预算投入，未模拟申购限额、暂停申购、赎回到账时间与税费。",
    "一次性投入对照使用同期普通定投的总投入作为本金。",
]


class StrategyValidationError(ValueError):
    """策略参数或日期不合法。"""


class StrategyNotFoundError(LookupError):
    """基金不存在或该基金尚未配置策略。"""


def _local_today() -> str:
    return dt.datetime.now(config.TIMEZONE).date().isoformat()


def _valid_fund_code(fund_code: str) -> str:
    code = str(fund_code or "").strip()
    if not re.fullmatch(r"[0-9]{6}", code):
        raise StrategyValidationError("fund_code 必须为 6 位数字")
    return code


def _parse_iso_date(value: str, field: str) -> dt.date:
    try:
        parsed = dt.date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise StrategyValidationError(f"{field} 必须为 YYYY-MM-DD 格式") from exc
    # fromisoformat 也接受紧凑日期/周日期，不能用于净值的 ISO 字符串比较。
    if parsed.isoformat() != value:
        raise StrategyValidationError(f"{field} 必须为 YYYY-MM-DD 格式")
    return parsed


def _number(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise StrategyValidationError(f"{field} 必须为数字")
    number = float(value)
    if not math.isfinite(number):
        raise StrategyValidationError(f"{field} 必须为有限数字")
    return number


def _pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def _risk_defaults(fund_type: str) -> tuple[float, float, float, float]:
    return TYPE_RISK_DEFAULTS.get((fund_type or "").strip(), FALLBACK_RISK_DEFAULTS)


def default_risk_limits(fund_type: str) -> dict[str, float]:
    """按基金类型返回默认风险阈值，未识别类型回退到“其它”。"""
    dd, vol, pause, resume = _risk_defaults(fund_type)
    return {
        "max_drawdown_limit": dd,
        "max_volatility_limit": vol,
        "pause_drawdown": pause,
        "resume_drawdown": resume,
    }


def default_strategy_config(fund: Any) -> dict[str, Any]:
    """构造一只基金的默认策略配置（不落库）。``fund`` 可为 Fund 或 dict。"""
    code = fund["fund_code"] if isinstance(fund, dict) else fund.fund_code
    name = (
        fund.get("fund_name", code) if isinstance(fund, dict) else getattr(fund, "fund_name", code)
    )
    fund_type = (
        fund.get("fund_type", "") if isinstance(fund, dict) else getattr(fund, "fund_type", "")
    )
    sector = fund.get("sector", "") if isinstance(fund, dict) else getattr(fund, "sector", "")
    risk_level = (
        fund.get("risk_level", "") if isinstance(fund, dict) else getattr(fund, "risk_level", "")
    )
    risks = default_risk_limits(fund_type)
    goal, horizon = TYPE_GOAL_DEFAULTS.get((fund_type or "").strip(), TYPE_GOAL_DEFAULTS["其它"])
    return {
        "fund_code": code,
        "fund_name": name,
        "fund_type": fund_type,
        "sector": sector,
        "risk_level": risk_level,
        "goal": goal,
        "horizon_years": horizon,
        "budget_amount": 1000.0,
        "cadence": "month",
        **risks,
        "note": "",
        "created_at": "",
        "updated_at": "",
    }


def validate_strategy_config(cfg: dict[str, Any]) -> dict[str, Any]:
    """校验并规范化策略字段；不合法时抛 ``StrategyValidationError``。"""
    if "fund_code" in cfg:
        code = cfg["fund_code"]
        if not isinstance(code, str) or _valid_fund_code(code) != code:
            raise StrategyValidationError("fund_code 必须为 6 位数字")
    goal = cfg.get("goal")
    if goal not in GOALS:
        raise StrategyValidationError(f"goal 仅支持 {', '.join(GOALS)}")
    cadence = cfg.get("cadence")
    if cadence not in CADENCES:
        raise StrategyValidationError(f"cadence 仅支持 {', '.join(CADENCES)}")

    horizon = _number(cfg.get("horizon_years"), "horizon_years")
    if not 0.5 <= horizon <= 30:
        raise StrategyValidationError("horizon_years 必须在 0.5–30 年之间")
    budget = _number(cfg.get("budget_amount"), "budget_amount")
    if not 0 < budget <= 100_000_000:
        raise StrategyValidationError("budget_amount 必须大于 0 且不超过 1 亿元")
    budget = round(budget, 2)
    if budget <= 0:
        raise StrategyValidationError("budget_amount 四舍五入到分后必须大于 0")

    max_dd = _number(cfg.get("max_drawdown_limit"), "max_drawdown_limit")
    if not 0 < max_dd <= 1:
        raise StrategyValidationError("max_drawdown_limit 必须在 (0, 1] 之间")
    max_vol = _number(cfg.get("max_volatility_limit"), "max_volatility_limit")
    if not 0 < max_vol <= 2:
        raise StrategyValidationError("max_volatility_limit 必须在 (0, 2] 之间")
    pause = _number(cfg.get("pause_drawdown"), "pause_drawdown")
    if not 0 < pause <= 1:
        raise StrategyValidationError("pause_drawdown 必须在 (0, 1] 之间")
    resume = _number(cfg.get("resume_drawdown"), "resume_drawdown")
    if not 0 <= resume < 1:
        raise StrategyValidationError("resume_drawdown 必须在 [0, 1) 之间")
    if resume >= pause:
        raise StrategyValidationError("恢复线必须低于暂停线")
    if pause >= max_dd:
        raise StrategyValidationError("暂停线必须低于最大回撤上限")

    note = cfg.get("note", "")
    if note is None:
        note = ""
    if not isinstance(note, str):
        raise StrategyValidationError("note 必须为字符串")
    note = note.strip()
    if len(note) > 200:
        raise StrategyValidationError("note 最多 200 字")

    return {
        **cfg,
        "goal": goal,
        "cadence": cadence,
        "horizon_years": horizon,
        "budget_amount": budget,
        "max_drawdown_limit": max_dd,
        "max_volatility_limit": max_vol,
        "pause_drawdown": pause,
        "resume_drawdown": resume,
        "note": note,
    }


def _fund_or_raise(fund_code: str) -> Any:
    fund = db.get_fund(fund_code)
    if fund is None:
        raise StrategyNotFoundError(f"基金 {fund_code} 不存在，请先添加基金或更新基金信息")
    return fund


def get_strategy_defaults(fund_code: str) -> dict[str, Any]:
    """返回某基金的默认策略配置，不保存。"""
    code = _valid_fund_code(fund_code)
    fund = _fund_or_raise(code)
    return default_strategy_config(fund)


def get_strategy(fund_code: str) -> dict[str, Any] | None:
    """读取已保存策略（含基金名称/类型），不存在返回 None。"""
    return db.get_fund_strategy(_valid_fund_code(fund_code))


def get_strategy_or_raise(fund_code: str) -> dict[str, Any]:
    code = _valid_fund_code(fund_code)
    strategy = db.get_fund_strategy(code)
    if strategy is None:
        raise StrategyNotFoundError(f"基金 {code} 尚未配置策略")
    return strategy


def save_strategy(fund_code: str, payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """创建或更新单只基金策略，返回 ``(完整配置, 是否新建)``。

    更新的语义是局部合并：请求中省略（或显式为 None）的字段保留原值；
    创建时省略的字段取基金类型默认值。更新只读写该 ``fund_code`` 的行。
    """
    code = _valid_fund_code(fund_code)
    if not isinstance(payload, dict):
        raise StrategyValidationError("策略参数必须为对象")
    if "fund_code" in payload and str(payload["fund_code"]) != code:
        raise StrategyValidationError("请求体 fund_code 与路径不一致")
    unknown = set(payload) - set(STRATEGY_FIELDS) - {"fund_code"}
    if unknown:
        raise StrategyValidationError(f"未知策略字段: {', '.join(sorted(unknown))}")

    fund = _fund_or_raise(code)
    existing = db.get_fund_strategy(code)
    base = dict(existing) if existing else default_strategy_config(fund)
    merged = {name: base.get(name) for name in STRATEGY_FIELDS}
    for name in STRATEGY_FIELDS:
        if name in payload and payload[name] is not None:
            merged[name] = payload[name]
    merged["fund_code"] = code
    normalized = validate_strategy_config(merged)
    db.upsert_fund_strategy(normalized)
    saved = get_strategy_or_raise(code)
    return saved, existing is None


def delete_strategy(fund_code: str) -> bool:
    code = _valid_fund_code(fund_code)
    return db.delete_fund_strategy(code)


# ---------------------------------------------------------------------------
# 当前判断
# ---------------------------------------------------------------------------
def _empty_metrics() -> dict[str, Any]:
    return {
        "latest_nav": None,
        "latest_nav_date": "",
        "data_points": 0,
        "lookback_bars": LOOKBACK_BARS,
        "lookback_points": 0,
        "data_start": "",
        "data_end": "",
        "lookback_start": "",
        "drawdown_from_high": None,
        "trailing_max_drawdown": None,
        "annualized_volatility": None,
        "period_return": None,
        "stale_days": None,
    }


def _compute_metrics(bars: list[dict], as_of: str) -> dict[str, Any]:
    """从已按日期升序、且不超过 as_of 的净值行计算指标。"""
    if not bars:
        return _empty_metrics()
    window = bars[-LOOKBACK_BARS:]
    values = pd.Series([float(row["nav"]) for row in window])
    latest_nav = float(values.iloc[-1])
    peak = float(values.max())
    enough = len(window) >= MIN_HISTORY_BARS
    drawdown = latest_nav / peak - 1.0 if enough else None
    max_dd = risk.calculate_max_drawdown(values) if enough else None
    vol = risk.calculate_volatility(values, annualize=True) if enough else None
    first_nav = float(values.iloc[0])
    period_return = latest_nav / first_nav - 1.0 if len(window) >= 2 else None
    latest_date = window[-1]["date"]
    stale_days = max(
        0, (_parse_iso_date(as_of, "as_of") - _parse_iso_date(latest_date, "date")).days
    )

    def _ratio(value: float | None) -> float | None:
        # 消除除法的浮点尾差，不按界面展示精度舍入后再判断阈值。
        return round(float(value), 14) if value is not None and math.isfinite(value) else None

    return {
        "latest_nav": round(latest_nav, 4),
        "latest_nav_date": latest_date,
        "data_points": len(bars),
        "lookback_bars": LOOKBACK_BARS,
        "lookback_points": len(window),
        "data_start": bars[0]["date"],
        "data_end": latest_date,
        "lookback_start": window[0]["date"],
        "drawdown_from_high": _ratio(drawdown),
        "trailing_max_drawdown": _ratio(max_dd),
        "annualized_volatility": float(vol) if vol is not None and math.isfinite(vol) else None,
        "period_return": _ratio(period_return),
        "stale_days": stale_days,
    }


def _condition(
    key: str,
    actual: float | int | None,
    threshold: float | int,
    unit: str,
    status: str,
) -> dict[str, Any]:
    return {
        "key": key,
        "actual": actual,
        "threshold": threshold,
        "unit": unit,
        "status": status,
    }


def _evaluate_bars(cfg: dict[str, Any], bars: list[dict], as_of: str) -> dict[str, Any]:
    """在已清洗、且所有日期均不晚于 as_of 的净值行上执行判断。"""
    metrics = _compute_metrics(bars, as_of)
    count = metrics["data_points"]
    max_dd = metrics["trailing_max_drawdown"]
    vol = metrics["annualized_volatility"]
    drawdown = metrics["drawdown_from_high"]
    stale_days = metrics["stale_days"]
    drawdown_mag = abs(drawdown) if drawdown is not None else None
    max_dd_mag = abs(max_dd) if max_dd is not None else None
    limit_dd = float(cfg["max_drawdown_limit"])
    limit_vol = float(cfg["max_volatility_limit"])
    pause = float(cfg["pause_drawdown"])
    resume = float(cfg["resume_drawdown"])

    history_ok = count >= MIN_HISTORY_BARS
    fresh_ok = stale_days is not None and stale_days <= STALE_AFTER_DAYS
    dd_breached = max_dd_mag is not None and max_dd_mag > limit_dd
    vol_breached = vol is not None and vol > limit_vol
    pause_hit = drawdown_mag is not None and drawdown_mag >= pause
    resume_met = drawdown_mag is not None and drawdown_mag <= resume
    watch_zone = drawdown_mag is not None and drawdown_mag > resume and drawdown_mag < pause

    def _status(ok: bool, *, missing: bool = False, watch: bool = False) -> str:
        if missing:
            return "missing"
        if watch:
            return "watch"
        return "ok" if ok else "triggered"

    conditions = [
        _condition(
            "history",
            count,
            MIN_HISTORY_BARS,
            "count",
            _status(history_ok, missing=not history_ok),
        ),
        _condition(
            "freshness",
            stale_days,
            STALE_AFTER_DAYS,
            "days",
            _status(fresh_ok, missing=stale_days is None),
        ),
        _condition(
            "max_drawdown",
            max_dd_mag,
            limit_dd,
            "ratio",
            _status(not dd_breached, missing=max_dd_mag is None),
        ),
        _condition(
            "volatility",
            vol,
            limit_vol,
            "ratio",
            _status(not vol_breached, missing=vol is None),
        ),
        _condition(
            "pause_drawdown",
            drawdown_mag,
            pause,
            "ratio",
            _status(not pause_hit, missing=drawdown_mag is None),
        ),
        _condition(
            "resume_drawdown",
            drawdown_mag,
            resume,
            "ratio",
            _status(resume_met, missing=drawdown_mag is None, watch=not resume_met),
        ),
    ]

    missing: list[str] = []
    if count == 0:
        missing.append("nav_history")
    elif not history_ok:
        missing.append("history_bars")
    if stale_days is not None and not fresh_ok:
        missing.append("fresh_nav")

    params: dict[str, Any] = {}
    if count == 0:
        action, code = ACTION_REVIEW, "no_data"
        reason = "尚无可用净值，无法判断；请先更新该基金净值。"
    elif not history_ok:
        action, code = ACTION_REVIEW, "insufficient_history"
        params = {"count": count, "min": MIN_HISTORY_BARS}
        reason = (
            f"有效净值仅 {count} 个，少于 {MIN_HISTORY_BARS} 个，"
            "无法可靠计算回撤与波动率；暂不新增定投，先补充净值。"
        )
    elif not fresh_ok:
        action, code = ACTION_REVIEW, "stale_nav"
        params = {
            "date": metrics["latest_nav_date"],
            "days": stale_days,
            "threshold": STALE_AFTER_DAYS,
        }
        reason = (
            f"最新净值日期为 {metrics['latest_nav_date']}，距评估日 {stale_days} 天，"
            f"超过 {STALE_AFTER_DAYS} 天；数据可能过期，请复核后再定投。"
        )
    elif dd_breached:
        action, code = ACTION_REVIEW, "risk_drawdown_exceeded"
        params = {"value": max_dd_mag, "limit": limit_dd, "window": LOOKBACK_BARS}
        reason = (
            f"近 {LOOKBACK_BARS} 个净值日最大回撤 {_pct(max_dd_mag or 0)}，"
            f"超过风险上限 {_pct(limit_dd)}；先复核风险承受能力与配置，不新增定投。"
        )
    elif vol_breached:
        action, code = ACTION_REVIEW, "risk_volatility_exceeded"
        params = {"value": vol, "limit": limit_vol, "window": LOOKBACK_BARS}
        reason = (
            f"年化波动率 {_pct(vol or 0)}，超过风险上限 {_pct(limit_vol)}；"
            "先复核风险承受能力与配置，不新增定投。"
        )
    elif pause_hit:
        action, code = ACTION_PAUSE, "drawdown_pause"
        params = {
            "drawdown": drawdown_mag,
            "pause": pause,
            "resume": resume,
            "window": LOOKBACK_BARS,
        }
        reason = (
            f"自近 {LOOKBACK_BARS} 个净值日高点回撤 {_pct(drawdown_mag or 0)}，"
            f"达到暂停线 {_pct(pause)}；暂停新增定投，等待回撤回落至恢复线 "
            f"{_pct(resume)} 以内。"
        )
    elif watch_zone:
        action, code = ACTION_REVIEW, "drawdown_watch"
        params = {
            "drawdown": drawdown_mag,
            "pause": pause,
            "resume": resume,
            "window": LOOKBACK_BARS,
        }
        reason = (
            f"自高点回撤 {_pct(drawdown_mag or 0)}，介于恢复线 {_pct(resume)} "
            f"与暂停线 {_pct(pause)} 之间；暂缓新增定投，等待恢复。"
        )
    elif drawdown_mag is None or max_dd_mag is None or vol is None:
        action, code = ACTION_REVIEW, "insufficient_metrics"
        params = {"window": LOOKBACK_BARS}
        reason = "关键风险指标不可用，暂不新增定投，先补充净值。"
    else:
        action, code = ACTION_DCA, "dca_ok"
        params = {
            "drawdown": drawdown_mag,
            "pause": pause,
            "resume": resume,
            "window": LOOKBACK_BARS,
        }
        reason = (
            f"自高点回撤 {_pct(drawdown_mag)}，不高于恢复线 {_pct(resume)}，"
            f"且近 {LOOKBACK_BARS} 日最大回撤与年化波动率均在风险上限内；可按计划定投。"
        )

    return {
        "as_of": as_of,
        "action": action,
        "code": code,
        "reason": reason,
        "params": params,
        "missing_data": missing,
        "conditions": conditions,
        "metrics": metrics,
    }


def evaluate_config(
    cfg: dict[str, Any],
    rows: list[Any],
    as_of: str | None = None,
) -> dict[str, Any]:
    """纯函数：给定策略配置和净值行，计算截至 as_of 的判断。

    ``rows`` 可包含 as_of 之后的净值，但会被过滤；不会联网或写库。
    """
    eval_date = as_of if as_of is not None else _local_today()
    _parse_iso_date(eval_date, "as_of")
    normalized = validate_strategy_config(cfg)
    cleaned = backtest.clean_nav_rows(rows, None, eval_date)
    return _evaluate_bars(normalized, cleaned, eval_date)


def _load_positions() -> list[Any] | None:
    """空列表表示无持仓，None 表示读取失败；失败不应阻断策略判断。"""
    try:
        return analysis.calculate_positions()
    except Exception:  # noqa: BLE001
        logger.warning("strategy: 读取持仓上下文失败", exc_info=True)
        return None


def get_position_context(
    fund_code: str,
    positions: list[Any] | None = None,
) -> dict[str, Any] | None:
    """该基金当前跨渠道合计持仓；仅作为判断背景，不参与触发。"""
    code = _valid_fund_code(fund_code)
    if positions is None:
        positions = _load_positions()
        if positions is None:
            return None
    matched = [p for p in positions if p.fund_code == code and p.is_open]
    if not matched:
        return None
    shares = sum(float(p.held_shares) for p in matched)
    market_value = sum(float(p.market_value) for p in matched)
    total_cost = sum(float(p.total_cost) for p in matched)
    unrealized = sum(float(p.unrealized_pnl) for p in matched)
    weight = sum(float(p.weight) for p in matched)
    latest_dates = [p.latest_date for p in matched if p.latest_date]
    return {
        "held": True,
        "shares": round(shares, 4),
        "market_value": round(market_value, 2),
        "total_cost": round(total_cost, 2),
        "unrealized_pnl": round(unrealized, 2),
        "return_rate": round(unrealized / total_cost, 6) if total_cost > 0 else None,
        "weight": round(weight, 6),
        "latest_nav_date": max(latest_dates) if latest_dates else None,
    }


def _detail_from_config(
    cfg: dict[str, Any],
    positions: list[Any] | None,
    as_of: str | None = None,
) -> dict[str, Any]:
    eval_date = as_of or _local_today()
    rows = db.get_nav_history(cfg["fund_code"])
    evaluation = evaluate_config(cfg, rows, eval_date)
    position = get_position_context(cfg["fund_code"], positions) if positions is not None else None
    return {
        "strategy": cfg,
        "evaluation": evaluation,
        "position": position,
        "position_available": positions is not None,
    }


def _checked_as_of(as_of: str | None) -> str | None:
    if as_of is None:
        return None
    value = str(as_of).strip()
    _parse_iso_date(value, "as_of")
    if value > _local_today():
        raise StrategyValidationError("as_of 不能晚于今天")
    return value


def get_strategy_detail(fund_code: str, as_of: str | None = None) -> dict[str, Any]:
    """当前（或指定历史日期）的策略详情；未配置抛 StrategyNotFoundError。"""
    code = _valid_fund_code(fund_code)
    strategy = get_strategy_or_raise(code)
    checked = _checked_as_of(as_of)
    return _detail_from_config(strategy, _load_positions(), checked)


def list_strategy_details() -> list[dict[str, Any]]:
    configs = db.get_fund_strategies()
    positions = _load_positions() if configs else []
    return [_detail_from_config(cfg, positions) for cfg in configs]


# ---------------------------------------------------------------------------
# 历史回测
# ---------------------------------------------------------------------------
def _resolve_window(
    cfg: dict[str, Any], start_date: str | None, end_date: str | None
) -> tuple[str, str]:
    """解析回测区间；省略时按最新净值日与策略期限推算。"""
    if end_date is not None:
        end = _parse_iso_date(end_date, "end_date")
    else:
        latest = db.get_nav_history_tail(cfg["fund_code"], 1)
        end = (
            _parse_iso_date(latest[0]["date"], "date")
            if latest
            else _parse_iso_date(_local_today(), "end_date")
        )
    if start_date is not None:
        start = _parse_iso_date(start_date, "start_date")
    else:
        days = int(round(float(cfg["horizon_years"]) * 365))
        if days >= end.toordinal():
            raise StrategyValidationError("按持有期限推算的开始日期超出范围")
        start = end - dt.timedelta(days=max(days, 1))
    if start >= end:
        raise StrategyValidationError("回测起始日期必须早于结束日期")
    if (end - start).days > MAX_BACKTEST_DAYS:
        raise StrategyValidationError(f"回测跨度不能超过 {MAX_BACKTEST_DAYS} 天")
    if start.toordinal() <= WARMUP_DAYS or end.year == dt.date.max.year:
        raise StrategyValidationError("回测日期超出预热或计划日期计算范围")
    return start.isoformat(), end.isoformat()


def _load_rows(
    code: str,
    end_date: str,
    warmup_start: str,
    nav_provider: Callable[[str, str, str], tuple[list[dict], str]] | None,
) -> tuple[list[dict], str]:
    provider = nav_provider or backtest.readonly_nav_rows
    rows, source = provider(code, warmup_start, end_date)
    cleaned = backtest.clean_nav_rows(rows, warmup_start, end_date)
    if not cleaned:
        source = "none"
    return cleaned, source


def _fee_rates_for(code: str, fee_rates: fetch_fund.FeeRates | None) -> fetch_fund.FeeRates:
    if fee_rates is not None:
        if fee_rates.fund_code != code:
            raise StrategyValidationError("费率表与基金代码不一致")
        return fee_rates
    try:
        return fetch_fund.fetch_fund_fee_rates(code)
    except Exception as exc:  # noqa: BLE001
        logger.warning("strategy: 获取费率失败 %s", code, exc_info=True)
        return fetch_fund.FeeRates(fund_code=code, ok=False, message=str(exc))


def _strategy_caveats(fee_rates: fetch_fund.FeeRates) -> list[str]:
    return [
        "策略回测只模拟按规则新增定投、暂停与复核，不模拟主动卖出、止盈止损、"
        "分红、拆分与红利再投资，仅使用单位净值。",
        "回测为历史模拟，不代表未来收益，也不构成投资建议；实际交易由用户决定并执行。",
        "最大回撤与夏普比率基于投入后的市值曲线，定投现金流会影响可比性。",
        *backtest._fee_caveats(fee_rates),
    ]


def _fee_note(fee_rates: fetch_fund.FeeRates) -> str:
    if not fee_rates.ok:
        return FEE_NOTE_BASE + "本次未能取得费率表，申购费与赎回费均按 0 计，实际费用可能更高。"
    missing = []
    if not fee_rates.purchase:
        missing.append("申购费")
    if not fee_rates.redemption:
        missing.append("赎回费")
    if missing:
        return FEE_NOTE_BASE + f"本次未取得{'、'.join(missing)}率，相应费用按 0 计。"
    return FEE_NOTE_BASE


def _strategy_extras(
    counts: dict[str, int],
    *,
    warmup_bars: int,
    warmup_start: str,
    fee_rates: fetch_fund.FeeRates,
    missing_data: list[str],
) -> dict[str, Any]:
    return {
        "scheduled_periods": sum(counts.values()),
        "executed_periods": counts["dca"],
        "paused_periods": counts["pause"],
        "review_periods": counts["review"],
        "no_nav_periods": counts["no_nav"],
        "duplicate_periods": counts["duplicate"],
        "action_counts": dict(counts),
        "warmup_bars": warmup_bars,
        "warmup_start": warmup_start,
        "fee_note": _fee_note(fee_rates),
        "nav_confirmation": NAV_CONFIRMATION,
        "decision_data_rule": DECISION_DATA_RULE,
        "assumptions": list(ASSUMPTIONS),
        "missing_data": sorted(set(missing_data)),
    }


def _empty_counts() -> dict[str, int]:
    return {ACTION_DCA: 0, ACTION_PAUSE: 0, ACTION_REVIEW: 0, "no_nav": 0, "duplicate": 0}


def _result_dict(result: BacktestResult, fee_rates: fetch_fund.FeeRates) -> dict[str, Any]:
    payload = result.to_dict()
    # 不能把部分费率缺失视为完整，也不能为此丢掉仍可用的另一类费率。
    payload["fee_ok"] = bool(fee_rates.ok and fee_rates.purchase and fee_rates.redemption)
    if result.status == "failed":
        # 失败结果保留计划明细和失败原因，不把模型的默认零值当作实际业绩。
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
            payload[key] = None
    return payload


def _failed_strategy_result(
    cfg: dict[str, Any],
    fund_name: str,
    start_date: str,
    end_date: str,
    *,
    code: str,
    message: str,
    data_source: str,
    rows: list[dict],
    caveats: list[str],
    fee_rates: fetch_fund.FeeRates,
    counts: dict[str, int],
    warmup_bars: int,
    warmup_start: str,
    periods_detail: list[dict] | None = None,
    missing_data: list[str] | None = None,
) -> dict[str, Any]:
    result = BacktestResult(
        fund_code=cfg["fund_code"],
        fund_name=fund_name,
        strategy="strategy",
        period_start=start_date,
        period_end=end_date,
        cadence=cfg["cadence"],
        amount_per_period=round(float(cfg["budget_amount"]), 2),
        status="failed",
        code=code,
        message=message,
        data_source=data_source,
        data_start=rows[0]["date"] if rows else "",
        data_end=rows[-1]["date"] if rows else "",
        valuation_date=rows[-1]["date"] if rows else "",
        skipped_periods=sum(counts.values()),
        fee_ok=bool(fee_rates.ok),
        curve=[],
        periods_detail=periods_detail or [],
        caveats=caveats,
    )
    payload = _result_dict(result, fee_rates)
    payload.update(
        _strategy_extras(
            counts,
            warmup_bars=warmup_bars,
            warmup_start=warmup_start,
            fee_rates=fee_rates,
            missing_data=missing_data or [],
        )
    )
    return payload


def _make_comparisons(
    cfg: dict[str, Any],
    fund_name: str,
    rows: list[dict],
    start_date: str,
    end_date: str,
    fee_rates: fetch_fund.FeeRates,
    data_source: str,
) -> dict[str, Any]:
    """同期普通定投 + 一次性投入对照，数据切片与策略回测区间一致。"""
    interval_rows = backtest.clean_nav_rows(rows, start_date, end_date)
    if len(interval_rows) < 2:
        return {"dca": None, "lumpsum": None}
    nav_dates = [row["date"] for row in interval_rows]
    navs = pd.Series({row["date"]: float(row["nav"]) for row in interval_rows}, index=nav_dates)
    dca = backtest._run_dca(
        cfg["fund_code"],
        fund_name,
        nav_dates,
        navs,
        start_date,
        end_date,
        float(cfg["budget_amount"]),
        cfg["cadence"],
        fee_rates,
        data_source,
    )
    if dca.status == "failed" or dca.invested_capital <= 0:
        return {"dca": None, "lumpsum": None}
    lump = backtest._run_lumpsum(
        cfg["fund_code"],
        fund_name,
        nav_dates,
        navs,
        start_date,
        end_date,
        dca.invested_capital,
        fee_rates,
        data_source,
    )
    return {
        "dca": _result_dict(dca, fee_rates),
        "lumpsum": _result_dict(lump, fee_rates) if lump.status != "failed" else None,
    }


def _simulate(
    cfg: dict[str, Any],
    fund_name: str,
    rows: list[dict],
    start_date: str,
    end_date: str,
    planned_dates: list[str],
    fee_rates: fetch_fund.FeeRates,
    data_source: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    caveats = _strategy_caveats(fee_rates)
    warmup_rows = [row for row in rows if row["date"] < start_date]
    warmup_bars = len(warmup_rows)
    warmup_start = warmup_rows[0]["date"] if warmup_rows else ""
    counts = _empty_counts()
    rate = float(cfg["budget_amount"])
    cadence = cfg["cadence"]

    interval_rows = rows[warmup_bars:]
    # 只有预热数据时没有可执行期；预热净值不计入区间的最少两条要求。
    if not rows or len(interval_rows) == 1:
        result = _failed_strategy_result(
            cfg,
            fund_name,
            start_date,
            end_date,
            code="insufficient_nav",
            message="回测区间内有效净值少于 2 个（不含预热数据）",
            data_source=data_source,
            rows=interval_rows,
            caveats=caveats,
            fee_rates=fee_rates,
            counts=counts,
            warmup_bars=warmup_bars,
            warmup_start=warmup_start,
            missing_data=["nav_history"],
        )
        return result, {"dca": None, "lumpsum": None}
    if not planned_dates or not interval_rows:
        result = _failed_strategy_result(
            cfg,
            fund_name,
            start_date,
            end_date,
            code="no_periods",
            message="请求区间内没有可执行的计划扣款日",
            data_source=data_source,
            rows=interval_rows,
            caveats=caveats,
            fee_rates=fee_rates,
            counts=counts,
            warmup_bars=warmup_bars,
            warmup_start=warmup_start,
        )
        return result, {"dca": None, "lumpsum": None}

    nav_dates = [row["date"] for row in rows]
    navs = pd.Series({row["date"]: float(row["nav"]) for row in rows}, index=nav_dates)
    share_delta = pd.Series(0.0, index=nav_dates)
    cost_delta = pd.Series(0.0, index=nav_dates)
    purchase_fee = backtest._purchase_fee_from_rates(fee_rates, rate)
    lots: list[tuple[str, float]] = []
    used_nav_dates: set[str] = set()
    periods_detail: list[dict[str, Any]] = []
    missing_seen: set[str] = set()
    total_invested = 0.0
    total_fees = 0.0
    cumulative_shares = 0.0

    for planned in planned_dates:
        idx = backtest._resolve_nav_date(nav_dates, planned)
        if idx is None or nav_dates[idx] < start_date:
            counts["no_nav"] += 1
            periods_detail.append(
                {
                    "planned_date": planned,
                    "actual_date": "",
                    "action": "no_nav",
                    "code": "no_nav",
                    "reason": "计划扣款日之后没有可用净值，未执行。",
                    "nav": None,
                    "amount": 0.0,
                    "fee": 0.0,
                    "invested": 0.0,
                    "shares": 0.0,
                    "cumulative_shares": round(cumulative_shares, 4),
                    "cumulative_invested": round(total_invested, 2),
                    "decision_data_end": "",
                    "data_points": 0,
                    "drawdown_from_high": None,
                    "trailing_max_drawdown": None,
                    "annualized_volatility": None,
                }
            )
            continue
        actual_date = nav_dates[idx]
        actual_nav = float(navs.iloc[idx])
        if actual_date in used_nav_dates:
            counts["duplicate"] += 1
            periods_detail.append(
                {
                    "planned_date": planned,
                    "actual_date": actual_date,
                    "action": "duplicate",
                    "code": "duplicate_nav_date",
                    "reason": "该净值日已执行更早的计划期，未重复买入。",
                    "nav": round(actual_nav, 4),
                    "amount": 0.0,
                    "fee": 0.0,
                    "invested": 0.0,
                    "shares": 0.0,
                    "cumulative_shares": round(cumulative_shares, 4),
                    "cumulative_invested": round(total_invested, 2),
                    "decision_data_end": "",
                    "data_points": 0,
                    "drawdown_from_high": None,
                    "trailing_max_drawdown": None,
                    "annualized_volatility": None,
                }
            )
            continue

        # 关键防未来数据：决策只看到确认净值日之前的已确认净值。
        decision_rows = rows[:idx]
        evaluation = _evaluate_bars(cfg, decision_rows, actual_date)
        missing_seen.update(evaluation["missing_data"])
        metrics = evaluation["metrics"]
        action = evaluation["action"]
        if action == ACTION_DCA:
            fee = purchase_fee
            invested = rate - fee
            shares = invested / actual_nav if actual_nav > 0 else 0.0
            share_delta.iloc[idx] += shares
            cost_delta.iloc[idx] += rate
            lots.append((actual_date, shares))
            used_nav_dates.add(actual_date)
            total_fees += fee
            total_invested += rate
            cumulative_shares += shares
            counts[ACTION_DCA] += 1
        else:
            fee = 0.0
            invested = 0.0
            shares = 0.0
            counts[action] += 1

        periods_detail.append(
            {
                "planned_date": planned,
                "actual_date": actual_date,
                "action": action,
                "code": evaluation["code"],
                "reason": evaluation["reason"],
                "nav": round(actual_nav, 4),
                "amount": round(rate, 2) if action == ACTION_DCA else 0.0,
                "fee": round(fee, 2),
                "invested": round(invested, 2),
                "shares": round(shares, 4),
                "cumulative_shares": round(cumulative_shares, 4),
                "cumulative_invested": round(total_invested, 2),
                "decision_data_end": metrics["latest_nav_date"],
                "data_points": metrics["data_points"],
                "drawdown_from_high": metrics["drawdown_from_high"],
                "trailing_max_drawdown": metrics["trailing_max_drawdown"],
                "annualized_volatility": metrics["annualized_volatility"],
            }
        )

    if counts[ACTION_DCA] == 0:
        message = (
            "该区间内没有计划期触发定投（"
            f"暂停 {counts['pause']} 期、复核 {counts['review']} 期、"
            f"无净值 {counts['no_nav']} 期、重复 {counts['duplicate']} 期）；"
            "不输出收益指标。"
        )
        result = _failed_strategy_result(
            cfg,
            fund_name,
            start_date,
            end_date,
            code="no_investments",
            message=message,
            data_source=data_source,
            rows=rows,
            caveats=caveats,
            fee_rates=fee_rates,
            counts=counts,
            warmup_bars=warmup_bars,
            warmup_start=warmup_start,
            periods_detail=periods_detail,
            missing_data=sorted(missing_seen),
        )
        return result, _make_comparisons(
            cfg, fund_name, rows, start_date, end_date, fee_rates, data_source
        )

    valuation_date = nav_dates[-1]
    final_nav = float(navs.iloc[-1])
    final_value = cumulative_shares * final_nav
    redemption_fee = backtest._calc_redemption_fee_simulated(
        lots, valuation_date, final_nav, fee_rates
    )
    net_final_value = round(final_value - redemption_fee, 2)
    total_fees = round(total_fees + redemption_fee, 2)
    total_return = (net_final_value - total_invested) / total_invested if total_invested else 0.0
    cashflows = [
        (_parse_iso_date(p["actual_date"], "actual_date"), -p["amount"])
        for p in periods_detail
        if p["action"] == ACTION_DCA
    ]
    cashflows.append((_parse_iso_date(valuation_date, "valuation_date"), net_final_value))
    # 若直到估值日才首次获准投入，现金流没有时间跨度，无法定义年化收益。
    annualized = xirr(cashflows) if cashflows[0][0] < cashflows[-1][0] else None
    curve = backtest._build_curve(nav_dates, navs, share_delta, cost_delta)
    value_series = pd.Series([point["value"] for point in curve])
    max_dd = risk.calculate_max_drawdown(value_series)
    sharpe = backtest._calc_sharpe(annualized, curve)

    coverage_misses = counts["no_nav"] + counts["duplicate"]
    status = "partial" if coverage_misses else "ok"
    code = "partial_coverage" if coverage_misses else ""
    message = ""
    if coverage_misses:
        message = f"{coverage_misses} 个计划期无可用净值或与已执行期落在同一净值日，未执行"
        caveats = [
            *caveats,
            "部分计划期因净值未覆盖或与已执行期落在同一净值日而未执行，实际投入低于完整计划。",
        ]

    result = BacktestResult(
        fund_code=cfg["fund_code"],
        fund_name=fund_name,
        strategy="strategy",
        period_start=start_date,
        period_end=end_date,
        cadence=cadence,
        amount_per_period=round(rate, 2),
        total_periods=counts[ACTION_DCA],
        invested_capital=round(total_invested, 2),
        total_fees=total_fees,
        final_value=round(final_value, 2),
        redemption_fee=round(redemption_fee, 2),
        net_final_value=net_final_value,
        total_return=round(total_return, 4),
        annualized_return=round(annualized, 4) if annualized is not None else None,
        max_drawdown=round(max_dd, 4) if max_dd is not None else None,
        sharpe_ratio=round(sharpe, 4) if sharpe is not None else None,
        curve=curve,
        periods_detail=periods_detail,
        status=status,
        code=code,
        message=message,
        data_source=data_source,
        data_start=rows[0]["date"],
        data_end=rows[-1]["date"],
        valuation_date=valuation_date,
        skipped_periods=sum(counts.values()) - counts[ACTION_DCA],
        fee_ok=bool(fee_rates.ok),
        caveats=caveats,
    )
    payload = _result_dict(result, fee_rates)
    payload.update(
        _strategy_extras(
            counts,
            warmup_bars=warmup_bars,
            warmup_start=warmup_start,
            fee_rates=fee_rates,
            missing_data=sorted(missing_seen),
        )
    )
    return payload, _make_comparisons(
        cfg, fund_name, interval_rows, start_date, end_date, fee_rates, data_source
    )


def run_strategy_backtest(
    fund_code: str,
    start_date: str | None = None,
    end_date: str | None = None,
    *,
    nav_provider: Callable[[str, str, str], tuple[list[dict], str]] | None = None,
    fee_rates: fetch_fund.FeeRates | None = None,
) -> dict[str, Any]:
    """运行单只基金的策略回测，返回策略结果与同期定投/一次性投入对照。

    ``nav_provider`` 可注入只读数据提供器，返回 ``(净值行, 数据来源)``；
    未提供时复用只读回测数据源，缺失时仅在内存补齐，不写正式净值库。
    本函数不写交易、定投计划、提醒或提案。
    """
    code = _valid_fund_code(fund_code)
    cfg = validate_strategy_config(get_strategy_or_raise(code))
    start, end = _resolve_window(cfg, start_date, end_date)
    # 先限制日期跨度再生成计划，且在取数和构造逐期明细之前限制计划期数。
    planned_dates = backtest._generate_investment_dates(start, end, cfg["cadence"])
    if len(planned_dates) > MAX_PLANNED_PERIODS:
        raise StrategyValidationError(f"回测计划不能超过 {MAX_PLANNED_PERIODS} 期")
    warmup_start = (
        _parse_iso_date(start, "start_date") - dt.timedelta(days=WARMUP_DAYS)
    ).isoformat()
    rows, data_source = _load_rows(code, end, warmup_start, nav_provider)
    rates = _fee_rates_for(code, fee_rates)
    result, comparisons = _simulate(
        cfg, cfg.get("fund_name") or code, rows, start, end, planned_dates, rates, data_source
    )
    return {
        "ok": True,
        "fund_code": code,
        "fund_name": cfg.get("fund_name") or code,
        "strategy": cfg,
        "result": result,
        "comparisons": comparisons,
    }
