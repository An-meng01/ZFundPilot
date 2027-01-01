# 单基金投资策略

ZFundPilot 的单基金策略用于**分析、模拟和提醒**，帮助用户把“买什么、按什么节奏买、什么时候应该停下来复核”写成可检验的规则。策略不连接券商、不自动下单，也不承诺收益；实际买卖由用户决定并执行。

## 1. 按基金隔离

- 每只基金一份策略，以 `fund_code` 为主键，完整保留六位代码的前导零。
- 目标、期限、预算、定投频率、风险上限、暂停/恢复阈值、备注均属于该基金，修改甲基金不会读取或写入乙基金的配置、判断或回测结果。
- 同一份净值数据下，策略判断和回测都是纯计算：不会写交易流水、定投计划、提醒或提案。
- 策略配置本身会进入普通备份（`fund_strategies` 表），预检会复用策略校验拒绝非法/损坏的策略行，但不进入账本与定投计划；旧 v2 备份缺少该表时预览告警，恢复后策略置空。

## 2. 策略参数

| 字段 | 含义 | 约束 / 默认 |
| --- | --- | --- |
| `goal` | 投资目标 | `capital_preservation` 本金优先、`stable_income` 稳健收益、`balanced_growth` 均衡增长、`long_term_growth` 长期成长；创建时按基金类型取默认值（见下表） |
| `horizon_years` | 计划持有期限（年） | 0.5–30；创建时按基金类型取默认值（见下表） |
| `budget_amount` | 每期定投预算（元，含申购费） | 0 < 预算 ≤ 1 亿元；默认 1000 |
| `cadence` | 定投频率 | `month` / `biweek` / `week`；默认 `month` |
| `max_drawdown_limit` | 可承受的最大回撤上限 | 0 < 上限 ≤ 1；超过时提示复核 |
| `max_volatility_limit` | 可承受的年化波动率上限 | 0 < 上限 ≤ 2；超过时提示复核 |
| `pause_drawdown` | 暂停新增定投的回撤线 | 0 < 暂停线 < 最大回撤上限 |
| `resume_drawdown` | 恢复定投的回撤线 | 0 ≤ 恢复线 < 暂停线 |
| `note` | 备注 | 最多 200 字 |

创建时省略的目标、期限和风险参数按基金类型取默认值；更新时省略的字段保留原值。默认值只是起点，不代表适合所有人，尤其期限必须与资金实际可用时间匹配：

| 基金类型 | 默认目标 | 默认期限 | 最大回撤上限 | 年化波动上限 | 暂停线 | 恢复线 |
| --- | --- | --- | --- | --- | --- | --- |
| 货币型 | 本金优先 | 1 年 | 1% | 1% | 0.5% | 0.2% |
| 债券型 | 稳健收益 | 2 年 | 6% | 7% | 3% | 1.5% |
| 混合型 | 均衡增长 | 3 年 | 30% | 30% | 15% | 7% |
| 指数型 | 长期成长 | 5 年 | 35% | 35% | 15% | 7% |
| 股票型 | 长期成长 | 5 年 | 40% | 40% | 18% | 8% |
| QDII | 长期成长 | 5 年 | 40% | 40% | 18% | 8% |
| 其它 / 未知 | 均衡增长 | 3 年 | 25% | 25% | 12% | 6% |

## 3. 当前判断

判断只使用评估日及之前已经确认的净值，不联网补数。

- 观察窗口：最近 252 个有效净值日；最少需要 60 个有效净值日。
- 指标：
  - 自窗口高点回撤 = 最新净值 / 窗口内最高净值 − 1（负数，0 表示处于高点）。
  - 最大回撤：复用 `risk.calculate_max_drawdown`，返回负数。
  - 年化波动率：复用 `risk.calculate_volatility`，按日收益标准差年化。
