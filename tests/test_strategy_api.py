"""单基金策略网页接口：真实路由、临时 SQLite、内存净值与费率。"""

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from zfundpilot import analysis, api, backtest, config, db, fetch_fund, strategy
from zfundpilot.models import Fund, NavPoint

CODE = "000021"
BASE = "/api/strategies"
URL = f"{BASE}/{CODE}"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "api.db"))
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config, "AUTH_ENABLED", True)
    monkeypatch.setattr(config, "AUTH_SECRET", "strategy-test-only")
    monkeypatch.setattr(api, "_REQ_LOGS", {})
    monkeypatch.setattr(api, "_REQ_SWEEP_COUNTER", 0)
    monkeypatch.setattr(strategy, "_local_today", lambda: "2024-03-15")
    db.init_db()
    db.upsert_fund(Fund(CODE, "策略示例", "指数型"))
    first = date(2024, 1, 1)
    db.upsert_nav_batch(
        NavPoint(CODE, (first + timedelta(days=i)).isoformat(), 1.0) for i in range(75)
    )
    analysis.clear_analysis_cache()

    def local_nav(code, start, end):
        assert code == CODE
        return db.get_nav_history_by_period(code, start, end), "database"

    monkeypatch.setattr(backtest, "readonly_nav_rows", local_nav)
    monkeypatch.setattr(fetch_fund, "fetch_fund_fee_rates", lambda code: fetch_fund.FeeRates(code))
    web = TestClient(api.app)
    web.headers.update({"Authorization": f"Bearer {api._create_token()}"})
    yield web
    web.close()
    analysis.clear_analysis_cache()


def audits(action):
    return [
        json.loads(row["detail"]) for row in db.fetch_audit_logs(100) if row["action"] == action
    ]


def assert_error(response, status):
    assert response.status_code == status
    body = response.json()
    assert body["error"]["code"] == {404: "not_found", 422: "validation_error"}[status]
    assert body["detail"] and body["error"]["message"]
    assert body["error"]["request_id"] == body["request_id"] == response.headers["X-Request-ID"]


def test_web_session_required(client):
    client.headers.pop("Authorization")
    for method, path in [
        ("GET", BASE),
        ("GET", f"{BASE}/defaults/{CODE}"),
        ("GET", URL),
        ("PUT", URL),
        ("DELETE", URL),
        ("POST", f"{URL}/backtest"),
    ]:
        assert client.request(method, path).status_code == 401


def test_crud_defaults_history_and_audit(client):
    defaults = client.get(f"{BASE}/defaults/{CODE}").json()
    assert defaults["ok"] and defaults["strategy"]["goal"] == "long_term_growth"
    assert defaults["strategy"]["horizon_years"] == 5
    assert client.get(BASE).json() == {"ok": True, "items": []}
    assert_error(client.get(URL), 404)
    assert_error(client.delete(URL), 404)
    assert_error(client.post(f"{URL}/backtest", json={}), 404)
    assert_error(client.get(f"{BASE}/defaults/999999"), 404)
    assert_error(client.put(f"{BASE}/999999", json={}), 404)

    created = client.put(URL, json={"budget_amount": 500, "note": "仅保存不记录内容"}).json()
    assert created["ok"] and created["created"]
    assert created["strategy"]["fund_code"] == CODE
    assert created["strategy"]["goal"] == defaults["strategy"]["goal"]
    assert created["evaluation"]["action"] == "dca"
    assert created["position_available"] is True and created["position"] is None
    changed = client.put(URL, json={"cadence": "biweek"}).json()
    assert changed["ok"] and not changed["created"]
    assert changed["strategy"]["budget_amount"] == 500
    assert changed["strategy"]["cadence"] == "biweek"
    detail = client.get(URL).json()
    assert changed == {**detail, "created": False}
    assert client.get(BASE).json()["items"] == [
        {key: detail[key] for key in ("strategy", "evaluation", "position", "position_available")}
    ]
    historical = client.get(URL, params={"as_of": "2024-02-28"}).json()["evaluation"]
    assert historical["code"] == "insufficient_history"
    assert historical["metrics"]["latest_nav_date"] == historical["as_of"] == "2024-02-28"
    assert historical["metrics"]["data_points"] == 59
    assert client.delete(URL).json() == {"ok": True, "deleted": True}
    assert_error(client.get(URL), 404)
    assert audits("fund_strategy_delete") == [{"fund_code": CODE}]
    saves = audits("fund_strategy_save")
    assert len(saves) == 2
    assert {"fund_code": CODE, "created": True, "fields": ["budget_amount", "note"]} in saves
    assert {"fund_code": CODE, "created": False, "fields": ["cadence"]} in saves


