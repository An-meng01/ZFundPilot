import { getCurrentLang } from "@/i18n/LanguageContext"

/**
 * 单基金策略的稳定代码 → 中英文映射。
 *
 * 后端会返回 `action` / `code` / `condition.key` / `condition.status` / `missing_data`
 * 等稳定代码；页面一律通过本文件展示，不直接拼后端中文，保证英文界面不出现大片中文。
 * 说明：`conditions` 中回撤类的 actual/threshold 是正的“回撤幅度”，
 * `metrics` 中 drawdown_from_high / trailing_max_drawdown 仍是负数；格式化时保留符号即可。
 */

type Bilingual = { zh: string; en: string }

function pick(map: Record<string, Bilingual>, code: string, fallback?: string): string {
  const lang = getCurrentLang()
  const hit = map[code]
  if (hit) return hit[lang]
  if (lang === "zh") return fallback?.trim() || code
  // 英文界面不回落后端中文；未知稳定代码直接显示 code，便于定位。
  return code
}

// ── 策略参数枚举 ──
export const STRATEGY_GOALS = [
  "capital_preservation",
  "stable_income",
  "balanced_growth",
  "long_term_growth",
] as const

export const STRATEGY_CADENCES = ["month", "biweek", "week"] as const

const GOALS: Record<string, Bilingual> = {
  capital_preservation: { zh: "本金优先", en: "Capital preservation" },
  stable_income: { zh: "稳健收益", en: "Stable income" },
  balanced_growth: { zh: "均衡增长", en: "Balanced growth" },
  long_term_growth: { zh: "长期成长", en: "Long-term growth" },
}

const CADENCES: Record<string, Bilingual> = {
  month: { zh: "每月", en: "Monthly" },
  biweek: { zh: "每两周", en: "Bi-weekly" },
  week: { zh: "每周", en: "Weekly" },
}

export function strategyGoalLabel(goal: string): string {
  return pick(GOALS, goal)
}

export function strategyCadenceLabel(cadence: string): string {
  return pick(CADENCES, cadence)
}

// ── 当前判断动作（徽章） ──
const ACTIONS: Record<string, Bilingual> = {
  dca: { zh: "可按计划定投", en: "DCA as planned" },
  pause: { zh: "暂停新增定投", en: "Pause new DCA" },
  review: { zh: "先复核", en: "Review first" },
}

export function strategyActionLabel(action: string): string {
  return pick(ACTIONS, action)
}

// ── 回测计划期动作 ──
const PERIOD_ACTIONS: Record<string, Bilingual> = {
  dca: { zh: "定投", en: "DCA" },
  pause: { zh: "暂停", en: "Pause" },
  review: { zh: "复核", en: "Review" },
  no_nav: { zh: "无净值", en: "No NAV" },
  duplicate: { zh: "重复", en: "Duplicate" },
}

export function strategyPeriodActionLabel(action: string): string {
  return pick(PERIOD_ACTIONS, action)
}

// ── 回测动作计数/期数标签（含计划期数） ──
const ACTION_COUNTS: Record<string, Bilingual> = {
  scheduled: { zh: "计划期数", en: "Scheduled periods" },
  dca: { zh: "定投执行", en: "DCA executed" },
  pause: { zh: "暂停", en: "Paused" },
  review: { zh: "复核", en: "Review" },
  no_nav: { zh: "无净值", en: "No NAV" },
  duplicate: { zh: "重复期数", en: "Duplicates" },
}

export function strategyActionCountLabel(key: string): string {
  return pick(ACTION_COUNTS, key)
}

// ── 条件证据 ──
const CONDITIONS: Record<string, Bilingual> = {
  history: { zh: "历史净值样本", en: "NAV history samples" },
  freshness: { zh: "净值新鲜度", en: "NAV freshness" },
  max_drawdown: { zh: "最大回撤", en: "Max drawdown" },
  volatility: { zh: "年化波动率", en: "Annualized volatility" },
  pause_drawdown: { zh: "自高点回撤（暂停线）", en: "Drawdown from high (pause line)" },
  resume_drawdown: { zh: "自高点回撤（恢复线）", en: "Drawdown from high (resume line)" },
}

export function strategyConditionLabel(key: string): string {
  return pick(CONDITIONS, key)
}

