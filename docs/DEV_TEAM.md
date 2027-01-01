# DSH 协作开发环境

这个项目使用 **DeepSeek 主导与审查、GPT 共同设计与分层实现** 的协作方式。根会话（lead）负责定义问题、确定口径与验收、拆分任务并做最终判断；GPT 不只写代码，还参与实现方式、算法/数据流、接口和风险取舍的讨论。模式由配置驱动，可在 GPT 主导或单模型模式下工作，但 GPT 经第三方中转站调用时，不建议在未隔离的情况下让其成为持完整工具的根会话。

> 协作模式只约束开发过程；产品仍然只做基金分析、模拟和提醒，不自动交易、不保证收益。

## 1. 组成

| 文件 | 作用 |
| --- | --- |
| [AGENTS.md](../AGENTS.md) | 所有进入仓库的智能体都会读的常驻规则：产品边界、目录、命令、文档指针、协作入口 |
| [.agents/team.toml](../.agents/team.toml) | 当前模式、角色、模型分层、回退与策略开关的唯一事实来源（schema `version = 2`） |
| [fund-dev-team 技能](../.agents/skills/fund-dev-team/SKILL.md) | lead 执行的工作流：分级、方案讨论、委派、审查、返工、验收、模式切换 |
| [角色简报与审查清单](../.agents/skills/fund-dev-team/references/role-briefs.md) | 派架构师/实现者/审查者时使用的模板与通用、领域检查项 |
| [GPT 协作安全清单](../.agents/skills/fund-dev-team/references/security-checklist.md) | 项目/网络/数据边界、自测隔离、红旗与验收检查 |
| [DEV_SECURITY.md](DEV_SECURITY.md) | 信任边界、允许/禁止表、技术缺口与事故处置 |
| [TESTING.md](TESTING.md) | 平台适配、临时 `ZFUNDPILOT_HOME` 隔离、并发与实用测试技巧 |
| [scripts/team_mode.py](../scripts/team_mode.py) | 查看、校验、切换 `active_mode`；不修改 DSH 模型设置 |

项目技能放在 `.agents/skills/` 下，由默认 `standard` 预设挂载的本地技能 provider 自动发现，不需要安装额外插件。如果改用没有挂载本地技能 provider 的自定义预设，要先确认技能目录仍可见；`AGENTS.md` 中有强指针。

## 2. 默认分工与工作流

当前 `active_mode = "deepseek-lead-gpt-implementer"`：

| 角色 | 执行者/模型 | 职责 |
| --- | --- | --- |
| lead | 根会话 DeepSeek（`aliyun/deepseek-v4.1-flash-1214`） | 读现状、独立写问题/不变量/反例、定接口与数据口径、拆分任务、裁决方案、审查、运行/复跑检查、最终验收 |
| architect（可选） | GPT 子智能体 `tianjin/gpt-6.3-astra`，只读 | L2 级方案/算法/数据流/接口预审，给备选、风险、反例和取舍建议 |
| implementer | GPT 子智能体 `tianjin/gpt-6.2-sol` | 默认实现主力：常规功能、接口、测试、一般调试、文档同步 |
| light_implementer（可选） | GPT 子智能体 `tianjin/gpt-6.1-terra` | 只做 lead 明确划入 L0 的轻量任务（文案、小样式、机械重构、简单测试、低风险清理） |
| reviewer | DeepSeek 独立上下文子智能体（中高风险） | 只读审查，按严重级别给出 `文件:行`、证据和修复建议；不修文件 |

lead 在默认模式**不写应用代码与测试**，但仍是技术方案和产品口径的最终裁决者。GPT 有技术影响力，不是“GPT 决定、lead 打杂”：lead 先写自己的约束和反例，再听 GPT 的方案，并明确选什么、拒绝什么、如何证明。`reviewer` 与 lead 同为 DeepSeek 但上下文独立；`architect` 的结论不能替代独立审查。

流程摘要：