- 判断顺序（先命中先返回）：
  1. 无净值：复核，`no_data`，缺失项 `nav_history`。
  2. 有效净值少于 60 个：复核，`insufficient_history`，缺失项 `history_bars`。
  3. 最新净值距评估日超过 10 个自然日：复核，`stale_nav`，缺失项 `fresh_nav`。
  4. 最大回撤超过最大回撤上限：复核，`risk_drawdown_exceeded`。
  5. 年化波动率超过波动率上限：复核，`risk_volatility_exceeded`。
  6. 自高点回撤达到暂停线：暂停新增定投，`drawdown_pause`。
  7. 自高点回撤仍高于恢复线（介于恢复线与暂停线之间）：暂缓观察，`drawdown_watch`，动作为复核。
  8. 以上均未触发：可按计划定投，`dca_ok`。此时回撤不高于恢复线，风险指标在上限内。

“复核”表示先不新增定投，由用户检查风险承受能力、资金安排和基金情况；“暂停”仅暂停该基金的新增定投，不代表卖出。恢复条件为回撤回落至恢复线以内且风险指标未超上限；策略不会自动卖出或自动修改定投计划。

接口同时返回：

- `conditions`：每项条件的实际值、阈值、单位和状态，前端据此展示“指标值 vs 阈值”；
- `metrics`：最新净值及日期、数据点数量、窗口起止、回撤、波动率、区间收益、净值滞后天数；
- `missing_data`：缺失项代码列表；
- `position` / `position_available`：该基金当前跨渠道合计持仓（份额、市值、成本、浮动盈亏、收益率、组合权重），仅作为判断背景，不参与触发。`position_available=false` 表示持仓上下文读取失败（此时 `position=null`）；为 `true` 且 `position=null` 才表示当前没有该基金持仓；
- `reason` / `params`：中文原因与可复用的数值参数，前端按稳定代码提供中英文文案。

## 4. 历史回测口径

回测复用 `backtest.py` 的日期生成、净值清洗、费用与 XIRR/夏普计算，以及 `risk.py` 的回撤/波动计算。

- **区间**：`start_date` 至 `end_date`（含端点，`start_date < end_date`）。省略 `end_date` 时取最新净值日；省略 `start_date` 时按 `horizon_years × 365` 天向前推算。单次回测最大跨度约 30 年（10,980 天）、最多 2,000 个计划期，超出返回 422；策略回测接口按 IP 限流 60 次/分钟（不同基金共享额度）。
- **预热数据**：允许使用区间开始前最多 730 天的已确认净值，为区间内较早的计划期提供回撤/波动历史；预热数据不产生买入。
- **计划期**：沿用 `backtest._generate_investment_dates`。月频首期不早于起点，其后每月 1 日；周频每 7 天；双周频每 14 天。
- **决策时点**：每个计划期仅使用确认净值日**之前**的已确认净值（严格 `< actual_date`），不使用确认日当天或之后的净值，因此不会用未来数据判断。
- **净值确认**：计划扣款日遇非净值日，顺延到之后首个可用净值日；同一净值日只执行首个已触发的计划期，其余记为 `duplicate`。买入按该确认净值成交，不做未知净值的 T+1 模拟。
- **暂停/复核**：判断为 `pause` 或 `review` 的计划期不买入；`review` 包括观察区、风险上限、数据不足或净值过期。
- **费用**：每期申购费按 `budget_amount` 与公开费率分档快照计算；期末赎回费按 FIFO 持有期估算；费率缺失时按 0 计并写入 `fee_ok=false` 与 caveats。
- **分红/拆分**：不模拟分红、拆分与红利再投资，只用单位净值，与现有定投回测口径一致。
- **期末估值**：使用区间内最后一个可用净值日；XIRR、赎回费和净值曲线均以该日为准。
- **对照**：同期普通定投使用相同预算与频率；一次性投入使用同期普通定投的总投入作为本金。策略实际投入可能因暂停/复核而更少。
- **失败结果**：回测区间有效净值少于 2 个、没有可执行计划期或策略始终未触发定投时，返回 `status="failed"` 与明确原因；`invested_capital`、`total_fees`、`final_value`、`redemption_fee`、`net_final_value`、`total_return`、`annualized_return`、`max_drawdown`、`sharpe_ratio` 全部为 `null`，前端不展示收益/对照指标。区间只有预热数据、没有任何计划期时记为 `no_periods`；区间有效净值不足 2 个记为 `insufficient_nav`；有数据但所有计划期均未触发记为 `no_investments`；计划期明细、动作计数、原因与 caveats 保留用于解释。
- **只读**：默认通过 `backtest.readonly_nav_rows` 读取净值；数据不足时只在内存中补数，不写 `nav_history`。回测不写账本、定投计划、提醒或提案；也可注入只读数据提供器用于测试/Agent 场景。

