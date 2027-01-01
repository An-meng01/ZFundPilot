import { useEffect, useState, type FormEvent } from "react"
import { Play, Target } from "lucide-react"
import { api } from "@/api/client"
import type {
  FundMeta, StrategyBacktestRequest, StrategyBacktestResponse, StrategyBacktestResult,
  StrategyBenchmark, StrategyConfig, StrategyListItem, StrategySaveRequest,
} from "@/api/types"
import ConfirmDialog from "@/components/ConfirmDialog"
import EmptyState from "@/components/EmptyState"
import ErrorState from "@/components/ErrorState"
import LoadingState from "@/components/LoadingState"
import PageHeader from "@/components/PageHeader"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Select } from "@/components/ui/select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useLang, type Translation } from "@/i18n/LanguageContext"
import { money, navStr, pct, signedMoney } from "@/lib/format"
import { translateFundType, translateRiskLevel } from "@/lib/taxonomyLabels"
import {
  STRATEGY_CADENCES, STRATEGY_GOALS, containsCjk, formatConditionValue,
  strategyActionCountLabel, strategyActionLabel, strategyCadenceLabel, strategyConditionLabel,
  strategyConditionStatusLabel, strategyFailureLabel, strategyGoalLabel, strategyMissingDataLabel,
  strategyPartialLabel, strategyPeriodActionLabel, strategyReasonLabel,
} from "@/lib/strategyLabels"

type Copy = Translation["strategy"]
type FundOption = Pick<FundMeta, "fund_code" | "fund_name">
type Mutation = "save" | "delete" | null

function Bullets({ items }: { items: string[] }) {
  return <ul className="list-disc space-y-1 pl-5 text-sm">{items.map((text, i) => <li key={i}>{text}</li>)}</ul>
}

function Facts({ rows }: { rows: [string, string | number | undefined][] }) {
  return (
    <dl className="grid grid-cols-2 gap-3 rounded-lg bg-muted/50 p-3 sm:grid-cols-3">
      {rows.map(([label, value]) => (
        <div key={label}>
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd aria-label={label} className="break-words text-sm font-medium tabular-nums">{value ?? "—"}</dd>
        </div>
      ))}
    </dl>
  )
}

function RequestError({ message, detail }: { message: string; detail: string }) {
  const { lang } = useLang()
  return (
    <p role="alert" className="break-words text-sm text-destructive">
      {message} {lang === "en" && containsCjk(detail) ? null : detail}
    </p>
  )
}