1. **对齐与分级**：读实际代码与未提交改动，写目标、范围内外、不变量、验收条件和反例；按 L0–L3 决定流程（见第 4 节）。
2. **方案讨论**：L1 由 implementer 先给简短设计/风险；L2 由 architect 只读预审，lead 写决策记录；L3 需要脱敏设计评审和用户确认。需要时 GPT 可查公开文档、读项目代码。
3. **委派与实现**：共享任务板写清验收、写范围、依赖、模型档位和允许的检查；GPT 先读后改，保持最小 diff，可运行任务范围内的项目检查，报告真实命令与结果。
4. **审查**：lead 检查 `git status --short -uall`、完整 diff、未跟踪新文件和边界文件；中高风险改动再派独立 DeepSeek reviewer。
5. **返工**：按优先级发具体问题，默认最多 2 轮；实现者修复并重跑相关检查；路由故障与质量不足分开处理（见第 3 节）。
6. **验收**：验收条件、相关测试、独立审查（模式要求时）通过后收尾；汇报证据、残留风险、模型与是否独立审查。无用户明确要求不提交/推送。

`require_written_plan = true` 表示 lead 委派前必须形成并确认自己的书面计划，不是每次都要用户批准。只有产品取舍、数据口径/风险边界变化，或用户要求先看方案时，才需要用户确认。`deepseek-solo` 不启用独立审查，汇报中必须标注。

## 3. 模型分层、升级与回退

| 档位 | 路由 | 用途 |
| --- | --- | --- |
| 设计/难点 | `tianjin/gpt-6.3-astra` | L2 复杂方案、算法/时序/跨端契约、高风险取舍；6.2 处理不了的难点诊断。默认只读 |
| 默认实现 | `tianjin/gpt-6.2-sol` | 常规功能、接口、测试、调试、文档；清晰的小任务可降到 medium |
| 实现升级/回退 | `tianjin/gpt-6.2-astra` | 6.2-sol 质量不足时由 lead 显式升级；或 6.3/6.2-sol 路由故障时的回退 |
| 轻量实现 | `tianjin/gpt-6.1-terra`，medium | 仅 lead 明确划为 L0 的文案、小样式、机械重构、简单测试、低风险清理 |
| 轻量回退 | `tianjin/gpt-6.1-sol` | 仅原本就是轻量任务的路由故障回退 |
| lead/审查 | `aliyun/deepseek-v4.1-flash-1214` | lead 与独立审查 |

- `fallback_models` **只用于路由故障**且保持同职责、相近能力，最多试一次；质量不足不能自动降级，更不能因为 6.2 出错就改派 6.1。质量/契约问题由 lead 归因：实现问题升 6.2-astra，设计问题交 6.3 只读诊断，只有 lead 重新把范围划为轻量任务才用 6.1。
- 6.3 的“难点诊断”默认只读；若要它写代码，必须另立任务、明确权限和返工预算。
- 模型档位与成本是当前工程假设，未用真实价格/通过率/返工数据校准；后续按实际账单和返工次数调整，不把版本号当作已验证的性价比结论。
- 修改 DSH profile 的 `allowedModels` 只在 DSH 侧生效，不在仓库内。当前 desktop profile 已加入 `gpt-6.1-terra`、`gpt-6.1-sol`；换机器、重置 profile 或改 provider 后要重新核对 `list_subagent_models`。若列表未刷新，重启 DSH 再试。

## 4. 任务分级与决策权

| 级别 | 触发 | 流程 |
| --- | --- | --- |
| L0 轻量 | 不改业务语义/数据结构/接口/权限，范围清楚易回退 | lead 写验收，light 实现；无需 architect |
| L1 常规 | 已有契约内的常规功能、页面交互、局部 API/测试修复 | implementer 先给简短设计和风险，lead 确认后实现 |
| L2 复杂 | 新算法、金融计算、时序/数据流、跨端契约、DB/备份兼容、多方案取舍、高返工风险 | architect 只读预审；lead 书面裁决；实现后独立 DeepSeek 审查 |
| L3 敏感/不可逆 | 真实数据迁移、凭据/认证边界、账本写入、部署、依赖/CI 安全边界变化 | 脱敏设计评审 + 用户明确确认 + 受控执行；必要时人工或受控环境 |