回测结果包含 `period_start/period_end`、实际数据起止、`warmup_bars`、`valuation_date`、费用与费率状态、`fee_note`、`nav_confirmation`、`decision_data_rule`、`assumptions`、`caveats`，以及每个计划期的动作、原因和当时可见的指标快照。

## 5. HTTP 接口

所有接口使用网页登录鉴权（与现有 `/api/*` 一致）。错误沿用统一错误包。

### 5.1 列表

`GET /api/strategies`

```json
{ "ok": true, "items": [ { "strategy": {}, "evaluation": {}, "position_available": true, "position": null } ] }
```

### 5.2 单只基金详情

`GET /api/strategies/{fund_code}`（可选 `?as_of=YYYY-MM-DD`，用于回看某日判断，不得晚于今天）

未配置返回 404。响应：

```json
{
  "ok": true,
  "strategy": {
    "fund_code": "000001", "fund_name": "示例基金", "fund_type": "混合型",
    "sector": "", "risk_level": "中风险",
    "goal": "balanced_growth", "horizon_years": 3, "budget_amount": 1000,
    "cadence": "month", "max_drawdown_limit": 0.3, "max_volatility_limit": 0.3,
    "pause_drawdown": 0.15, "resume_drawdown": 0.07, "note": "",
    "created_at": "2027-01-01 10:00:00", "updated_at": "2027-01-01 10:00:00"
  },
  "evaluation": {
    "as_of": "2027-01-01", "action": "dca", "code": "dca_ok",
    "reason": "……", "params": {}, "missing_data": [],
    "conditions": [
      { "key": "history", "actual": 120, "threshold": 60, "unit": "count", "status": "ok" },
      { "key": "freshness", "actual": 3, "threshold": 10, "unit": "days", "status": "ok" },
      { "key": "max_drawdown", "actual": 0.18, "threshold": 0.3, "unit": "ratio", "status": "ok" },
      { "key": "volatility", "actual": 0.22, "threshold": 0.3, "unit": "ratio", "status": "ok" },
      { "key": "pause_drawdown", "actual": 0.05, "threshold": 0.15, "unit": "ratio", "status": "ok" },
      { "key": "resume_drawdown", "actual": 0.05, "threshold": 0.07, "unit": "ratio", "status": "ok" }
    ],
    "metrics": {
      "latest_nav": 1.2345, "latest_nav_date": "2026-12-31",
      "data_points": 120, "lookback_bars": 252, "lookback_points": 120,
      "data_start": "2026-07-01", "data_end": "2026-12-31",
      "lookback_start": "2026-07-01",
      "drawdown_from_high": -0.05, "trailing_max_drawdown": -0.18,
      "annualized_volatility": 0.22, "period_return": 0.08, "stale_days": 3
    }
  },
  "position_available": true,
  "position": {
    "held": true, "shares": 1000, "market_value": 1234.5,
    "total_cost": 1000, "unrealized_pnl": 234.5,
    "return_rate": 0.2345, "weight": 0.1, "latest_nav_date": "2026-12-31"
  }
}
```

`action` 仅取 `dca` / `pause` / `review`。条件状态取 `ok` / `triggered` / `watch` / `missing`。`conditions` 中回撤类的 `actual` 与阈值都是正的“回撤幅度”，数值越大回撤越深；`metrics` 中 `drawdown_from_high` / `trailing_max_drawdown` 沿用项目惯例保留负数符号。

### 5.3 默认参数

`GET /api/strategies/defaults/{fund_code}`

返回 `{ "ok": true, "strategy": { ...未保存的默认配置 } }`，基金不存在返回 404。

### 5.4 保存

`PUT /api/strategies/{fund_code}`，创建或更新，返回与详情相同结构并附 `"created": true|false`。请求中省略的字段在创建时取默认值、更新时保留原值。

### 5.5 删除

`DELETE /api/strategies/{fund_code}` → `{ "ok": true, "deleted": true }`。未配置返回 404。

### 5.6 回测

`POST /api/strategies/{fund_code}/backtest`

