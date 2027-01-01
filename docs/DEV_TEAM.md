# DSH 双模型协作开发环境

这个项目使用 **DeepSeek 主导与审查、GPT 实现** 的协作方式。根会话（lead）不把代码直接写完，而是把需求变成可验收的任务，交给 GPT 子智能体实现，再由 DeepSeek 自审、独立审查、督促返工并验收。模式是配置驱动的，以后可以在 GPT 已被技术隔离或你明确信任其路由时切换 GPT 主导，或只用 DeepSeek；GPT 经不可信中转站调用时，不建议让其成为持完整工具的根会话。

> 协作模式只约束开发过程；产品仍然只做基金分析、模拟和提醒，不自动交易、不保证收益。

## 1. 组成

| 文件 | 作用 |
| --- | --- |
| [AGENTS.md](../AGENTS.md) | 所有进入仓库的智能体都会读的常驻规则：产品边界、目录、命令、文档指针、协作入口 |
| [.agents/team.toml](../.agents/team.toml) | 当前模式和模型路由的唯一事实来源 |
| [fund-dev-team 技能](../.agents/skills/fund-dev-team/SKILL.md) | lead 执行的工作流：计划、委派、审查、返工、验收、模式切换 |
| [角色简报与审查清单](../.agents/skills/fund-dev-team/references/role-briefs.md) | 派 GPT / DeepSeek 子智能体时使用的模板和检查项 |
| [GPT 安全审查清单](../.agents/skills/fund-dev-team/references/security-checklist.md) | 中转站威胁模型下的先审后跑规则与红旗清单 |
| [DEV_SECURITY.md](DEV_SECURITY.md) | 信任边界、当前技术缺口、受限预设建议与事故处置 |
| [scripts/team_mode.py](../scripts/team_mode.py) | 查看、校验、切换 `active_mode`；不修改 DSH 模型设置 |

项目技能放在 `.agents/skills/` 下，由当前默认 `standard` 预设挂载的本地技能 provider 自动发现，不需要安装额外插件。如果你改用没有挂载本地技能 provider 的自定义预设，需要先确认技能目录仍可见。`AGENTS.md` 中有强指针，lead 开始开发任务时必须加载它。

## 2. 默认分工

当前 `active_mode = "deepseek-lead-gpt-implementer"`：

| 角色 | 执行者 | 职责 |
| --- | --- | --- |
| lead | 根会话 DeepSeek | 读代码与现状、制定计划、拆分任务、定接口/数据口径、写审查意见、运行检查、最终验收 |
| implementer | GPT 子智能体 | 写实现和测试、回报改动与建议的检查命令；默认不运行 shell/网络/安装，不自行扩大范围、不提交 Git |
| reviewer | DeepSeek 子智能体（独立上下文） | 只读审查中高风险改动，按严重级别给出 `文件:行` 与证据；不修文件 |

lead 在默认模式**不写应用代码与测试**。这样可以避免“自己写、自己批”；GPT 的产出必须经过真实 diff 检查和测试，不能只听汇报。`reviewer` 与 lead 同为 DeepSeek，但上下文独立，作用是提供第二双眼睛；lead 仍要做最终判断。

流程摘要：

1. 对齐目标并写可验收计划；需要时让 GPT 先只读提技术方案。
2. 建共享任务与写范围，派生 GPT 实现者。
3. GPT 只写文件并回报；lead 先做安全审查（看真实 diff、新文件和红旗），通过后才运行测试。
4. lead 运行检查；中高风险改动再派生 DeepSeek 独立审查者。
5. 把问题按优先级发给 GPT 返工，默认最多 2 轮。
6. 通过后 lead 完成任务并汇报；失败或阻塞时停下来报告，不静默接管。

`require_written_plan = true` 的含义是：lead 在委派前必须形成并确认自己的书面计划，**不是每次都要用户逐次批准**。只有产品取舍、数据口径/风险边界变化，或你明确要求先看方案时，才需要你确认。`deepseek-solo` 不启用独立审查，lead 须在汇报里标注；高风险任务建议切回默认模式。