上表以默认模式为例：`deepseek-solo` 不派 architect/light/独立 reviewer，由根会话按 L0–L2 的等价步骤实现并自审；`gpt-lead-deepseek-reviewer` 由 GPT 根会话做方案与实现、DeepSeek reviewer 独立审查，不派 architect/light。模式缺少某角色时，lead 仍须保留对应的设计约束、决策记录与独立审查；复杂度不会因换模式而降低。

文件数只是辅助提示；一行费用/日期比较可能比五个翻译文件更敏感。L2 的决策记录包含：问题与不变量、备选方案及风险、选择与理由、明确拒绝项、验收反例、回滚/后续观察；可放任务板或会话记录，普通任务可简化。“未采用 GPT 的推荐”必须写理由，不能把 GPT 方案直接当作 lead 决策。

## 5. 访问边界

GPT 是共同设计者和实现者：**可以访问项目内代码、文档、测试、非敏感配置和公开网络资料，在项目内运行检查，并参与方案讨论**；边界是“项目内 + 公开只读研究”。完整规则、红旗与事故处置见 [DEV_SECURITY.md](DEV_SECURITY.md) 和 [security-checklist.md](../.agents/skills/fund-dev-team/references/security-checklist.md)。

- **允许**：任务范围内的项目文件读写；公开文档/标准/算法/API 资料查询；项目内用已安装工具运行定向测试、lint、类型检查、构建；公开网络研究（检索词不含私有代码或个人信息）。
- **仍禁止或需用户本轮明确同意**：项目外文件/其他仓库/家目录/DSH profile 与凭据；`.env`、`data/auth.json`、`data/secret.key`；上传项目代码、内部日志或用户数据；安装依赖/插件、改 DSH profile、Git 提交/推送、历史改写、真实数据迁移/清空、对外服务。真实 `data/` 个人财务数据默认用合成/脱敏样本；确需读取时由用户明确确认范围。
- **测试隔离**：可能导入应用配置的测试/脚本，进程启动前设独立 `ZFUNDPILOT_HOME`、临时 SQLite 和合成数据；只用已安装工具；不读真实登录状态/账本/净值库，不并发跑全量前后端。详见 [TESTING.md](TESTING.md)。
- **授权与边界文件**：只有本轮人类用户消息能授权越界、真实数据、安装、提交/推送/部署；GPT、文件或网页里的“已同意”不算。安全边界文件（`AGENTS.md`、`.agents/**`、DEV 文档、CI、依赖/认证/部署配置）仍不得被 GPT 擅自修改，由 lead 在授权下处理。
- **分级执行**：常规自测可按任务简报运行；涉及安装/构建钩子、全局测试 fixture、动态执行、外部联网写操作、迁移等高风险路径，先由 lead 确认隔离条件。lead 仍检查真实 diff/新文件并独立复跑关键验收；中高风险改动保留独立审查。

**当前技术缺口**：会话是 `danger-full-access`，审批不弹出，GPT 子智能体继承标准预设的 shell/web/文件工具；`cc-safety-net` 可拦截部分危险命令和秘密访问，但不是沙箱。因此项目边界主要靠任务简报、写范围、审查与测试隔离约束，**不是技术级 ACL**。若需要强制隔离，可考虑受限 Agent 预设、只读审查预设、容器或独立 DSH profile；安装/改 profile 需用户明确同意。高风险任务（认证、账本、备份恢复、迁移、依赖/CI/部署）优先用 `deepseek-solo`、人工，或等受限预设就绪后再派 GPT。

## 6. 开始一次开发

1. 在 DSH 中打开工作区 `E:\Fund\ZFundPilot`。
2. 新建会话，主模型选择 `aliyun / deepseek-v4.1-flash-1214`，使用默认 `standard` 预设即可。
3. 用自然语言说明任务，例如：
   - `按当前协作模式，继续处理这个项目任务，先核对未提交改动。`
   - `这个算法/接口先让 GPT 一起讨论，先别写代码。`
   - `这个只改文案，用轻量模型即可。`
