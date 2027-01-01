import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act, fireEvent, render, screen, within } from "@testing-library/react"
import type { BacktestResult, StrategyBacktestResponse, StrategyConfig, StrategyListItem } from "@/api/types"
import { LanguageProvider } from "@/i18n/LanguageContext"
import zh from "@/i18n/zh"
import Strategy from "./Strategy"

const mocks = vi.hoisted(() => ({
  getFunds: vi.fn(), getStrategies: vi.fn(), getStrategyDefaults: vi.fn(),
  saveStrategy: vi.fn(), deleteStrategy: vi.fn(), runStrategyBacktest: vi.fn(),
}))
vi.mock("@/api/client", () => ({ api: mocks }))

function config(code = "000001"): StrategyConfig {
  return {
    fund_code: code, fund_name: `Fund ${code}`, fund_type: "混合型", risk_level: "中风险", sector: "",
    goal: "balanced_growth", horizon_years: 3, budget_amount: 1000, cadence: "month",
    max_drawdown_limit: 0.3, max_volatility_limit: 0.3, pause_drawdown: 0.15, resume_drawdown: 0.07, note: "",
  }
}

function saved(code = "000001"): StrategyListItem {
  return {
    strategy: config(code), position: null, position_available: true,
    evaluation: {
      as_of: "2026-11-19", action: "review", code: "stale_nav", reason: "后端判断说明", params: {},
      missing_data: ["fresh_nav"],
      conditions: [
        { key: "history", actual: 120, threshold: 60, unit: "count", status: "ok" },
        { key: "freshness", actual: 12, threshold: 10, unit: "days", status: "triggered" },
        { key: "max_drawdown", actual: 0.18, threshold: 0.3, unit: "ratio", status: "ok" },
      ],
      metrics: {
        latest_nav: 1.2345, latest_nav_date: "2026-11-07", data_points: 120,
        lookback_bars: 252, lookback_points: 120, lookback_start: "2026-05-01",
        data_start: "2026-05-01", data_end: "2026-11-07",
        drawdown_from_high: -0.05, trailing_max_drawdown: -0.18, annualized_volatility: 0.22,
        period_return: 0.08, stale_days: 12,
      },
    },
  }
}

function benchmark(strategy: "dca" | "lumpsum", value: number): BacktestResult {
  return {
    fund_code: "000001", fund_name: "Fund 000001", strategy, period_start: "2025-01-01", period_end: "2025-03-31",
    cadence: "month", amount_per_period: 1000, total_periods: 3, invested_capital: 3000, total_fees: 2,
    final_value: value, redemption_fee: 0, net_final_value: value, total_return: (value - 3000) / 3000,
    annualized_return: null, max_drawdown: -0.08, sharpe_ratio: null, curve: [], periods_detail: [],
  }
}

function backtest(): StrategyBacktestResponse {
  return {
    ok: true, fund_code: "000001", strategy: config(),
    result: {
      fund_code: "000001", status: "ok", period_start: "2025-01-01", period_end: "2025-03-31",
      scheduled_periods: 3, action_counts: { dca: 2, pause: 1, review: 0, no_nav: 0, duplicate: 0 },
      invested_capital: 2000, net_final_value: 2100, total_fees: 3, total_return: 0.05,
      annualized_return: 0.23, max_drawdown: -0.06, sharpe_ratio: 1.15, fee_ok: true,
      fee_note: "测试费率说明", nav_confirmation: "顺延确认", decision_data_rule: "严格早于确认日",
      assumptions: ["测试假设"], caveats: ["历史模拟局限"],
      periods_detail: [{
        planned_date: "2025-01-01", actual_date: "2025-01-02", action: "dca", code: "dca_ok", reason: "服务端原因",
        nav: 1.0035, amount: 1000, fee: 1, invested: 999, shares: 995.52, cumulative_shares: 995.52,
        cumulative_invested: 1000, decision_data_end: "2024-12-31", data_points: 125,
        drawdown_from_high: -0.04, trailing_max_drawdown: -0.12, annualized_volatility: 0.19,
      }],
    },
    comparisons: { dca: benchmark("dca", 3100), lumpsum: benchmark("lumpsum", 3200) },
  }
}