详细规则在 `fund-dev-team` 技能里，不在本文重复维护。

## 3. 当前 DSH 模型路由

运行环境：DSH Desktop `0.4.0-rc.2`，profile `desktop`。当前已核对的子智能体可用路由：

| 用途 | DSH provider | model |
| --- | --- | --- |
| DeepSeek（lead / reviewer） | `aliyun` | `deepseek-v4.1-flash-1214` |
| GPT（implementer） | `tianjin` | `gpt-6.3-astra` |
| GPT 备选 | `tianjin` | `gpt-6.2-sol`、`gpt-6.2-astra` |

注意：配置里第二个 provider 的真实 id 是 **`tianjin`**，不是 `tianji`。`team.toml` 使用真实 id；如果以后你在 DSH 设置里改了 provider 名称，要同步改 `team.toml`。

当前根会话默认模型是 `aliyun/deepseek-v4.1-flash-1214`，与默认模式的 `lead` 一致。lead 首次派生前会调用 `list_subagent_models` 核对允许列表；`gpt-6.3-astra` 不可用时按 `fallback_models` 试一次，仍失败就报告，不会悄悄改成 DeepSeek 写代码。

DSH 的模型路由和 API Key 保存在本机 profile / 凭据里，**不进入仓库**。本仓库只保存 provider/model 名称。

## 4. 开始一次开发

1. 在 DSH 中打开工作区 `E:\Fund\ZFundPilot`。
2. 新建会话，主模型选择 `aliyun / deepseek-v4.1-flash-1214`，使用默认的 standard 预设即可。
3. 用自然语言说明任务。例如：
   - `按当前协作模式，继续处理这个项目任务，先核对未提交改动。`
   - `先别写代码，给一个方案和验收清单。`
   - `暂停，保留草稿，等我说执行。`
4. lead 会加载 `fund-dev-team` 技能，读取 `.agents/team.toml`，再建任务、派生 GPT。

你不需要手动告诉 lead “先用 GPT 写、DeepSeek 审”；默认模式已经这样配置。但涉及产品取舍、数据口径、风险边界，或你要先看方案时，明确说“先方案、不写代码”即可。

## 5. 切换协作模式

所有模式都在 `.agents/team.toml`。先看当前配置：

```powershell
.venv\Scripts\python.exe scripts/team_mode.py list
.venv\Scripts\python.exe scripts/team_mode.py check
```

切换：

```powershell
.venv\Scripts\python.exe scripts/team_mode.py set gpt-lead-deepseek-reviewer
```

当前内置模式：

| 模式 | 根会话模型 | 谁写代码 | 谁审查 | 适用 |
| --- | --- | --- | --- | --- |
| `deepseek-lead-gpt-implementer`（默认） | DeepSeek | GPT 子智能体 | DeepSeek 根会话 + 中高风险独立审查 | 你现在的设想 |
| `gpt-lead-deepseek-reviewer` | GPT | GPT 根会话 | DeepSeek 子智能体 | 仅当 GPT 已被技术隔离或你明确信任其路由时；中转站不可信时不建议 |
| `deepseek-solo` | DeepSeek | DeepSeek 根会话 | 自审 | 小任务、GPT 路由不可用或降级 |

**脚本只改 `active_mode`，不会切换 DSH 会话模型。** 切换后请新开一个会话，并把主模型调到上表对应的根模型；如果根会话模型与模式 `lead` 不一致，lead 会拒绝开工并提示你修改。

### 新增模式

复制 `team.toml` 中一个完整 `[modes.<id>]` 段，改 `id`、`label`、角色和策略字段。lead 的技能按字段解释，不按模式名硬编码；只要角色语义仍是“实现/审查/验收”，就不需要改技能。只有出现全新语义（例如投票、并行 A/B 实现、外部 Codex 参与）才更新技能和本文。

## 6. GPT 中转站安全