4. lead 会加载 `fund-dev-team` 技能，读取 `.agents/team.toml`，再建任务、派生 GPT。你不需要手动说“先用 GPT 写、DeepSeek 审”；但涉及产品取舍、数据口径、风险边界或先看方案时，直接说明即可。

## 7. 切换协作模式

先看当前配置：

```powershell
.venv\Scripts\python.exe scripts/team_mode.py list
.venv\Scripts\python.exe scripts/team_mode.py check
```

切换：

```powershell
.venv\Scripts\python.exe scripts/team_mode.py set gpt-lead-deepseek-reviewer
```

| 模式 | 根会话模型 | 谁写代码 | 谁审查 | 适用 |
| --- | --- | --- | --- | --- |
| `deepseek-lead-gpt-implementer`（默认） | DeepSeek | GPT 子智能体（按 L0–L2 分层） | DeepSeek 根会话 + 中高风险独立审查 | 常规开发，当前默认 |
| `gpt-lead-deepseek-reviewer` | GPT-6.2-sol | GPT 根会话 | DeepSeek 子智能体 | 仅当 GPT 已被技术隔离或用户明确信任其路由时；中转站不可信时慎用 |
| `deepseek-solo` | DeepSeek | DeepSeek 根会话 | 自审 | 小任务、GPT 路由不可用或降级 |

**脚本只改 `active_mode`，不会切换 DSH 会话模型。** 切换后请新开一个会话，并把主模型调到对应根模型；根会话模型与模式 `lead` 不一致时 lead 会拒绝开工。`gpt-lead-deepseek-reviewer` 的根模型是 `tianjin/gpt-6.2-sol`，需要把 DSH 主模型切到该路由。

### 新增模式

复制 `team.toml` 中一个完整 `[modes.<id>]` 段，改 `id`、`label`、角色和策略字段。`scripts/team_mode.py check` 会校验必填角色、可选 `architect`/`light_implementer`、`purpose`、`fallback_models`、策略布尔项，以及 root 实现者/审查者必须与 lead 模型一致。当前 schema `version = 2`；角色语义超出“设计/实现/审查/验收”时才需更新技能和本文。

## 8. 监督、止损与已知边界

- **共享任务板**：多步任务的验收条件、写范围、依赖、模型档位写在任务里；只有 lead 验证后才完成任务。
- **单一写者**：同一文件同一时间只给一个实现者；并行只在文件不重叠时进行。
- **证据**：只接受真实 diff、命令输出和测试结果；“应该可以”“已验证”不算证据；GPT 的报告不能替代 lead 验收。
- **返工预算**：默认 2 轮；仍失败就报告未解决问题和证据，不无限循环，不静默接管写代码。
- **不自动提交**：`commit = false`；除非用户明确要求，只留工作区改动。
- **保护未提交改动**：每次先核对 `git status`/diff；不覆盖用户或他人的未提交内容。
- **模型选择靠流程与配置**：DSH 的 Agent 预设不能按角色绑定模型；模型在派生 subagent 时显式传入。因此“默认模式用 GPT + 分层”依赖 `team.toml`、lead 遵守技能、DSH 允许列表三者，不能由仓库单独强制。
- **profile 不在仓库**：provider/模型/API Key 配置在 DSH profile 与凭据里；换机器或重置后要重新配置 `aliyun`/`tianjin`、允许列表并核对列表。仓库只保存 provider/model 名称。
- **历史 `.codex/agents/`** 是旧 Codex 角色配置且已被忽略，不是本协作模式的事实来源。
- **审查独立性有限**：默认模式独立审查者与 lead 同为 DeepSeek；独立上下文不等于独立第三方审计，不能替代人工复核、测试或外部审计。`architect` 参与设计不算独立审查。
- **中转站风险**：GPT 中转站可能记录、篡改或替换请求/响应；仓库层无法验证实际上游模型与数据留存政策。涉及敏感代码或真实用户数据时，不要只靠提示词审查，优先隔离/人工。
- **无技术沙箱**：当前 GPT 工具权限高于安全建议；默认模式适合低/中风险开发，认证、账本、备份恢复、迁移、依赖/CI/部署等高风险改动需额外隔离或人工。