const cashFlowCaveat = "最大回撤与夏普比率基于投入后的市值曲线，定投现金流会影响可比性。"

function noInvestments(): StrategyBacktestResponse {
  const response = backtest()
  response.result = {
    ...response.result, status: "failed", code: "no_investments", total_return: null,
    message: "区间内没有触发定投", caveats: [cashFlowCaveat], fee_ok: false,
    data_start: "2025-01-02", data_end: "2025-03-28", valuation_date: "2025-03-28", warmup_bars: 125,
    scheduled_periods: 1, action_counts: { dca: 0, pause: 1, review: 0, no_nav: 0, duplicate: 0 },
    periods_detail: [{
      planned_date: "2025-01-01", actual_date: "2025-01-02", action: "pause", code: "drawdown_pause",
      reason: "回撤达到暂停线，未执行。", nav: 1.0035, amount: 0, fee: 0, invested: 0, shares: 0,
      cumulative_shares: 0, cumulative_invested: 0, decision_data_end: "2024-12-31", data_points: 125,
      drawdown_from_high: -0.16, trailing_max_drawdown: -0.2, annualized_volatility: 0.19,
    }],
  }
  return response
}

function renderPage(items: StrategyListItem[] = [saved()]) {
  mocks.getStrategies.mockResolvedValue({ ok: true, items })
  render(<LanguageProvider><Strategy /></LanguageProvider>)
}

function change(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } })
}

async function click(name: string) {
  fireEvent.click(await screen.findByRole("button", { name }))
}

beforeEach(() => {
  for (const fn of Object.values(mocks)) fn.mockReset()
  mocks.getFunds.mockResolvedValue([config(), config("000002")])
  mocks.getStrategyDefaults.mockImplementation(async (code: string) => ({ ok: true, strategy: config(code) }))
  mocks.runStrategyBacktest.mockResolvedValue(backtest())
})

afterEach(() => { localStorage.removeItem("zfundpilot_lang") })