export default function Strategy() {
  const { t: { strategy: s, common } } = useLang()
  const [funds, setFunds] = useState<FundOption[] | null>(null)
  const [items, setItems] = useState<StrategyListItem[]>([])
  const [code, setCode] = useState("")
  const [loadFailed, setLoadFailed] = useState(false)
  const [retry, setRetry] = useState(0)
  const [mutation, setMutation] = useState<Mutation>(null)

  useEffect(() => {
    let active = true
    setLoadFailed(false)
    Promise.all([api.getFunds(), api.getStrategies()]).then(([available, list]) => {
      if (!active) return
      // A failed list must never be mistaken for an empty list of saved strategies.
      if (!list.ok) {
        setLoadFailed(true)
        return
      }
      const options = new Map<string, FundOption>(available.map((fund) => [fund.fund_code, fund] as const))
      for (const { strategy } of list.items) {
        if (!options.has(strategy.fund_code)) options.set(strategy.fund_code, strategy)
      }
      const choices = [...options.values()]
      setFunds(choices)
      setItems(list.items)
      setCode(list.items[0]?.strategy.fund_code ?? choices[0]?.fund_code ?? "")
    }).catch(() => { if (active) setLoadFailed(true) })
    return () => { active = false }
  }, [retry])

  const current = items.find((item) => item.strategy.fund_code === code)
  function updateItem(next: StrategyListItem | null) {
    setItems((prev) => {
      const others = prev.filter((item) => item.strategy.fund_code !== code)
      return next ? [next, ...others] : others
    })
  }

  return (
    <div className="min-w-0 space-y-5">
      <PageHeader title={s.title} subtitle={s.subtitle} icon={<Target className="h-5 w-5" />} />
      {loadFailed ? <ErrorState message={s.loadFundsFailed} onRetry={() => setRetry(retry + 1)} />
        : !funds ? <div role="status" aria-label={common.loading}><LoadingState /></div>
        : !code ? <EmptyState title={s.noFunds} description={s.noFundsHint} /> : (
          <>
            <Card>
              <CardHeader><CardTitle className="text-lg">{s.fundSectionTitle}</CardTitle></CardHeader>
              <CardContent className="grid gap-5 lg:grid-cols-2">
                <div className="min-w-0 space-y-2">
                  <div className="flex items-center gap-2">
                    <label htmlFor="strategy-fund" className="text-sm font-medium">{s.fundLabel}</label>
                    <Badge variant={current ? "success" : "secondary"}>{current ? s.configuredBadge : s.unconfiguredBadge}</Badge>
                  </div>
                  <Select id="strategy-fund" value={code} disabled={!!mutation} onChange={(e) => setCode(e.target.value)}>
                    {funds.map((f) => <option key={f.fund_code} value={f.fund_code}>{f.fund_code} {f.fund_name}</option>)}
                  </Select>
                  <p className="pt-1 text-xs text-muted-foreground">{s.configuredLabel}</p>
                  <div className="flex flex-wrap gap-2">
                    {!items.length && <span className="text-sm text-muted-foreground">{s.configuredEmpty}</span>}
                    {items.map(({ strategy: f }) => (
                      <Button key={f.fund_code} size="sm" variant={f.fund_code === code ? "secondary" : "outline"}
                        aria-pressed={f.fund_code === code} disabled={!!mutation} className="max-w-full"
                        onClick={() => setCode(f.fund_code)}>
                        <span className="truncate">{f.fund_code} {f.fund_name}</span>
                      </Button>
                    ))}
                  </div>
                </div>
                <section className="space-y-2 rounded-lg bg-muted/50 p-4">
                  <h2 className="font-semibold">{s.guideTitle}</h2>
                  <Bullets items={s.guide} />
                </section>
              </CardContent>
            </Card>
            {/* A fund switch unmounts all draft, defaults and simulation state, including pending requests. */}
            <FundStrategy key={code} code={code} item={current} updateItem={updateItem}
              mutation={mutation} setMutation={setMutation} />
          </>
        )}
    </div>
  )
}

const numericFields = [
  ["horizon_years", "horizonYears", "errHorizon"], ["budget_amount", "budgetAmount", "errBudget"],
  ["max_drawdown_limit", "maxDrawdownLimit", "errMaxDrawdown"],
  ["max_volatility_limit", "maxVolatilityLimit", "errMaxVolatility"],
  ["pause_drawdown", "pauseDrawdown", "errPause"], ["resume_drawdown", "resumeDrawdown", "errResume"],
] as const

function toDraft(config: StrategyConfig) {
  // Avoid displaying floating-point noise such as 7.000000000000001%.
  const percent = (ratio: number) => String(Number((ratio * 100).toPrecision(15)))
  return {
    goal: config.goal, cadence: config.cadence, note: config.note,
    horizon_years: String(config.horizon_years), budget_amount: String(config.budget_amount),
    max_drawdown_limit: percent(config.max_drawdown_limit),
    max_volatility_limit: percent(config.max_volatility_limit),
    pause_drawdown: percent(config.pause_drawdown), resume_drawdown: percent(config.resume_drawdown),
  }
}

type Draft = ReturnType<typeof toDraft>
type ValidationError = (typeof numericFields)[number][2] | "errNote"

function parseDraft(draft: Draft): StrategySaveRequest | ValidationError {
  const horizon = Number(draft.horizon_years)
  const budget = Number(draft.budget_amount)
  const max = Number(draft.max_drawdown_limit) / 100
  const volatility = Number(draft.max_volatility_limit) / 100
  const pause = Number(draft.pause_drawdown) / 100
  const resume = Number(draft.resume_drawdown) / 100
  if (!(horizon >= 0.5 && horizon <= 30)) return "errHorizon"
  if (!Number.isFinite(budget) || budget > 100_000_000 || Math.round(budget * 100) <= 0) return "errBudget"
  if (!(max > 0 && max <= 1)) return "errMaxDrawdown"
  if (!(volatility > 0 && volatility <= 2)) return "errMaxVolatility"
  if (!(pause > 0 && pause < max)) return "errPause"
  if (!draft.resume_drawdown.trim() || !(resume >= 0 && resume < pause)) return "errResume"
  if (Array.from(draft.note).length > 200) return "errNote"
  return {
    goal: draft.goal, horizon_years: horizon, budget_amount: budget, cadence: draft.cadence,
    max_drawdown_limit: max, max_volatility_limit: volatility,
    pause_drawdown: pause, resume_drawdown: resume, note: draft.note,
  }
}