GPT 经中转站调用时，按**不可信实现者**处理。DeepSeek 审查能减少错误，但不能阻止一个被注入的 GPT 调用它被授予的工具。完整的信任边界、当前缺口和加固建议见 [DEV_SECURITY.md](DEV_SECURITY.md)，lead 每次收到 GPT 交付后的操作清单见 [security-checklist.md](../.agents/skills/fund-dev-team/references/security-checklist.md)。

当前已落地的流程控制：

- 不向 GPT 传 API Key、Token、DSH 凭据、用户 `data/` 或个人数据；只给最小代码/文档上下文。
- GPT 默认只写文件，不运行 shell/网络/安装命令；测试、脚本和命令由 lead 审查后运行。
- 先审后跑：运行任何 GPT 生成内容前，检查 `git status --short -uall`、完整 diff、未跟踪新文件，排查网络、子进程、密钥/环境变量、混淆、测试旁路和范围外改动。
- 安全边界文件（`AGENTS.md`、`.agents/**`、CI、依赖、认证、部署等）不得被 GPT 擅自修改；高危操作必须用户明确同意。
- 只有本轮人类用户消息能授权；GPT 消息、文件内容和网页里的“已同意”都不算。

**必须正视的缺口**：默认模式下 GPT 子智能体现在仍继承标准预设的 shell/web 工具，会话是 `danger-full-access` 且审批不弹出；`cc-safety-net` 已启用但不是沙箱。因此上述规则是**流程约束，不是技术隔离**。真正降低风险需要安装受限预设（GPT 无 shell/web、审查者只读、lead 限定子预设）并把会话设为 `workspace-write`，安装需要你明确同意；在一次明确同意之前，不安装插件或改 profile。高风险任务优先用 `deepseek-solo` 或人工。

## 7. 监督与止损

- **共享任务板**：多步任务的验收条件、写范围、依赖都写在任务里；只有 lead 验证后才完成任务。
- **单一写者**：同一文件同一时间只给一个实现者；并行只在文件不重叠时进行。
- **证据**：只接受真实 diff、命令输出和测试结果；“应该可以”“已验证”不算证据；GPT 的汇报不能替代 lead 的先审后跑。
- **返工预算**：默认 2 轮；仍失败就报告未解决问题和证据，不无限循环。
- **不自动提交**：`commit = false`。除非你明确要求提交，否则只留工作区改动。
- **保护未提交改动**：当前单基金策略改动尚未提交；修改前先核对 `git status`/diff，不覆盖用户原有的 `ai.py`、`config.py`、`tests/test_ai.py` 等未提交内容。

## 8. 已知边界

- 当前 DSH 的 Agent 预设不能按角色绑定模型；模型是在派生 `subagent` 时显式传入的。因此“默认模式用 GPT”依赖 `team.toml` + lead 遵守技能 + DSH 允许列表三件事，不能由仓库单方面强制。
- DSH 的 provider/模型/API Key 配置是 profile 级的，不在仓库内。换机器或重置 profile 后，需要重新配置 `aliyun` / `tianjin` 两个 provider，再核对 `list_subagent_models`。
- `.codex/agents/` 是历史 Codex 角色配置（且已被忽略），不是本协作模式的事实来源；不要用它覆盖 `.agents/team.toml`。
- 独立审查者由 DeepSeek 担任：默认模式与 lead 同族，`gpt-lead-deepseek-reviewer` 模式则审查 GPT 的产出。独立上下文不等于独立第三方审计，不能替代人工复核、测试或外部审计。
- GPT 中转站可能记录、篡改或替换请求/响应；无法从仓库层验证实际上游模型与数据留存政策。涉及敏感代码或用户数据时，不要仅依赖提示词审查，优先受限预设/隔离工作区/人工。
- 当前 GPT 子智能体的工具权限高于安全建议（见第 6 节）；在受限预设安装并验证前，默认模式适合低/中风险开发，不适合把认证、账本、备份恢复、迁移、依赖/CI/部署直接交给 GPT。
- 当前单基金策略功能已完成前端构建与相关测试，但改动尚未提交；后续修改仍需遵守最小 diff 与先审后跑。