describe("Strategy", () => {
  it("从基金类型默认值创建策略，提交时保留前导零并把百分数换成小数", async () => {
    mocks.saveStrategy.mockResolvedValue({ ok: true, created: true, ...saved() })
    renderPage([])
    expect(await screen.findByText("保存后生成当前判断、条件证据与持仓背景。")).toBeInTheDocument()
    expect(mocks.getStrategyDefaults).toHaveBeenCalledWith("000001")
    expect(screen.getByLabelText("最大回撤上限（%）")).toHaveValue(30)
    expect(screen.getByLabelText("恢复定投回撤线（%）")).toHaveValue(7)
    expect(screen.queryByRole("button", { name: "运行回测" })).not.toBeInTheDocument()
    change("投资目标", "stable_income")
    change("定投频率", "biweek")
    change("每期定投预算（元）", "750")
    change("计划期限（年）", "2.5")
    change("年化波动率上限（%）", "22")
    change("暂停新增定投回撤线（%）", "12.5")
    change("恢复定投回撤线（%）", "4")
    change("备注", "长期闲钱")
    await click("保存策略")
    expect(mocks.saveStrategy).toHaveBeenCalledWith("000001", {
      goal: "stable_income", cadence: "biweek", horizon_years: 2.5, budget_amount: 750,
      max_drawdown_limit: 0.3, max_volatility_limit: 0.22, pause_drawdown: 0.125,
      resume_drawdown: 0.04, note: "长期闲钱",
    })
    expect(await screen.findByText("策略已创建，当前判断已生成。")).toBeInTheDocument()
    expect(screen.getByText("先复核")).toBeInTheDocument()
  })

  it("拒绝相等的阈值和空恢复线，允许恢复线为零；更新失败保留草稿", async () => {
    mocks.saveStrategy.mockRejectedValue(new Error("请重新检查预算"))
    renderPage()
    await screen.findByText("先复核")
    change("暂停新增定投回撤线（%）", "30")
    await click("保存策略")
    expect(screen.getByRole("alert")).toHaveTextContent("严格小于最大回撤上限")
    change("暂停新增定投回撤线（%）", "7")
    await click("保存策略")
    expect(screen.getByRole("alert")).toHaveTextContent("低于暂停线")
    change("恢复定投回撤线（%）", "")
    await click("保存策略")
    expect(mocks.saveStrategy).not.toHaveBeenCalled()
    change("恢复定投回撤线（%）", "0")
    await click("保存策略")
    expect(await screen.findByRole("alert")).toHaveTextContent("请重新检查预算")
    expect(screen.getByLabelText("恢复定投回撤线（%）")).toHaveValue(0)
  })

  it("按代码展示判断、过期原因、正回撤证据与带符号的指标、缺失项和持仓", async () => {
    const item = saved()
    item.position = { held: true, shares: 1000, market_value: 1234.5, total_cost: 1000, unrealized_pnl: 234.5,
      return_rate: 0.2345, weight: 0.1, latest_nav_date: "2026-11-07" }
    renderPage([item])
    expect(await screen.findByText("先复核")).toBeInTheDocument()
    expect(screen.getByText(/最新净值距评估日超过 10 个自然日，数据可能过期/)).toBeInTheDocument()
    expect(screen.getByText("近期确认净值（评估日前 10 天内）")).toBeInTheDocument()
    expect(screen.getByText("2026-11-19")).toBeInTheDocument()
    const evidence = within(screen.getByRole("table", { name: "条件证据" }))
    for (const text of ["18.00%", "30.00%", "12 天", "10 天", "已触发", "120 个"]) {
      expect(evidence.getByText(text)).toBeInTheDocument()
    }
    expect(screen.getByText("-18.00%")).toBeInTheDocument()
    expect(screen.getByText("¥1,234.50")).toBeInTheDocument()
    expect(mocks.getStrategyDefaults).not.toHaveBeenCalled()
  })

  it("全历史样本多于 252 个时单独展示观察窗口起点、实际样本数和窗口收益率", async () => {
    const item = saved()
    Object.assign(item.evaluation.metrics, {
      data_points: 700, data_start: "2024-01-02", lookback_points: 252, lookback_start: "2025-10-24",
    })
    item.evaluation.conditions[0].actual = 700
    renderPage([item])
    expect(await screen.findByText("观察窗口（近 252 个有效净值日）")).toBeInTheDocument()
    expect(screen.getByLabelText("全历史有效净值样本")).toHaveTextContent("700")
    expect(screen.getByLabelText("全历史样本区间")).toHaveTextContent("2024-01-02 – 2026-11-07")
    expect(screen.getByLabelText("窗口区间")).toHaveTextContent("2025-10-24 – 2026-11-07")
    expect(screen.getByLabelText("窗口样本数 / 上限")).toHaveTextContent("252/252")
    expect(screen.getByLabelText("窗口收益率")).toHaveTextContent("8.00%")
    expect(screen.getByLabelText("窗口内自高点回撤")).toHaveTextContent("-5.00%")
  })

  it("无法读取持仓不等同于无持仓，仍显示当前判断", async () => {
    renderPage([{ ...saved(), position_available: false }])
    expect(await screen.findByText("持仓数据暂不可用")).toBeInTheDocument()
    expect(screen.queryByText("未持有该基金")).not.toBeInTheDocument()
    expect(screen.getByText("先复核")).toBeInTheDocument()
    expect(screen.getByLabelText("窗口样本数 / 上限")).toHaveTextContent("120/252")
  })

  it.each(["0.004", "100000001"])("禁止保存分位舍入后为零或超过上限的预算 %s", async (amount) => {
    renderPage()
    await screen.findByText("先复核")
    change("每期定投预算（元）", amount)
    await click("保存策略")
    expect(screen.getByRole("alert")).toHaveTextContent("不得超过 1 亿元，四舍五入到分后须大于 0")
    expect(screen.getByLabelText("每期定投预算（元）")).toHaveAttribute("aria-invalid", "true")
    expect(mocks.saveStrategy).not.toHaveBeenCalled()
  })

  it("英文界面本地化货币型基金和风险等级", async () => {
    localStorage.setItem("zfundpilot_lang", "en")
    const item = saved()
    item.strategy.fund_type = "货币型"
    item.strategy.risk_level = "低风险"
    renderPage([item])
    expect(await screen.findByText("Fund type: Money market")).toBeInTheDocument()
    expect(screen.getByText("Risk level: Low")).toBeInTheDocument()
  })

  it("当前判断与回测计划期均按 insufficient_metrics 说明风险指标不可用", async () => {
    const item = saved()
    item.evaluation.code = "insufficient_metrics"
    item.evaluation.metrics.annualized_volatility = null
    item.evaluation.missing_data = []
    const response = noInvestments()
    response.result.action_counts = { review: 1, dca: 0, pause: 0, no_nav: 0, duplicate: 0 }
    response.result.periods_detail = response.result.periods_detail?.map((p) => ({
      ...p, action: "review" as const, code: "insufficient_metrics", annualized_volatility: null,
    }))
    mocks.runStrategyBacktest.mockResolvedValue(response)
    renderPage([item])
    expect(await screen.findByText(/无法计算完整的风险指标/)).toBeInTheDocument()
    await click("运行回测")
    const periods = await screen.findByRole("table", { name: "每期动作明细" })
    expect(periods).toHaveTextContent("无法计算完整的风险指标")
    expect(periods).not.toHaveTextContent("回撤达到暂停线")
  })

  it("留空日期交由后端推算，展示三方对比、动作计数与决策时点明细", async () => {
    renderPage()
    await click("运行回测")
    const table = within(await screen.findByRole("table", { name: "策略 vs 同期普通定投 vs 一次性投入" }))
    expect(mocks.runStrategyBacktest).toHaveBeenCalledWith("000001", {})
    for (const value of ["¥2,100.00", "¥3,100.00", "¥3,200.00", "23.00%", "-6.00%", "1.15", "¥3.00"]) {
      expect(table.getByText(value)).toBeInTheDocument()
    }
    const counts = within(screen.getByRole("region", { name: "执行与动作计数" }))
    expect(counts.getByLabelText("定投执行")).toHaveTextContent("2")
    expect(counts.getByLabelText("暂停")).toHaveTextContent("1")
    const periods = within(screen.getByRole("table", { name: "每期动作明细" }))
    for (const value of ["2025-01-01", "2025-01-02", "2024-12-31", "1.0035", "-4.00%", "19.00%", "定投"]) {
      expect(periods.getByText(value)).toBeInTheDocument()
    }
    expect(periods.getByText(/当前自高点回撤不高于恢复线/)).toBeInTheDocument()
    expect(screen.getByText("严格早于确认日")).toBeInTheDocument()
    expect(screen.getByText("测试假设")).toBeInTheDocument()
  })

  it("重跑失败清除旧对比和收益指标，但保留计划期动作、原因与局限", async () => {
    renderPage()
    await click("运行回测")
    expect(await screen.findByText("年化 XIRR")).toBeInTheDocument()
    mocks.runStrategyBacktest.mockResolvedValue(noInvestments())
    await click("运行回测")
    expect(await screen.findByText("区间内没有触发定投")).toBeInTheDocument()
    expect(screen.getByText(cashFlowCaveat)).toBeInTheDocument()
    expect(screen.getByText(/部分费率缺失/)).toBeInTheDocument()
    expect(screen.queryByText("年化 XIRR")).not.toBeInTheDocument()
    expect(screen.queryByText("¥2,100.00")).not.toBeInTheDocument()
    expect(screen.queryByText("¥3,100.00")).not.toBeInTheDocument()
    expect(screen.queryByRole("table", { name: /策略 vs 同期普通定投/ })).not.toBeInTheDocument()
    expect(screen.getByRole("alert")).toHaveTextContent("不展示收益指标或对比")
    const counts = within(screen.getByRole("region", { name: "执行与动作计数" }))
    expect(counts.getByLabelText("定投执行")).toHaveTextContent("0")
    expect(counts.getByLabelText("暂停")).toHaveTextContent("1")
    const periods = within(screen.getByRole("table", { name: "每期动作明细" }))
    expect(periods.getByText("2025-01-01")).toBeInTheDocument()
    expect(periods.getByText("暂停")).toBeInTheDocument()
    expect(periods.getByText(/自高点回撤已达到暂停线/)).toBeInTheDocument()
  })

  it("留空日期的失败回测仍显示后端推算区间、数据区间、估值日和预热样本", async () => {
    mocks.runStrategyBacktest.mockResolvedValue(noInvestments())
    renderPage()
    await click("运行回测")
    await screen.findByText("区间内没有触发定投")
    expect(mocks.runStrategyBacktest).toHaveBeenCalledWith("000001", {})
    expect(screen.getByLabelText("回测区间")).toHaveTextContent("2025-01-01 – 2025-03-31")
    expect(screen.getByLabelText("回测数据区间")).toHaveTextContent("2025-01-02 – 2025-03-28")
    expect(screen.getByLabelText("估值日")).toHaveTextContent("2025-03-28")
    expect(screen.getByLabelText("预热净值日")).toHaveTextContent("125")
    expect(screen.queryByText("年化 XIRR")).not.toBeInTheDocument()
  })

  it("英文失败回测保留本地化的动作和原因，不回显中文自由文本", async () => {
    localStorage.setItem("zfundpilot_lang", "en")
    mocks.runStrategyBacktest.mockResolvedValue(noInvestments())
    renderPage()
    await click("Run backtest")
    const periods = within(await screen.findByRole("table", { name: "Period-by-period actions" }))
    expect(periods.getByText("Pause")).toBeInTheDocument()
    expect(periods.getByText(/has reached your pause line/)).toBeInTheDocument()
    expect(screen.getByRole("alert")).toHaveTextContent("No returns or benchmarks are shown")
    expect(screen.getByRole("alert")).toHaveTextContent("No DCA purchase was triggered")
    expect(screen.getByRole("alert")).toHaveTextContent("Cash flows can affect comparability")
    expect(screen.queryByText("Annualized XIRR")).not.toBeInTheDocument()
    expect(screen.getByRole("region", { name: "Historical backtest" })).not.toHaveTextContent(/[\u3400-\u9fff]/)
  })

  it("两种对照均为空时保留策略结果，对照列不伪造零收益", async () => {
    mocks.runStrategyBacktest.mockResolvedValue({ ...backtest(), comparisons: { dca: null, lumpsum: null } })
    renderPage()
    await click("运行回测")
    const row = await screen.findByRole("row", { name: /净期末价值/ })
    expect(within(row).getByText("¥2,100.00")).toBeInTheDocument()
    expect(within(row).getAllByText("—")).toHaveLength(2)
  })

  it.each([
    ["insufficient_nav", "Fewer than 2 valid NAV points"],
    ["no_periods", "No executable investment periods"],
    ["no_investments", "No DCA purchase was triggered"],
  ])("按失败代码 %s 本地化服务端说明，不显示收益或明细", async (code, reason) => {
    localStorage.setItem("zfundpilot_lang", "en")
    mocks.runStrategyBacktest.mockResolvedValue({
      ok: true, fund_code: "000001", comparisons: { dca: null, lumpsum: null },
      result: { fund_code: "000001", status: "failed", code, message: "后端失败说明", total_return: null,
        caveats: [cashFlowCaveat] },
    })
    renderPage()
    await click("Run backtest")
    const alert = await screen.findByRole("alert")
    expect(alert).toHaveTextContent(reason)
    expect(alert).toHaveTextContent("Cash flows can affect comparability")
    expect(alert).not.toHaveTextContent("后端失败说明")
    expect(screen.queryByText("Annualized XIRR")).not.toBeInTheDocument()
    expect(screen.queryByRole("table", { name: "Period-by-period actions" })).not.toBeInTheDocument()
    expect(screen.queryByRole("region", { name: "Execution & action counts" })).not.toBeInTheDocument()
  })

  it("支持单边日期、部分覆盖和空的一次性投入对照，英文界面不直接展示后端中文", async () => {
    localStorage.setItem("zfundpilot_lang", "en")
    const partial = backtest()
    partial.comparisons = { dca: benchmark("dca", 3100), lumpsum: null }
    Object.assign(partial.result, { status: "partial", code: "partial_coverage", message: "计划期未覆盖", fee_ok: false })
    mocks.runStrategyBacktest.mockResolvedValue(partial)
    renderPage()
    await screen.findByText("Review first")
    change("Backtest start date", "2025-01-01")
    await click("Run backtest")
    expect(await screen.findByText("Partial coverage")).toBeInTheDocument()
    expect(mocks.runStrategyBacktest).toHaveBeenCalledWith("000001", { start_date: "2025-01-01" })
    expect(screen.getByText(/Some fee rates are missing/)).toBeInTheDocument()
    expect(screen.getByText(/Unavailable benchmarks/)).toBeInTheDocument()
    expect(screen.getByRole("region", { name: "Current judgement" })).not.toHaveTextContent(/[\u3400-\u9fff]/)
    expect(screen.getByRole("region", { name: "Historical backtest" })).not.toHaveTextContent(/[\u3400-\u9fff]/)
  })

  it("开始日不早于结束日时提示错误并禁用回测，修正后可再运行", async () => {
    renderPage()
    const run = await screen.findByRole("button", { name: "运行回测" })
    change("回测开始日期", "2025-03-01")
    for (const date of ["2025-03-01", "2025-02-28"]) {
      change("回测结束日期", date)
      expect(run).toBeDisabled()
      expect(screen.getByRole("alert")).toHaveTextContent("回测开始日期必须早于结束日期")
      expect(screen.getByLabelText("回测结束日期")).toHaveAttribute("aria-invalid", "true")
    }
    expect(mocks.runStrategyBacktest).not.toHaveBeenCalled()
    change("回测结束日期", "2025-03-02")
    expect(run).toBeEnabled()
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
  })

  it("策略列表与默认值加载失败均可重试，不将失败的列表误认为未配置", async () => {
    mocks.getStrategies.mockRejectedValueOnce(new Error("列表不可用"))
    mocks.getStrategyDefaults.mockRejectedValueOnce(new Error("默认参数不可用"))
    renderPage([])
    expect(await screen.findByText("基金列表加载失败")).toBeInTheDocument()
    expect(mocks.getStrategyDefaults).not.toHaveBeenCalled()
    await click(zh.components.retry)
    expect(await screen.findByText("策略加载失败")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "保存策略" })).not.toBeInTheDocument()
    await click(zh.components.retry)
    expect(await screen.findByText("尚未配置策略")).toBeInTheDocument()
    expect(mocks.getStrategyDefaults).toHaveBeenCalledTimes(2)
  })

  it("切换基金清除判断和结果，切回时也忽略旧请求的迟到响应", async () => {
    renderPage()
    await click("运行回测")
    await screen.findByText("年化 XIRR")
    change("基金", "000002")
    expect(screen.queryByText("年化 XIRR")).not.toBeInTheDocument()
    expect(screen.queryByText("先复核")).not.toBeInTheDocument()
    await screen.findByText("尚未配置策略")
    expect(mocks.getStrategyDefaults).toHaveBeenCalledWith("000002")
    await click("000001 Fund 000001")
    let resolve!: (data: StrategyBacktestResponse) => void
    const pending = new Promise<StrategyBacktestResponse>((done) => { resolve = done })
    mocks.runStrategyBacktest.mockReturnValueOnce(pending)
    await click("运行回测")
    change("基金", "000002")
    await screen.findByText("尚未配置策略")
    await click("000001 Fund 000001")
    await act(async () => { resolve(backtest()); await pending })
    expect(screen.queryByText("年化 XIRR")).not.toBeInTheDocument()
    expect(screen.getByText("未持有该基金")).toBeInTheDocument()
  })

  it("删除失败保留判断，重新确认并成功删除后加载默认参数", async () => {
    mocks.deleteStrategy.mockRejectedValueOnce(new Error("暂时不可用")).mockResolvedValue({ ok: true, deleted: true })
    renderPage()
    await click("删除策略")
    expect(mocks.deleteStrategy).not.toHaveBeenCalled()
    await click("确认删除")
    expect(await screen.findByRole("alert")).toHaveTextContent("删除策略失败")
    expect(screen.getByText("先复核")).toBeInTheDocument()
    expect(mocks.getStrategyDefaults).not.toHaveBeenCalled()
    await click("删除策略")
    await click("确认删除")
    expect(await screen.findByText("尚未配置策略")).toBeInTheDocument()
    expect(mocks.deleteStrategy).toHaveBeenCalledWith("000001")
    expect(mocks.getStrategyDefaults).toHaveBeenCalledWith("000001")
    expect(screen.queryByText("先复核")).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "运行回测" })).not.toBeInTheDocument()
  })
})
