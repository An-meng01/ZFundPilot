import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { api } from "./client"

const fetchMock = vi.fn()

beforeEach(() => {
  fetchMock.mockReset().mockResolvedValue({ ok: true, status: 200, json: async () => ({ ok: true }) })
  vi.stubGlobal("fetch", fetchMock)
})

afterEach(() => { vi.unstubAllGlobals() })

function requests() {
  return fetchMock.mock.calls.map((call) => {
    const [url, init] = call as [string, RequestInit]
    return {
      url,
      method: init.method ?? "GET",
      body: init.body === undefined ? undefined : JSON.parse(String(init.body)),
    }
  })
}

describe("单基金策略客户端", () => {
  it("列表用 GET，未指定日期时回测提交空对象", async () => {
    await api.getStrategies()
    await api.runStrategyBacktest("000001")
    expect(requests()).toStrictEqual([
      { url: "/api/strategies", method: "GET", body: undefined },
      { url: "/api/strategies/000001/backtest", method: "POST", body: {} },
    ])
  })

  it.each([
    ["000001", "000001"],
    ["00/01 ?#%", "00%2F01%20%3F%23%25"],
  ])("基金代码 %s 保留前导零并按单个路径段编码，校验方法与请求体", async (code, encoded) => {
    const base = `/api/strategies/${encoded}`
    const config = { budget_amount: 750, max_drawdown_limit: 0.3, note: "每月复核" }
    const dates = { start_date: "2025-01-01", end_date: "2025-12-31" }
    await api.getStrategy(code)
    await api.getStrategyDefaults(code)
    await api.saveStrategy(code, config)
    await api.runStrategyBacktest(code, dates)
    await api.deleteStrategy(code)
    expect(requests()).toStrictEqual([
      { url: base, method: "GET", body: undefined },
      { url: `/api/strategies/defaults/${encoded}`, method: "GET", body: undefined },
      { url: base, method: "PUT", body: config },
      { url: `${base}/backtest`, method: "POST", body: dates },
      { url: base, method: "DELETE", body: undefined },
    ])
  })
})