```json
{ "start_date": "2023-01-01", "end_date": "2026-12-31" }
```

两个日期均可省略。返回：

```json
{
  "ok": true,
  "fund_code": "000001", "fund_name": "示例基金",
  "strategy": { "...": "策略配置" },
  "result": {
    "fund_code": "000001", "strategy": "strategy", "status": "ok", "code": "",
    "period_start": "2023-01-01", "period_end": "2026-12-31",
    "scheduled_periods": 48, "executed_periods": 40, "paused_periods": 5,
    "review_periods": 2, "no_nav_periods": 0, "duplicate_periods": 1,
    "action_counts": { "dca": 40, "pause": 5, "review": 2, "no_nav": 0, "duplicate": 1 },
    "warmup_bars": 250, "fee_ok": true,
    "fee_note": "……", "nav_confirmation": "……", "decision_data_rule": "……",
    "assumptions": [], "caveats": [],
    "periods_detail": [
      {
        "planned_date": "2025-01-01", "actual_date": "2025-01-02",
        "action": "review", "code": "drawdown_watch", "reason": "……",
        "nav": 1.23, "amount": 0, "fee": 0, "invested": 0, "shares": 0,
        "cumulative_shares": 0, "cumulative_invested": 0,
        "decision_data_end": "2024-12-31", "data_points": 120,
        "drawdown_from_high": -0.1, "trailing_max_drawdown": -0.2,
        "annualized_volatility": 0.24
      }
    ]
  },
  "comparisons": { "dca": { "...": "BacktestResult" }, "lumpsum": { "...": "BacktestResult" } }
}
```

`result` 兼容现有 `BacktestResult` 字段，另加策略专属统计。`action` 取 `dca` / `pause` / `review` / `no_nav` / `duplicate`。`comparisons.dca` 在同期定投对照自身失败时可能为 `null`，`comparisons.lumpsum` 在无有效同期定投时也可能为 `null`；前端只对有效对照展示指标。

## 6. 如何为每只基金制定策略

策略不是预测涨跌，而是事先写下：**这笔钱多久不用、每期投多少、能承受多大回撤、什么情况下暂停新增、什么情况下恢复、什么情况下必须复核**。同一只基金，不同资金用途和风险承受能力的人，参数可以完全不同；没有“最优参数”。

### 6.1 制定顺序

1. **先定资金用途与期限**。只有确定在计划期限内不急用的钱才适合按该期限配置。权益类通常需要 3–5 年以上，债券类 1–3 年，货币类更短；期限越短，越不应把高波动资产作为主要定投对象。
2. **写清目标**。目标用于约束行为：本金优先/稳健收益更强调回撤与流动性；均衡增长/长期成长可以接受更大的阶段波动。目标不会自动放宽风险上限，风险上限由你真实能承受的损失决定。
3. **从基金类型的默认风险线开始**（见第 2 节表），再按自己的承受能力调整。默认值只是常见起点，不是推荐。若基金近一年的最大回撤已经高于你填的上限，当前判断会直接提示复核；**不要为了让它变成“定投”而随意抬高上限**，应先判断自己是否真的能承受，或换一只更匹配的基金。
4. **设置暂停线与恢复线**：恢复线 < 暂停线 < 最大回撤上限。默认通常让暂停线约为风险上限的一半、恢复线约为暂停线的一半。暂停线越靠近风险上限，暂停越少但回撤更深；越靠近 0，暂停越频繁、越容易错过反弹。恢复线越低，恢复越晚；恢复线越高，越早恢复，但也更容易反复。两条线应形成“先暂停、后确认恢复”的缓冲。
5. **设置预算与频率**：预算必须是每期都能长期拿出的闲钱，且是**每期**金额，不是总预算。月频最简单；周/双周更细但操作更频繁。注意基金起购金额、限购和申赎费；预算不要占用应急金或短期要还的钱。
6. **保存后看当前判断**。判断会给出动作、实际指标、阈值和缺失项。暂停/复核只影响新增定投，不代表卖出；恢复条件满足时动作回到可按计划定投。
7. **用回测检验规则是否可持续**。选择包含至少一段明显回撤的历史区间，对比策略、同期普通定投和一次性投入。回测用于理解规则代价，不是用来挑选最赚钱的参数；不要为了让历史曲线好看而反复调阈值。