def test_position_failure_is_not_reported_as_no_holdings(client, monkeypatch):
    def unavailable():
        raise RuntimeError("synthetic position failure")

    assert client.put(URL, json={}).status_code == 200
    for detail in (client.get(URL).json(), client.get(BASE).json()["items"][0]):
        assert detail["position_available"] is True and detail["position"] is None
    monkeypatch.setattr(analysis, "calculate_positions", unavailable)
    for detail in (
        client.put(URL, json={"cadence": "week"}).json(),
        client.get(URL).json(),
        client.get(BASE).json()["items"][0],
    ):
        assert detail["position_available"] is False and detail["position"] is None
        assert detail["evaluation"]["action"] == "dca"


def test_bad_inputs_are_structured_and_do_not_overwrite(client):
    assert client.put(URL, json={}).status_code == 200
    saved = db.get_fund_strategy(CODE)
    assert_error(client.get(f"{BASE}/21"), 422)
    for as_of in ("2024-03-16", "2024-02-30", "20240228", "2024-W05-1"):
        assert_error(client.get(URL, params={"as_of": as_of}), 422)
    for invalid in (
        {"fund_code": "000022"},
        {"budget_amount": True},
        {"budget_amount": -1},
        {"budget_amount": 0.004},
        {"budget_amount": 100_000_001},
        {"max_drawdown_limit": 0.15},
        {"resume_drawdown": 0.15},
        {"goal": "bad"},
        {"note": "长" * 201},
    ):
        assert_error(client.put(URL, json=invalid), 422)
    for invalid in (
        {"start_date": "bad"},
        {"start_date": "2024-02-01", "end_date": "2024-02-01"},
        {"start_date": "2024-02-02", "end_date": "2024-02-01"},
        {"start_date": "1990-01-01", "end_date": "2024-02-01"},
        {"start_date": "0003-01-01", "end_date": "9998-12-31"},
        {"budget_amount": 100},
    ):
        assert_error(client.post(f"{URL}/backtest", json=invalid), 422)
    assert db.get_fund_strategy(CODE) == saved
    assert len(audits("fund_strategy_save")) == 1
    assert not audits("fund_strategy_backtest")


def test_backtest_route_success_and_failure_audited(client):
    assert client.put(URL, json={"cadence": "week"}).status_code == 200
    dates = {"start_date": "2024-03-01", "end_date": "2024-03-15"}
    response = client.post(f"{URL}/backtest", json=dates)
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] and body["fund_code"] == body["strategy"]["fund_code"] == CODE
    result = body["result"]
    assert result["status"] == "ok" and result["executed_periods"] == 3
    assert result["periods_detail"][0]["decision_data_end"] == "2024-02-29"
    assert body["comparisons"]["dca"]["total_periods"] == 3
    assert body["comparisons"]["lumpsum"]["invested_capital"] == 3000
    assert audits("fund_strategy_backtest") == [
        {
            "fund_code": CODE,
            "period_start": dates["start_date"],
            "period_end": dates["end_date"],
            "status": "ok",
            "executed_periods": 3,
        }
    ]
    failed = client.post(
        f"{URL}/backtest", json={"start_date": "2024-01-01", "end_date": "2024-01-15"}
    )
    assert failed.status_code == 200
    assert failed.json()["result"]["status"] == "failed"
    assert failed.json()["result"]["total_return"] is None
    assert any(a["status"] == "failed" for a in audits("fund_strategy_backtest"))


def test_strategy_backtest_rate_limit_is_shared_across_codes_not_reads(client, monkeypatch):
    assert client.put(URL, json={"budget_amount": 100_000_000}).status_code == 200
    calls = []

    def stub(code, **kwargs):
        calls.append(code)
        return {
            "fund_code": code,
            "result": {
                "period_start": "2024-03-01",
                "period_end": "2024-03-15",
                "status": "ok",
                "executed_periods": 1,
            },
        }

    monkeypatch.setattr(strategy, "run_strategy_backtest", stub)
    for _ in range(60):
        assert client.post(f"{URL}/backtest", json={}).status_code == 200
    blocked = client.post(f"{BASE}/000022/backtest", json={})
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert 1 <= int(blocked.headers["Retry-After"]) <= 60
    assert len(calls) == 60
    assert client.get(BASE).status_code == 200
    assert client.get(URL).status_code == 200
