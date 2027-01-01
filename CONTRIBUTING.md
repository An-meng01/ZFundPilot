# 贡献指南

感谢你对 ZFundPilot 的兴趣！欢迎提交 Issue 或 Pull Request。

## 开发环境

### AI 协作开发（DSH）

本仓库默认使用 DSH 的 **DeepSeek 主导/审查、GPT 共同设计并分层实现** 协作模式：根会话负责问题定义、计划、口径、审查与验收；GPT 参与实现方式、算法/数据流和接口的讨论，并按任务复杂度分层使用 6.3（设计预审）、6.2（默认实现/升级）与 6.1（轻量任务）。也可以在 `.agents/team.toml` 切换到 GPT 主导或单模型模式。入口见 [AGENTS.md](AGENTS.md)，操作说明、模式切换和模型路由见 [docs/DEV_TEAM.md](docs/DEV_TEAM.md)，GPT 的项目/网络访问边界见 [docs/DEV_SECURITY.md](docs/DEV_SECURITY.md)。`AGENTS.md` 中的团队规则适用于人工与 AI 协作，不替代下面的人工开发步骤。

### 按操作系统测试

Windows 与 Linux/macOS 的测试差异、平台专属用例的跳过规则、隔离 `data/auth.json`/代理环境的方法，以及并发测试、格式化等实用技巧，见 [docs/TESTING.md](docs/TESTING.md)。Windows 上不需要运行 macOS 桌面路径测试；POSIX 权限测试在 Windows 会明确跳过。

### 后端（FastAPI + SQLite）

```bash
git clone https://github.com/Euzohn/ZFundPilot.git
cd ZFundPilot
pip install -e ".[dev]"
```

### 前端（React + Vite + TypeScript）

```bash
cd frontend
npm install
```

### 本地启动

```bash
# 后端（端口 8000）
# 已执行 pip install -e ".[dev]" 时可直接启动，无需再设置 PYTHONPATH
uvicorn zfundpilot.api:app --reload --port 8000

# 前端（端口 5173，代理 /api/* 到 :8000）
cd frontend && npm run dev
```

> Windows（cmd / PowerShell）不支持 `PYTHONPATH=src <命令>` 这种前置赋值写法。
> 若确实需要临时指定源码路径：
> - cmd：先 `set PYTHONPATH=src`，再执行命令
> - PowerShell：先 `$env:PYTHONPATH="src"`，再执行命令
>
> 若已 `pip install -e .`，两种平台都不需要设置 PYTHONPATH。

### Docker 部署

```bash
docker compose up -d --build
# 或使用部署脚本
./update.sh
```

## 代码规范

### 后端

- 使用 **Ruff** 进行代码检查与格式化：`ruff check --fix . && ruff format .`
- 测试：`pytest`
- 提交前请确保 `ruff check .` 和 `pytest` 均通过

### 前端

- 使用 **TypeScript** 严格模式，提交前执行类型检查：`cd frontend && npx tsc --noEmit`
- 测试：`cd frontend && npm test`（vitest + Testing Library + jsdom，测试文件为 `src/**/*.test.{ts,tsx}`）
- 组件风格：shadcn/ui + Tailwind CSS，遵循现有组件命名与目录结构
- 图表：Recharts（混合 Area + Line 时用 `ComposedChart`）

## 项目结构

```text
src/zfundpilot/          # Python 后端
├── api.py               # FastAPI 路由
├── config.py            # 全局配置
├── db.py                # SQLite 操作层
├── models.py            # 数据结构
├── fetch_fund.py        # 基金净值获取
├── analysis.py          # 收益计算
├── risk.py              # 风险分析
├── rebalance.py         # 再平衡建议
├── scheduler.py         # APScheduler 定时任务
├── ai.py                # AI 投顾
└── data_io.py           # CSV 导入/导出
frontend/src/             # React 前端
├── pages/               # 页面组件
├── components/          # Layout + UI 组件
├── api/                 # API client + types
└── lib/                 # 工具函数
tests/                   # 测试
Dockerfile               # 多阶段构建
docker-compose.yml       # 单服务 + data 卷
```

## 提交规范

- Commit message **使用中文**
- 前缀：`feat:` / `fix:` / `docs:` / `perf:` / `refactor:` / `test:` / `style:` / `chore:`（偶用 `ci:` / `release:` / `deploy:` / `ui:`），可带作用域如 `fix(api):`
- 格式：`feat: 简短描述`，空行后可选详细说明
- PR 请描述清楚改动内容与动机
- main 分支已开启保护：PR 合并前需通过全部 CI 检查（`frontend` + `backend (3.11)` / `backend (3.12)`），历史不允许 force push

## 设计原则

ZFundPilot 只做数据分析与风险管理，**不做**自动交易、不预测涨跌、不构成投资建议。
贡献内容应与这一原则一致。