### 6.2 按基金类型的起点示例

以下是帮助起步的示例，不是投资建议；最终参数应结合收入、负债、应急资金、投资期限和真实风险承受能力确定。

| 基金类型 | 典型目标 / 期限 | 预算与频率起点 | 风险上限起点 | 暂停 / 恢复线 | 复核时额外看什么 |
| --- | --- | --- | --- | --- | --- |
| 货币型 | 本金优先 / 0.5–1 年 | 每月，闲钱 | 最大回撤 1% / 波动 1% | 0.5% / 0.2% | 收益是否仍明显高于活期、快速赎回额度、费率；通常不需要复杂分批 |
| 债券型（纯债/短债） | 稳健收益 / 1–3 年 | 每月 | 最大回撤 6% / 波动 7% | 3% / 1.5% | 久期、信用债占比、可转债暴露、机构持有集中度、流动性 |
| 混合型 | 均衡增长 / 3–5 年 | 每月或每两周 | 最大回撤 30% / 波动 30% | 15% / 7% | 权益仓位、风格漂移、经理变更、行业集中度 |
| 指数型（宽基） | 长期成长 / 5 年以上 | 每月或每两周 | 最大回撤 35% / 波动 35% | 15% / 7% | 跟踪指数、估值水位、费率、跟踪误差；估值不自动参与触发 |
| 股票型/主动权益 | 长期成长 / 5 年以上 | 每月 | 最大回撤 40% / 波动 40% | 18% / 8% | 经理与风格稳定性、前十大持仓/行业集中、规模变化、回撤是否来自风格暴露 |
| QDII | 长期成长 / 5 年以上 | 每月 | 最大回撤 40% / 波动 40% | 18% / 8% | 汇率、海外市场、QDII 额度/限购、净值滞后与节假日差异 |
| 行业/主题基金 | 长期成长或均衡增长 / 5 年以上 | 每月，且控制总仓位 | 不超过你能承受的损失；高集中度可更保守 | 根据风险上限按比例设 | 主题是否过热、单一行业/个股集中、与已有持仓是否重叠；若无法承受 30%+ 回撤，不应仅靠调高阈值解决 |

### 6.3 判断后的行动

- **可按计划定投（dca）**：只是说当前净值派生指标和你的阈值允许按预算执行；不保证未来收益，也不代表应该加仓超过预算。
- **暂停新增（pause）**：只暂停该基金的新增定投。已有持仓继续持有，卖出需要另行决定；策略不会自动卖出或修改定投计划。
- **先复核（review）**：可能是数据不足/过期、风险指标超过上限，或回撤位于观察区。复核时至少检查：基金类型/持仓/行业与经理是否变化、自身收入与应急金是否变化、当前该基金在组合中的权重、是否有更好或更匹配的替代；在这些问题没有弄清前，不新增。
- **持仓背景**：页面展示该基金当前跨渠道合计持仓与组合权重，仅作判断背景，不自动触发动作。若需要控制单一基金权重，应结合组合再平衡；本策略不自动做组合再平衡。
- **没有自动卖出**：止盈止损、主动卖出和再平衡不在本策略自动规则内；已有交易/提醒功能可辅助，但仍由你决定。

### 6.4 什么时候需要重新设定

收入/负债/应急金变化、资金使用期限变化、风险承受能力变化、基金类型/经理/策略明显变化、持仓集中度显著上升，或连续触发复核时，重新审视参数；不要因为短期涨跌频繁改阈值。修改一只基金的策略只影响该基金，其他基金的参数和结果不变。

## 7. 边界与限制

- 当前规则基于净值派生指标与用户阈值，不使用基金经理、估值百分位、宏观预测或新闻情绪；这些信息可作为复核清单的一部分，但不会自动改变判断。
- 年化波动率和最大回撤是历史统计，不等于未来最大损失；阈值越紧，暂停/复核越频繁，可能错过反弹。
- 回测没有模拟主动卖出、止盈止损、分红、拆分、红利再投资、限购、暂停申购、赎回到账时间和税费。
- 策略配置与回测都不是投资建议。请结合自身收入、负债、流动性需求和风险承受能力使用。