interface FundStrategyProps {
  code: string
  item?: StrategyListItem
  updateItem: (item: StrategyListItem | null) => void
  mutation: Mutation
  setMutation: (state: Mutation) => void
}

function FundStrategy({ code, item, updateItem, mutation, setMutation }: FundStrategyProps) {
  const { t: { strategy: s, common } } = useLang()
  const [defaults, setDefaults] = useState<StrategyConfig | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [retry, setRetry] = useState(0)
  const [edited, setEdited] = useState<Draft | null>(null)
  const [invalid, setInvalid] = useState<ValidationError | null>(null)
  const [failure, setFailure] = useState<{ key: "saveFailed" | "deleteFailed"; detail: string } | null>(null)
  const [notice, setNotice] = useState<"savedCreated" | "savedUpdated" | "deletedNotice" | null>(null)
  const [confirm, setConfirm] = useState(false)

  useEffect(() => {
    if (item) return
    let active = true
    setLoadFailed(false)
    api.getStrategyDefaults(code).then((res) => {
      if (!active) return
      if (res.ok && res.strategy.fund_code === code) setDefaults(res.strategy)
      else setLoadFailed(true)
    }).catch(() => { if (active) setLoadFailed(true) })
    return () => { active = false }
  }, [item, code, retry])

  const config = item?.strategy ?? defaults
  if (loadFailed) return <ErrorState message={s.fundLoadFailed} onRetry={() => setRetry(retry + 1)} />
  if (!config) return <div role="status" aria-label={common.loading}><LoadingState size="md" /></div>
  const draft = edited ?? toDraft(config)

  function change(patch: Partial<Draft>) {
    setEdited({ ...draft, ...patch })
    setInvalid(null)
    setFailure(null)
    setNotice(null)
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    if (mutation) return
    const payload = parseDraft(draft)
    if (typeof payload === "string") {
      setInvalid(payload)
      return
    }
    setMutation("save")
    setFailure(null)
    setNotice(null)
    try {
      const response = await api.saveStrategy(code, payload)
      if (!response.ok || response.strategy.fund_code !== code) throw new Error()
      updateItem(response)
      setDefaults(null)
      setEdited(null)
      setNotice(response.created ? "savedCreated" : "savedUpdated")
    } catch (error) {
      setFailure({ key: "saveFailed", detail: error instanceof Error ? error.message : "" })
    } finally {
      setMutation(null)
    }
  }

  async function remove() {
    if (mutation || !item) return
    setMutation("delete")
    setFailure(null)
    setNotice(null)
    try {
      const response = await api.deleteStrategy(code)
      if (!response.ok || !response.deleted) throw new Error()
      updateItem(null)
      setEdited(null)
      setInvalid(null)
      setNotice("deletedNotice")
    } catch (error) {
      setFailure({ key: "deleteFailed", detail: error instanceof Error ? error.message : "" })
    } finally {
      setMutation(null)
    }
  }

  return (
    <>
      <div className="grid items-start gap-5 xl:grid-cols-2">
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle className="text-lg">{s.formTitle} · {code}</CardTitle>
            <div className="flex flex-wrap gap-2 text-sm">
              <span>{s.fundTypeLabel}: {translateFundType(config.fund_type) || "—"}</span>
              <span>{s.riskLevelLabel}: {translateRiskLevel(config.risk_level ?? "") || "—"}</span>
            </div>
            <CardDescription>{item ? s.formHintConfigured : s.formHintDefault}</CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={save} noValidate>
              <fieldset disabled={!!mutation} className="grid min-w-0 gap-4 text-sm sm:grid-cols-2">
                <label className="space-y-1.5">{s.goal}
                  <Select value={draft.goal} onChange={(e) => change({ goal: e.target.value as Draft["goal"] })}>
                    {STRATEGY_GOALS.map((v) => <option key={v} value={v}>{strategyGoalLabel(v)}</option>)}
                  </Select>
                </label>
                <label className="space-y-1.5">{s.cadence}
                  <Select value={draft.cadence} onChange={(e) => change({ cadence: e.target.value as Draft["cadence"] })}>
                    {STRATEGY_CADENCES.map((v) => <option key={v} value={v}>{strategyCadenceLabel(v)}</option>)}
                  </Select>
                </label>
                {numericFields.map(([key, label, error]) => (
                  <label key={key} className="min-w-0 space-y-1.5">{s[label]}
                    <Input type="number" inputMode="decimal" step="any" required value={draft[key]}
                      aria-invalid={invalid === error} aria-describedby={invalid === error ? "strategy-error" : undefined}
                      onChange={(e) => change({ [key]: e.target.value })} />
                  </label>
                ))}
                <p className="text-xs leading-relaxed text-muted-foreground sm:col-span-2">{s.budgetHint} {s.percentHint}</p>
                <div className="space-y-1.5 sm:col-span-2">
                  <div className="flex justify-between">
                    <label htmlFor="strategy-note">{s.note}</label>
                    <span className="text-xs text-muted-foreground">{s.noteCount.replace("{n}", String(Array.from(draft.note).length))}</span>
                  </div>
                  <textarea id="strategy-note" rows={2} placeholder={s.notePlaceholder} value={draft.note}
                    aria-invalid={invalid === "errNote"} aria-describedby={invalid === "errNote" ? "strategy-error" : undefined}
                    onChange={(e) => change({ note: e.target.value })}
                    className="w-full rounded-md border border-input bg-background px-3 py-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring" />
                </div>
                <div className="space-y-3 sm:col-span-2">
                  {invalid && <p id="strategy-error" role="alert" className="text-destructive">{s[invalid]}</p>}
                  {failure && <RequestError message={s[failure.key]} detail={failure.detail} />}
                  {notice && <p role="status" className="text-primary">{s[notice]}</p>}
                  <div className="flex flex-wrap gap-2">
                    <Button type="submit">{mutation === "save" ? s.saving : s.saveStrategy}</Button>
                    {item && <Button type="button" variant="outline" className="text-destructive" onClick={() => setConfirm(true)}>
                      {mutation === "delete" ? s.deleting : s.deleteStrategy}
                    </Button>}
                  </div>
                </div>
              </fieldset>
            </form>
            <ConfirmDialog open={confirm} onOpenChange={setConfirm} title={s.deleteTitle}
              description={`${code} · ${s.deleteDesc}`} confirmText={s.deleteConfirm} onConfirm={remove}
              tone="destructive" loading={mutation === "delete"} />
          </CardContent>
        </Card>
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle className="flex flex-wrap items-center gap-2 text-lg">
              {s.currentJudgement}
              {item && <Badge variant={item.evaluation.action === "dca" ? "success" : "warning"}>
                {strategyActionLabel(item.evaluation.action)}
              </Badge>}
            </CardTitle>
            {item && edited && <CardDescription>{s.unsaved}</CardDescription>}
          </CardHeader>
          <CardContent role="region" aria-label={s.currentJudgement} className="space-y-4 text-sm">
            {item ? <Judgement item={item} /> : <EmptyState title={s.unconfigured} description={s.unconfiguredHint} />}
            <p className="text-xs text-muted-foreground">{s.boundaryNotice}</p>
            <details className="space-y-2">
              <summary className="cursor-pointer font-medium">{s.rulesTitle}</summary>
              <p>{s.rulesHint}</p><Bullets items={s.rules} />
            </details>
          </CardContent>
        </Card>
      </div>
      <Card className="min-w-0">
        <CardHeader>
          <CardTitle className="text-lg">{s.backtestTitle}</CardTitle>
          <CardDescription>{s.backtestHint}</CardDescription>
        </CardHeader>
        <CardContent role="region" aria-label={s.backtestTitle}>
          {!item ? <EmptyState size="sm" title={s.backtestUnconfigured} description={s.backtestUnconfiguredHint} />
            : edited || mutation ? <p className="text-sm text-muted-foreground">{mutation ? common.processing : s.unsaved}</p>
            : <Simulation config={item.strategy} />}
        </CardContent>
      </Card>
    </>
  )
}

