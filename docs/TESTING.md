# 测试与平台适配指南

这份文档记录本项目在 Windows 本机、Linux/CI 和 macOS 桌面环境下的测试方式、平台专属跳过规则，以及开发过程中验证过的实用技巧。命令默认在仓库根目录、PowerShell 下执行。

## 1. 快速选择

改了什么就看对应范围，先用定向测试迭代，再跑全量。**任何可能导入 `zfundpilot.config` 的 Python 测试或脚本（包括定向测试），都要先在进程启动前设置独立 `ZFUNDPILOT_HOME`**：`config.py` 在导入时就可能读取或初始化真实 `data/`（认证、账本、净值库），不能等测试开始后再补 patch。最小写法（在仓库根目录；`tmp/` 已被 git 忽略）：

```powershell
$tmp = Join-Path (Get-Location) ("tmp\test-home-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $tmp -Force | Out-Null
$env:ZFUNDPILOT_HOME = $tmp
try {
    .venv\Scripts\python.exe -m pytest -q tests/test_strategy.py
} finally {
    Remove-Item Env:ZFUNDPILOT_HOME -ErrorAction SilentlyContinue
    $resolved = (Resolve-Path -LiteralPath $tmp -ErrorAction SilentlyContinue).Path
    if ($resolved -and $resolved.StartsWith((Join-Path (Get-Location) "tmp") + [IO.Path]::DirectorySeparatorChar)) {
        Remove-Item -Recurse -Force -LiteralPath $resolved
    }
}
```

不要指向真实 `data/`，也不要删除不属于本次任务创建的目录。GPT 在项目内自测同样遵守本前置；测试进程必须只写这个临时 home 和临时 SQLite，并使用合成数据。

| 改动 | 建议命令（定向） |
| --- | --- |
| 单基金策略 / 回测 / 备份 | `.venv\Scripts\python.exe -m pytest -q tests/test_strategy.py tests/test_strategy_api.py tests/test_backup_service.py tests/test_notifications.py` |
| API / 鉴权 / 限流 | `.venv\Scripts\python.exe -m pytest -q tests/test_api_b6_security.py tests/test_api_validation.py` |
| 备份 | `.venv\Scripts\python.exe -m pytest -q tests/test_backup_service.py tests/test_backup_http.py` |
| 前端策略页 / 客户端 | `cd frontend; npx vitest run src/pages/Strategy.test.tsx src/api/strategyClient.test.ts` |
| 前端全量 | `cd frontend; npm test`（不要与后端全量并发运行） |
| 前端类型 + 构建 | `cd frontend; npx tsc --noEmit; npm run build` |
| 桌面端 JS | `node --test desktop/test/*.test.cjs` |

## 2. 全量后端测试（必须隔离 home）

如果本机 `data/auth.json` 已开启认证，部分假定“无认证”的 API 测试会返回 401；这是测试环境假设，不是产品失败。**不要为了让测试通过而删除或修改真实 `data/`**。使用第 1 节的临时 home 写法，只把 pytest 命令换成：

```powershell
.venv\Scripts\python.exe -m pytest -q -rs
```

全量后端约 2,000 项；Windows 本机实测约 8–15 分钟（视负载而定，建议放后台）。Windows 隔离 home 的预期结果是约 **2028 passed、8 skipped、0 failed**：7 项 POSIX 权限测试 + 1 项 macOS 路径测试；用 `-rs` 可看到跳过原因。只改策略/备份/前端时不必每次跑全量；但哪怕只跑定向测试也必须先隔离。若测试访问真实数据，先检查 `tests/` 夹具是否 patch 了 `config.DB_PATH` 或 `DATA_DIR`。

## 3. 平台专属测试

### Windows

- `tests/test_data_permissions.py`：POSIX mode bits 测试在 Windows 整文件跳过（7 项 `skipped`），属预期。
- `tests/test_desktop_runtime.py::TestFrozenDataDir::test_macos_uses_application_support`：在 Windows 上跳过；macOS 路径语义由 macOS/Linux 环境执行。
- `tests/test_mcp_server.py`：不跳过，但测试 fixture 会清掉 `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`/`NO_PROXY`（含小写），避免本机代理或带方括号的 `NO_PROXY` 影响 `httpx` 客户端构造。测试本身不需要网络。
- Windows 上用 `.venv\Scripts\python.exe`，不要用系统 Python；不要假设 POSIX 路径分隔符或权限位。

### Linux / CI

- `.github/workflows/ci.yml` 在 `ubuntu-latest` 运行后端 pytest、Ruff、前端 `npm test`/`build` 和桌面 JS 测试。
- 平台无关的后端/前端测试应在 Linux CI 通过；测试环境本身不要依赖本机代理、登录状态或真实数据。