const CONDITION_STATUSES: Record<string, Bilingual> = {
  ok: { zh: "正常", en: "Within limit" },
  triggered: { zh: "已触发", en: "Triggered" },
  watch: { zh: "观察中", en: "Watch" },
  missing: { zh: "缺失", en: "Missing" },
}

export function strategyConditionStatusLabel(status: string): string {
  return pick(CONDITION_STATUSES, status)
}

// ── 缺失数据 ──
const MISSING_DATA: Record<string, Bilingual> = {
  nav_history: { zh: "净值历史", en: "NAV history" },
  history_bars: {
    zh: "历史净值样本（至少 60 个有效净值日）",
    en: "Historical NAV samples (at least 60 valid NAV days)",
  },
  fresh_nav: {
    zh: "近期确认净值（评估日前 10 天内）",
    en: "Fresh confirmed NAV (within 10 days of the as-of date)",
  },
}

export function strategyMissingDataLabel(code: string): string {
  return pick(MISSING_DATA, code)
}

// ── 判断/计划期原因（按稳定 code 生成，参数文案不依赖后端中文） ──
const REASONS: Record<string, Bilingual> = {
  dca_ok: {
    zh: "当前自高点回撤不高于恢复线，最大回撤与年化波动率均在上限内，可按计划定投。",
    en: "Drawdown from the recent high is within your resume line, and both max drawdown and annualized volatility are within your limits. Continue DCA as planned.",
  },
  drawdown_pause: {
    zh: "自高点回撤已达到暂停线，暂停新增定投并等待回撤回落；暂停不代表卖出。",
    en: "Drawdown from the recent high has reached your pause line. Pause new DCA contributions and wait for the drawdown to recede; a pause is not a sell signal.",
  },
  drawdown_watch: {
    zh: "自高点回撤仍高于恢复线，暂缓新增定投，先观察回撤是否继续收敛。",
    en: "Drawdown from the recent high is still above your resume line. Hold off on new DCA contributions and watch whether the drawdown keeps receding.",
  },
  risk_drawdown_exceeded: {
    zh: "最大回撤超过您设定的上限，先复核风险承受能力、资金安排与基金情况，再决定是否继续定投。",
    en: "Max drawdown exceeds your limit. Review your risk tolerance, cash plan, and the fund before deciding whether to continue DCA.",
  },
  risk_volatility_exceeded: {
    zh: "年化波动率超过您设定的上限，先复核风险承受能力、资金安排与基金情况，再决定是否继续定投。",
    en: "Annualized volatility exceeds your limit. Review your risk tolerance, cash plan, and the fund before deciding whether to continue DCA.",
  },
  no_data: {
    zh: "缺少可用的已确认净值，无法形成判断；请先更新净值数据。",
    en: "No confirmed NAV is available, so no judgement can be made. Update NAV data first.",
  },
  insufficient_history: {
    zh: "有效净值样本少于 60 个，暂不判断；请先补充历史净值。",
    en: "Fewer than 60 valid NAV samples are available, so no judgement is made. Backfill NAV history first.",
  },
  insufficient_metrics: {
    zh: "无法计算完整的风险指标，暂缓新增定投，请先复核净值数据。",
    en: "Some risk metrics could not be calculated. Review the NAV data before making new contributions.",
  },
  stale_nav: {
    zh: "最新净值距评估日超过 10 个自然日，数据可能过期；请先更新净值。",
    en: "The latest NAV is more than 10 calendar days old relative to the as-of date. Update NAV data first.",
  },
  // 回测计划期专属
  no_nav: {
    zh: "计划期顺延后仍没有可确认的净值，本期未执行。",
    en: "No confirmed NAV was available after deferral; this period was not executed.",
  },
  duplicate: {
    zh: "同一净值日已执行更早的计划期，本期记为重复、不再买入。",
    en: "An earlier period already executed on this NAV date; this period is marked duplicate and no purchase is made.",
  },
}

/**
 * 原因文案：优先按稳定 code 映射；`code` 为 `dca` 时按 `dca_ok` 处理。
 * 未知 code：中文回落后端 reason，英文显示 code（不回落中文）。
 */
export function strategyReasonLabel(code: string, fallback?: string): string {
  const normalized = code === "dca" ? "dca_ok" : code === "duplicate_nav_date" ? "duplicate" : code
  return pick(REASONS, normalized, fallback)
}