function range(start?: string | null, end?: string | null) {
  return start || end ? `${start || "—"} – ${end || "—"}` : "—"
}

function Judgement({ item: { evaluation, position, position_available } }: { item: StrategyListItem }) {
  const { t: { strategy: s, common } } = useLang()
  const m = evaluation.metrics
  return (
    <>
      <p aria-label={s.reasonLabel}>{strategyReasonLabel(evaluation.code, evaluation.reason)}</p>
      {evaluation.missing_data.length > 0 && (
        <section className="space-y-1 rounded-lg border border-warning/50 p-3">
          <h3 className="font-semibold">{s.missingDataTitle}</h3>
          <Bullets items={evaluation.missing_data.map(strategyMissingDataLabel)} />
        </section>
      )}
      <Facts rows={[
        [s.asOf, evaluation.as_of], [s.latestNavDate, m.latest_nav_date || "—"], [s.latestNav, navStr(m.latest_nav)],
        [s.dataPoints, m.data_points], [s.dataRange, range(m.data_start, m.data_end)],
      ]} />
      <section className="space-y-2">
        <h3 className="font-semibold">{s.lookbackTitle.replace("{bars}", String(m.lookback_bars))}</h3>
        <Facts rows={[
          [s.lookbackRange, range(m.lookback_start, m.data_end)],
          [s.lookbackPoints, `${m.lookback_points}/${m.lookback_bars}`],
          [s.periodReturn, pct(m.period_return)], [s.drawdownFromHigh, pct(m.drawdown_from_high)],
          [s.trailingMaxDrawdown, pct(m.trailing_max_drawdown)], [s.annualizedVolatility, pct(m.annualized_volatility)],
        ]} />
      </section>
      <section className="space-y-1">
        <h3 className="font-semibold">{s.conditionsTitle}</h3>
        <p className="text-xs text-muted-foreground">{s.conditionsHint}</p>
        {evaluation.conditions.length ? (
          <Table aria-label={s.conditionsTitle} className="[&_th]:px-2 [&_td]:p-2">
            <TableHeader><TableRow>
              <TableHead>{s.metric}</TableHead><TableHead>{s.actualLabel}</TableHead>
              <TableHead>{s.thresholdLabel}</TableHead><TableHead>{common.status}</TableHead>
            </TableRow></TableHeader>
            <TableBody>
              {evaluation.conditions.map((c) => (
                <TableRow key={c.key} className="whitespace-nowrap tabular-nums">
                  <TableCell>{strategyConditionLabel(c.key)}</TableCell>
                  <TableCell>{formatConditionValue(c.actual, c.unit)}</TableCell>
                  <TableCell>{formatConditionValue(c.threshold, c.unit)}</TableCell>
                  <TableCell><Badge variant={c.status === "ok" ? "secondary" : "warning"}>
                    {strategyConditionStatusLabel(c.status)}
                  </Badge></TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        ) : <p>{s.noConditions}</p>}
      </section>
      <section className="space-y-2">
        <h3 className="font-semibold">{s.positionTitle}</h3>
        {!position_available ? <p role="status">{s.positionUnavailable}</p> : position?.held ? (
          <Facts rows={[
            [s.shares, position.shares], [s.marketValue, money(position.market_value)],
            [s.totalCost, money(position.total_cost)], [s.unrealizedPnl, signedMoney(position.unrealized_pnl)],
            [s.returnRate, pct(position.return_rate)], [s.weight, pct(position.weight)],
            [s.positionLatestNavDate, position.latest_nav_date || "—"],
          ]} />
        ) : <p>{s.positionNone}</p>}
        <p className="text-xs text-muted-foreground">{position_available ? s.positionNote : s.positionUnavailableHint}</p>
      </section>
    </>
  )
}

function Simulation({ config }: { config: StrategyConfig }) {
  const { t: { strategy: s } } = useLang()
  const [start, setStart] = useState("")
  const [end, setEnd] = useState("")
  const [running, setRunning] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  const [response, setResponse] = useState<StrategyBacktestResponse | null>(null)
  const invalid = !!start && !!end && start >= end

  async function run(event: FormEvent) {
    event.preventDefault()
    if (invalid || running) return
    setFailure(null)
    setResponse(null)
    setRunning(true)
    const dates: StrategyBacktestRequest = {}
    if (start) dates.start_date = start
    if (end) dates.end_date = end
    try {
      const data = await api.runStrategyBacktest(config.fund_code, dates)
      const sources = [data, data.strategy, data.result, data.comparisons?.dca, data.comparisons?.lumpsum]
      if (sources.some((source) => source && source.fund_code !== config.fund_code)) throw new Error()
      if (data.result?.status !== "failed" && (!data.ok || !["ok", "partial"].includes(data.result?.status))) {
        throw new Error(data.message)
      }
      setResponse(data)
    } catch (error) {
      setFailure(error instanceof Error ? error.message : "")
    } finally {
      setRunning(false)
    }
  }

  return (
    <div className="space-y-4 text-sm">
      <form onSubmit={run} className="grid items-end gap-3 sm:grid-cols-[1fr_1fr_auto]">
        <label className="min-w-0 space-y-1.5">{s.backtestStartDate}
          <Input type="date" disabled={running} value={start} aria-invalid={invalid}
            aria-describedby={invalid ? "strategy-date-error" : undefined} onChange={(e) => {
            setStart(e.target.value); setResponse(null); setFailure(null)
          }} />
        </label>
        <label className="min-w-0 space-y-1.5">{s.backtestEndDate}
          <Input type="date" disabled={running} value={end} aria-invalid={invalid}
            aria-describedby={invalid ? "strategy-date-error" : undefined} onChange={(e) => {
            setEnd(e.target.value); setResponse(null); setFailure(null)
          }} />
        </label>
        <Button type="submit" disabled={running || invalid}>
          <Play aria-hidden className="mr-1 h-4 w-4" />{running ? s.backtestRunning : s.runBacktest}
        </Button>
      </form>
      <p className="text-xs text-muted-foreground">{s.backtestDateHint.replace("{years}", String(config.horizon_years))}</p>
      {invalid && <p id="strategy-date-error" role="alert" className="text-destructive">{s.backtestDateRangeInvalid}</p>}
      {running && <div role="status" aria-label={s.backtestRunning}><LoadingState size="md" /></div>}
      {failure !== null && <RequestError message={s.runFailed} detail={failure} />}
      {response && <Results response={response} />}
    </div>
  )
}

function Comparison({ response: { result, comparisons } }: { response: StrategyBacktestResponse }) {
  const { t: { strategy: s } } = useLang()
  const columns = [result, comparisons?.dca, comparisons?.lumpsum]
  const rows = [
    [s.kpiInvested, "invested_capital", money], [s.kpiNetFinalValue, "net_final_value", money],
    [s.kpiTotalReturn, "total_return", pct], [s.kpiAnnualized, "annualized_return", pct],
    [s.kpiMaxDrawdown, "max_drawdown", pct],
    [s.kpiSharpe, "sharpe_ratio", (value?: number | null) => value?.toFixed(2) ?? "—"],
    [s.kpiFees, "total_fees", money],
  ] as const
  return (
    <section className="space-y-2">
      <h3 className="font-semibold">{s.comparisonTitle}</h3>
      <Table aria-label={s.comparisonTitle} className="whitespace-nowrap tabular-nums [&_td]:p-2 [&_th]:px-2">
        <TableHeader><TableRow>
          <TableHead>{s.metric}</TableHead>
          {[s.strategyColumn, s.dcaColumn, s.lumpsumColumn].map((title) => (
            <TableHead key={title} className="text-right">{title}</TableHead>
          ))}
        </TableRow></TableHeader>
        <TableBody>
          {rows.map(([title, key, format]) => (
            <TableRow key={key}>
              <TableHead scope="row" className="sticky left-0 bg-card">{title}</TableHead>
              {columns.map((column, i) => (
                <TableCell key={i} className={i ? "text-right" : "bg-primary/5 text-right font-semibold"}>
                  {!column || column.status === "failed" ? "—" : format(column[key])}
                </TableCell>
              ))}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {(!comparisons?.dca || !comparisons.lumpsum) && <p className="text-xs text-muted-foreground">{s.comparisonUnavailable}</p>}
      <BenchmarkStatus title={s.dcaColumn} result={comparisons?.dca} />
      <BenchmarkStatus title={s.lumpsumColumn} result={comparisons?.lumpsum} />
    </section>
  )
}

function BenchmarkStatus({ title, result }: { title: string; result?: StrategyBenchmark | null }) {
  const { lang, t: { strategy: s } } = useLang()
  if (!result?.status || result.status === "ok") return null
  const info = result.status === "failed" ? strategyFailureLabel(result.code) ?? s.comparisonFailed : s.partialTitle
  return <p>{title} · {lang === "en" && containsCjk(result.message) ? info : result.message || info}</p>
}

function Periods({ result: r }: { result: StrategyBacktestResult }) {
  const { t: { strategy: s } } = useLang()
  const counts = r.action_counts
  const headings = [s.colPlannedDate, s.colActualDate, s.colAction, s.colReason, s.colNav, s.colAmount,
    s.colDrawdownFromHigh, s.colTrailingMaxDrawdown, s.colVolatility, s.colDecisionDataEnd]
  return (
    <>
      <section aria-label={s.actionCountsTitle} className="space-y-2">
        <h3 className="font-semibold">{s.actionCountsTitle}</h3>
        <Facts rows={[
          [strategyActionCountLabel("scheduled"), r.scheduled_periods],
          [strategyActionCountLabel("dca"), counts?.dca ?? r.executed_periods],
          [strategyActionCountLabel("pause"), counts?.pause ?? r.paused_periods],
          [strategyActionCountLabel("review"), counts?.review ?? r.review_periods],
          [strategyActionCountLabel("no_nav"), counts?.no_nav ?? r.no_nav_periods],
          [strategyActionCountLabel("duplicate"), counts?.duplicate ?? r.duplicate_periods],
        ]} />
      </section>
      <section className="space-y-2">
        <h3 className="font-semibold">{s.periodDetailTitle}</h3>
        <p className="text-xs text-muted-foreground">{s.periodDetailHint}</p>
        {!r.periods_detail?.length ? <p>{s.noPeriods}</p> : (
          <Table aria-label={s.periodDetailTitle} containerClassName="max-h-96"
            className="whitespace-nowrap tabular-nums [&_th]:px-2 [&_td]:p-2">
            <TableHeader className="sticky top-0 z-10 bg-card">
              <TableRow>{headings.map((label) => <TableHead key={label}>{label}</TableHead>)}</TableRow>
            </TableHeader>
            <TableBody>
              {r.periods_detail.map((p) => (
                <TableRow key={p.planned_date}>
                  <TableCell className="sticky left-0 bg-card">{p.planned_date}</TableCell>
                  <TableCell>{p.actual_date || "—"}</TableCell>
                  <TableCell>{strategyPeriodActionLabel(p.action)}</TableCell>
                  <TableCell className="min-w-64 max-w-sm whitespace-normal text-xs">
                    {strategyReasonLabel(p.code || p.action, p.reason)}
                  </TableCell>
                  <TableCell>{navStr(p.nav)}</TableCell><TableCell>{money(p.amount)}</TableCell>
                  <TableCell>{pct(p.drawdown_from_high)}</TableCell><TableCell>{pct(p.trailing_max_drawdown)}</TableCell>
                  <TableCell>{pct(p.annualized_volatility)}</TableCell><TableCell>{p.decision_data_end || "—"}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </section>
    </>
  )
}

// The API sends free-text caveats without stable codes. Keep readable service notes and
// localize the known Chinese caveat categories rather than mixing languages.
function englishCaveat(text: string, s: Copy) {
  if (!containsCjk(text)) return text
  if (/费率|申购费|赎回费/.test(text)) return /缺失|未能|未取|按\s*0/.test(text) ? s.feeMissing : s.assumptions[1]
  if (/夏普|现金流/.test(text)) return s.cashFlowCaveat
  if (/分红|拆分|卖出/.test(text)) return s.limitations[2]
  if (/未来收益|投资建议/.test(text)) return s.limitations[0]
  if (/净值未覆盖|重复期|同一净值日/.test(text)) return strategyPartialLabel("partial_coverage") ?? s.partialTitle
  return s.extraCaveat
}

function Results({ response }: { response: StrategyBacktestResponse }) {
  const { lang, t: { strategy: s } } = useLang()
  const r = response.result
  const failed = r.status === "failed"
  const code = r.code || response.code
  const localText = (text?: string) => lang === "en" && containsCjk(text) ? undefined : text?.trim()
  const message = localText(r.message) || localText(response.message)
  const caveats = (r.caveats ?? []).map((text) => lang === "en" ? englishCaveat(text, s) : text)
  const assumptions = r.assumptions?.map(localText).filter((text): text is string => !!text)
  const fee = r.fee_ok == null ? s.feeUnknown : r.fee_ok ? s.feeOk : s.feeMissing
  const coverage: [string, string | number][] = []
  if (r.period_start || r.period_end) coverage.push([s.periodRangeLabel, range(r.period_start, r.period_end)])
  if (r.data_start || r.data_end) coverage.push([s.backtestDataRange, range(r.data_start, r.data_end)])
  if (r.valuation_date) coverage.push([s.valuationDateLabel, r.valuation_date])
  if (r.warmup_bars != null) coverage.push([s.warmupLabel, r.warmup_bars])
  const coverageFacts = coverage.length > 0 && <Facts rows={coverage} />
  const notes = (
    <>
      {!!r.missing_data?.length && <p>{s.missingDataTitle}: {r.missing_data.map(strategyMissingDataLabel).join(" · ")}</p>}
      <p className={r.fee_ok ? "text-muted-foreground" : "font-medium text-destructive"}>{fee}</p>
      {caveats.length > 0 && (
        <section className="space-y-1">
          <h3 className="font-semibold">{failed ? s.failedCaveatsTitle : s.backendExtraTitle}</h3>
          <Bullets items={[...new Set(caveats)]} />
        </section>
      )}
    </>
  )
  // Even populated comparison fields cannot turn a failed run into a valid return.
  if (failed) {
    const hasPeriods = !!r.periods_detail?.length
    return (
      <div className="min-w-0 space-y-5">
        <section role="alert" className="space-y-2 rounded-lg border border-warning/50 p-3">
          <h3 className="font-semibold">{s.failedTitle}</h3>
          <p>{message || strategyFailureLabel(code) || s.runFailed}</p>
          {code && <p className="text-xs">{s.failedCodeLabel}: {code}</p>}
          <p>{hasPeriods ? s.failedActionsOnly : s.failedNoMetrics}</p>
          {notes}
        </section>
        {coverageFacts}
        {hasPeriods && <Periods result={r} />}
      </div>
    )
  }
  return (
    <div className="min-w-0 space-y-5 border-t pt-4">
      {r.status === "partial" && (
        <section role="status" className="space-y-1 rounded-lg border border-warning/50 p-3">
          <h3 className="font-semibold">{s.partialTitle}</h3>
          <p>{message || strategyPartialLabel("partial_coverage")}</p>
        </section>
      )}
      {coverageFacts}
      {notes}
      <Comparison response={response} />
      <Periods result={r} />
      <section className="space-y-2 border-t pt-4">
        <h3 className="font-semibold">{s.backtestNotesTitle}</h3>
        {localText(r.fee_note) && <p><strong>{s.feeTitle}: </strong>{localText(r.fee_note)}</p>}
        <p><strong>{s.navConfirmTitle}: </strong>{localText(r.nav_confirmation) || s.navConfirmText}</p>
        <p><strong>{s.decisionRuleTitle}: </strong>{localText(r.decision_data_rule) || s.decisionRuleText}</p>
        <h4 className="font-medium">{s.assumptionsTitle}</h4>
        <Bullets items={assumptions?.length ? assumptions : s.assumptions} />
        <h4 className="font-medium">{s.limitationsTitle}</h4>
        <Bullets items={s.limitations} />
      </section>
    </div>
  )
}