### macOS

- `desktop/` 的 Electron 客户端与打包流程仅适用于 macOS；`.github/workflows/desktop-macos.yml` 在 `macos-15` 上构建和冒烟。
- 桌面运行时测试中的 macOS 路径用例在 macOS 上运行；Windows 跳过，Linux 的单元测试可继续覆盖路径拼接逻辑。

## 4. 跳过原则

只在**行为本身与操作系统绑定、且当前主机无法验证**时使用 `pytest.mark.skipif(..., reason="...")`，并让目标系统的 CI/本地继续运行它。不要用 skip 掩盖产品缺陷或环境问题：

- 登录状态导致 401 → 用临时 `ZFUNDPILOT_HOME` 隔离，不跳过。
- 本机代理环境变量导致 HTTP 客户端构造失败 → 在 fixture 中清理代理变量，不跳过该测试。
- POSIX 权限位、macOS 应用数据路径 → 在不适用的系统上跳过，并说明原因。
- 真正不确定是产品 bug 还是环境问题时，先在干净环境复现，再决定修复、隔离或跳过。

## 5. 本次开发学到的技巧

1. **后端和前端全量测试不要同时跑**。两者都会占 CPU/内存；并发时 Vitest 的 jsdom 5 秒超时容易误杀既有用例（尤其截图导入、设置、回测）。先跑后端全量，或只跑前端定向；出现超时先单独重跑确认。
2. **测试依赖注入优先于联网**。策略测试注入合成净值 + 固定 `FeeRates`；API 测试用临时 SQLite 并 patch `readonly_nav_rows` / 费率抓取；MCP 测试用 `MockTransport`。新增测试不要访问真实 `data/` 或网络。
3. **`git diff` 不包含未跟踪的新文件**。审查时先 `git status --short -uall`，再逐个 `read` 新文件；不要只凭 `git diff --stat` 判断范围。
4. **不要对已有大文件整文件运行 `ruff format`**。本项目不少旧文件并不是按当前 Ruff 版本整文件重排的，整文件格式化会制造数千行无关 diff。只格式化新增文件；修改旧文件时保持最小 diff，必要时只格式化新增代码段。
5. **PowerShell 写文件注意编码/BOM**。用 `git show ... | Set-Content` 可能带 BOM 或改变编码，导致无意义 diff；恢复文件优先用仓库工具或 `[IO.File]::WriteAllText`（UTF-8 无 BOM）。终端中文乱码时可先 `chcp 65001`，但检查文档请用 `read` 工具而不是 `Get-Content`。
6. **限流/日期边界要测**。策略回测有 30 年/2,000 期上限和 60 次/分钟限流；测试要显式重置 `api._REQ_LOGS`，否则跨用例会互相影响。
7. **失败路径要断言“没有伪结果”**。策略失败结果金额/收益字段为 null，前端不展示 KPI；测试同时断言成功指标不存在，并保留 message/caveats/计划期动作用于解释。
8. **备份兼容性看旧 v2 缺表与校验**。旧备份缺 `fund_strategies` 时允许读取并告警；清单声明了策略表但数据损坏/缺失仍拒绝；策略行会复用业务校验。
9. **前端的“全历史”与“观察窗口”要分开验证**。当 `data_points > 252` 且 `lookback_start != data_start` 时，断言页面展示观察窗口和窗口指标，不要只断言全历史样本。

## 6. 常见问题

- **全量 pytest 出现大量 401**：本机启用了 `data/auth.json`。用临时 `ZFUNDPILOT_HOME`。
- **全量后端只剩 `test_macos_uses_application_support` 失败**：Windows 主机上的平台语义差异；应跳过该用例，在 macOS/Linux 运行。
- **`test_client_sends_bearer_token` 报 `Invalid port: ':1]'`**：本机 `NO_PROXY` 含 `[::1]` 等条目，`httpx` 解析代理绕过列表时受影响；测试 fixture 清代理变量即可，不应改产品代理行为，也不要跳过该测试。
- **Vitest 个别用例 5 秒超时**：先确认是否与后端全量并发；单独重跑。若单独可过，不需要改产品代码或放宽全局 timeout。
- **`npm run build` 有 >600 kB chunk 警告**：这是当前 Vite 构建的已知体积提示，不代表构建失败；以 exit code 0 和产物为准。
- **策略测试用 `day(0)` 等相对日期**：合成净值以固定 `START` 为基准，避免依赖运行当天；真实 API 的 `as_of` 仍校验不得晚于当前日期。