// ── 回测失败 code（后端可能返回的稳定失败代码；未知时展示后端 message） ──
const FAILURE_REASONS: Record<string, Bilingual> = {
  insufficient_nav: {
    zh: "所选区间内有效净值少于 2 个，无法完成回测。",
    en: "Fewer than 2 valid NAV points are available in the selected range, so the backtest cannot be run.",
  },
  no_periods: {
    zh: "所选区间内没有可执行的计划期。",
    en: "No executable investment periods exist in the selected range.",
  },
  no_investments: {
    zh: "区间内没有触发任何定投（计划期均为暂停、复核、无净值或重复），无法生成有效的策略收益。",
    en: "No DCA purchase was triggered in the selected range (all periods were paused, under review, missing NAV, or duplicates), so no valid strategy return can be produced.",
  },
  insufficient_data: {
    zh: "历史净值数据不足，无法完成回测。",
    en: "Insufficient NAV history to run the backtest.",
  },
  insufficient_history: {
    zh: "历史净值数据不足，无法完成回测。",
    en: "Insufficient NAV history to run the backtest.",
  },
  no_data: {
    zh: "所选区间内没有可用净值。",
    en: "No usable NAV is available in the selected range.",
  },
  no_nav: {
    zh: "所选区间内没有可用净值。",
    en: "No usable NAV is available in the selected range.",
  },
  no_schedule: {
    zh: "所选区间内没有可执行的计划期。",
    en: "No executable investment periods exist in the selected range.",
  },
  no_executable_periods: {
    zh: "所选区间内没有可执行的计划期。",
    en: "No executable investment periods exist in the selected range.",
  },
  strategy_never_invested: {
    zh: "策略在所选区间内始终未触发定投，无法生成有效的策略收益。",
    en: "The strategy never triggered a DCA purchase in the selected range, so no valid strategy return can be produced.",
  },
  never_invested: {
    zh: "策略在所选区间内始终未触发定投，无法生成有效的策略收益。",
    en: "The strategy never triggered a DCA purchase in the selected range, so no valid strategy return can be produced.",
  },
  no_investment: {
    zh: "策略在所选区间内始终未触发定投，无法生成有效的策略收益。",
    en: "The strategy never triggered a DCA purchase in the selected range, so no valid strategy return can be produced.",
  },
  invalid_range: {
    zh: "回测日期区间无效。",
    en: "The backtest date range is invalid.",
  },
  invalid_date_range: {
    zh: "回测日期区间无效。",
    en: "The backtest date range is invalid.",
  },
}

/** 失败 code 的本地化说明；未知 code 返回 null，由调用方展示后端 message。 */
export function strategyFailureLabel(code: string | null | undefined): string | null {
  if (!code) return null
  const hit = FAILURE_REASONS[code]
  return hit ? hit[getCurrentLang()] : null
}

/** 回测部分覆盖（status=partial / code=partial_coverage）说明。 */
export function strategyPartialLabel(code: string | null | undefined): string | null {
  if (code !== "partial_coverage") return null
  return getCurrentLang() === "zh"
    ? "部分计划期因无可用净值或与前置计划期落在同一净值日而被跳过/记为重复；以下结果覆盖全部已执行期。"
    : "Some periods were skipped or marked duplicate because no NAV was available or they fell on the same NAV date as an earlier period; the results below cover all executed periods."
}

// ── 条件数值格式化（按单位：百分比 / 天数 / 个数） ──
export function formatConditionValue(value: number | null | undefined, unit: string): string {
  if (value == null || !Number.isFinite(value)) return "—"
  const lang = getCurrentLang()
  if (unit === "ratio") {
    // 回撤为负数时保留负号：-18.00%；正的回撤幅度显示 18.00%，阈值同理。
    return `${(value * 100).toFixed(2)}%`
  }
  if (unit === "days") return lang === "zh" ? `${value} 天` : `${value} d`
  if (unit === "count") return lang === "zh" ? `${value} 个` : `${value}`
  return String(value)
}

/** 数值是否含中文（用于英文界面过滤后端自由文本，避免大片中文）。 */
export function containsCjk(text: string | null | undefined): boolean {
  return !!text && /[\u3400-\u9fff]/.test(text)
}
