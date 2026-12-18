---
name: coop-comm-host
description: >-
  Pure host-side communication layer for coordinating with a bound Codex GUI session in the same
  workspace via the global read-only bridge script (codex_bridge.py). Use ONLY when explicitly
  invoked by the user for dual-agent collaboration or called by an authorized upper-level
  development skill.
---

# Gemini 主机侧通信底座 Skill（coop-comm-host）

> 定位：本 Skill 是**纯通信底座**，只负责可靠绑定、派单、监听、状态分流与异常保护；可单独使用，也可由任意上层联合开发方法论 Skill（如 `coop-dev-host` 或自定义策略 Skill）调用。

## 一、激活边界与直办原则

- **严禁擅自进入协作**：只有当**用户明确启动双端协作**，或**已获用户授权的上层开发 Skill 显式调用**时，才允许向 Codex 派单，不得干扰用户日常独立聊天。
- **不搞形式主义**：即便处于协作会话中，纯问答与明确无需交接的简单事项由主机直接处理，不走 `codex_bridge.py`（更细粒度的编码分工留待上层开发 Skill 定义）。

## 二、通用路径、执行环境与安全硬约束

- **桥接脚本默认全局位置**（安装时将 `<BRIDGE_CMD>` 替换为本机字面绝对调用前缀，并将脚本文件设为只读防止开发代理篡改）：
  - **Linux / WSL / macOS**：`<HOME>/.local/share/ai-coop/codex_bridge.py`（建议 `chmod 555` 后直接作为可执行文件调用，不加 `python3` 前缀）。
  - **Windows 主系统**：`<USERPROFILE>\.local\share\ai-coop\codex_bridge.py`（设为只读属性，使用 `python <绝对路径>` 调用；无空格路径尽量使用字面裸路径，含空格时正确加引号并与授权前缀一致）。
- **执行环境与命令形态规则**：
  - 始终使用**字面绝对路径的单条纯净命令**，禁止拼接 `&&`、`;`、`$(...)` 或 `$VAR` / `%VAR%` 环境变量，确保稳定命中命令前缀白名单（以下 `<BRIDGE_CMD>` 代指本机绝对调用前缀）。
  - 若当前客户端的沙箱隔离会限制访问全局桥接脚本、Codex CLI、目标会话存储或通信接口，且客户端提供沙箱外执行选项，则**必须通过客户端授权机制显式选择沙箱外执行**，避免在已知不可用的沙箱内反复尝试；无沙箱隔离或当前环境已具备所需访问能力时直接正常执行。权限不足时报告具体原因，严禁绕过审批。
  - 确保双端使用**同一 Codex 会话存储环境**（例如不要让 Windows 原生与 WSL 各自独立的 Codex 安装或不同 `CODEX_HOME` 混用）。
- **工作区绑定文件**：当前项目 `.coop/session.json`（禁止将 `.coop/` 提交进公开发布包或公共仓库）。
- **临时派单文件铁律**：每次派单**固定覆盖写入**当前 Antigravity 对话私有目录的同一个文件 `<Artifact Directory Path>/scratch/dispatch.txt`（`Overwrite: true`），严禁解析为项目工作区相对路径 `./scratch/`，也严禁按任务号新建多个碎片 `.txt`。
- **单飞锁与归属保护**：同一 Thread 同一时刻只允许 1 条未解锁的在途请求；脚本 `send` 内置跨平台文件互斥锁、工作目录/非临时会话/防重派硬校验，并为每次派单生成唯一 `dispatch_id`；严禁在超时或任何异常时自动重发。

## 三、响应纪律（控制高思考额度耗时与 Token）

- **禁止多余复读**：同一对话已加载过本 `SKILL.md` 后，除非用户明确告知规则已更新，**禁止重复 `read_file` 本 `SKILL.md`**；同对话连续派单直接调用 `send --task auto`（脚本内置完整目录/会话/锁核验），**无需每轮再单独读 `.coop/session.json` 或重跑 `verify`**。
- **L0 极速通道**：收到 `SEND_FAILED`、`INTERRUPTED`、`FAILED`、`MAYBE_WAIT_APPROVAL`、`WAIT_TIMEOUT`（停滞/启动超时）、`QUERY_ERROR`、`STALE_POLL` 或 `PROGRESS` 时，**禁止长篇推演或翻无关代码**。异常类严格按 3 行汇报：① 发生了什么 → ② 当前现场状态 → ③ 推荐用户做的 1 步操作；`PROGRESS` 按第四节规则校验无冲突后输出 1 句进展摘要并续 `poll`。
- **L1 轻量通道**：简单问答、转达 `NEED_INPUT`、直办极小事项，只读必要信息，直接给结论。
- **L2 深度通道**：需求拆解、方案权衡、评审 `PROPOSAL` 技术异议与独立代码核验时再充分思考。

## 四、标准通信流程

### 1. 会话绑定校验与多对话切换
- 首次协作或切换对话时，以单条纯净命令执行：
  `<BRIDGE_CMD> verify --session .coop/session.json`
- 校验全部通过后，向用户报出 `thread_name`（为空时用 `thread_preview` 兜底）与 `thread_id_tail`（尾号 6 位），便于用户对照 Codex GUI 顶部标题确认未绑错。
- `verify` 会同步校验 `thread/turns/list` 可用性，并返回 `next_suggested_task`（循环编号 `T00`–`T99`）与 `recent_dispatches`。
- **校验失败按原因分别处理（严禁盲目重绑或自动猜测其他对话）**：
  - 绑定文件缺失 → 提示用户在目标 Codex 对话中执行初始化绑定；
  - 工作区目录不匹配 → 核对双端 GUI 是否打开了同一个项目工作区目录，以及双方是否共享同一 Codex 会话存储；
  - `not_ephemeral: false` → 目标会话为临时会话，提示用户在 Codex 改用持久化会话并重新绑定；
  - `dispatch_bin_ok: false` → Windows 下命中了 `.cmd`/`.bat` 包装脚本（无法安全传递多行协议消息），提示用户安装原生 `codex.exe` 或设置绝对路径环境变量 `COOP_CODEX_BIN`；
  - 存在未解锁在途锁（`no_active_lock: false`）→ 先查 `status` 或继续 `poll` / 核对现场，不得覆盖（若遗留 `active.outcome == "SENDING"`，按投递结果不确定处理：先核对 Codex GUI 是否已收到，收到则 `poll`，确认未收到再解锁）；
  - 查询接口报错 → 按 L0 汇报查询异常待排查。
- **需要切到干净新对话时**：先确认旧任务已 `unlock` → 提示用户在 Codex GUI 同工作区新建对话并触发初始化绑定 → 用户回复“换好了”后重新执行 `verify` 并报新标题与尾号。

### 2. 派单与监听（Send / Poll）
- 先将派单正文覆盖写入对话私有文件 `<Artifact Directory Path>/scratch/dispatch.txt`（`Overwrite: true`）。
- 单条纯净命令派单（支持一步 `--wait` 或分离 `send` + `poll`）：
  - **一步派单并监听（默认 `max_wait=1800s`、`stall_wait=300s`、`start_wait=120s`、`approval_wait=15s`；建议 `WaitMsBeforeAsync=10000`、`NotificationTimeoutSeconds=1860`，视客户端通知上限而定）**：
    `<BRIDGE_CMD> send --session .coop/session.json --task auto --seq 1 --kind TASK --message-file "<Artifact Directory Path>/scratch/dispatch.txt" --wait`
  - **纯只读核对 `SYNC`（仅当 `protocol_valid == true` 且 `res.state == "DONE"` 时一步自动解锁）**：
    `<BRIDGE_CMD> send --session .coop/session.json --task auto --seq 1 --kind SYNC --message-file "<Artifact Directory Path>/scratch/dispatch.txt" --wait --auto-unlock`
  - **分离派单（立即入队不阻塞，主机完成并行准备后再调 `poll`）**：
    `<BRIDGE_CMD> send --session .coop/session.json --task auto --seq 1 --kind TASK --message-file "<Artifact Directory Path>/scratch/dispatch.txt"`
  - **续轮 `REPLY` / `REWORK`（沿用原 `task` 与 `seq+1`）**：
    `<BRIDGE_CMD> send --session .coop/session.json --task T12 --seq 2 --kind REPLY --message-file "<Artifact Directory Path>/scratch/dispatch.txt" --wait`
  - **可选阶段播报模式（默认关闭，仅在用户希望 Antigravity 聊天窗定期转述 Codex 进度时显式添加 `--progress-interval <秒数>`，如 `180`）**：开启后每次播报会唤醒一次主机消耗少量上下文 Token，默认保持 `0` 以维持后台零 Token 休眠。
- 脚本自动加文件互斥锁、核对工作区与持久化会话、生成 `dispatch_id`、预落盘 `SENDING`、记录 `baseline_turn_id`，并在消息顶部自动生成两行规范头（`[COOP:REQ ...]` + `$coop-comm-worker`）。
- **前后台自适应**：轮询采用“前 15 秒每 2 秒、之后每 10 秒”退避策略；10 秒内完成的短任务同步直接返回，超过 10 秒平滑转入后台，此时仅向用户发一句简短提示（任务已派发、后台监听中）即结束本轮，休眠期间主机零 Token 消耗。
- 若客户端因自身 `NotificationTimeoutSeconds` 上限提前发来“仍在运行”提醒，先确认后台任务仍在存活运行即可继续等待，**严禁重发**。
- 续听在途任务单命令（**注意**：独立 `poll` 固定不自动解锁，完成后需显式 `unlock`；自动续听**必须**传 `--dispatch-id <DISPATCH_ID>` 并延续已累计停滞计时；用户核对 GUI 后主动要求“继续等”时附加 `--reset-idle` 开启新停滞观察周期）：
  `<BRIDGE_CMD> poll --session .coop/session.json --dispatch-id <DISPATCH_ID>`

### 3. 唤醒后结果分流

#### A. `outcome == "COMPLETED"`
1. **同步人工插话**：
   - 若 `user_steered == true`：先读 `steered_messages`，将“原派单 + 用户中途注入的纠偏指令”合并为最新目标（若用户叫停/撤销则尊重用户决定），不得误判跑偏。
   - 若 `extra_turns_detected == true`：查看 `extra_turns` 摘要，同步用户在 Codex GUI 额外发送的消息。
2. **协议核验**：
   - `protocol_valid` 仅代表首行协议与单一终态校验通过；`auto_unlocked` 仅代表单飞锁已释放，**绝不代表业务目标已完成**，仍须核查 `res.state` 与正文。
   - 若 `protocol_valid == false`（缺失标签、多条 `final_answer`、重复匹配 Turn 或 `duplicate_check_incomplete`，详见 `protocol_issue`）：绝不自动判成功，先核对 `final_answer` 与工作区变更；信息不清时解锁后发 1 次严格只读 `SYNC` 要求补齐状态。
3. **按 `res.state` 路由**：
   - `DONE`：独立核验工作区真实文件与命令执行结果，核验完结后再决定 `unlock` 交付或发 `REWORK`（仅当 `auto_unlocked == true` 时无需再调 `unlock`）。
   - `NEED_INPUT`：已有上下文可直接解答则 `unlock` 后发 `REPLY`（`seq+1`）；需用户拍板则先问用户再发 `REPLY`。
   - `PROPOSAL`：核实 Codex 提出的技术异议或替代建议，必要时将最推荐的一个方案请示用户后再 `unlock` + 发 `REPLY`。
   - `BLOCKED`：检查 `declined_commands` 与现场，保持锁定不绕过，按 L0 汇报用户。

#### B. 进展播报与健康长任务自动续听（无需打断用户）
- **`outcome == "PROGRESS"`**（仅在显式开启 `--progress-interval` 时出现）：若无冲突或异常额外 Turn，按 L0 用 1 句自然人话转述 `last_summary.last_commentary` 与已执行命令数，**随即立刻调用 `poll --dispatch-id <DISPATCH_ID>`（保持原有 `--progress-interval` 等监听参数，不加 `--reset-idle`）继续后台监听**，不询问用户、不重发；若检测到异常额外 Turn 或冲突，则暂停自动续听并按 L0 报用户核查。
- **`outcome == "WAIT_TIMEOUT"` 且 `reason == "max_wait_reached"`**：
  - 若目标 Turn 已匹配（`turn_id` 非空）、`recent_progress == true`、且无冲突/异常额外 Turn：先向用户输出 1 句简短进展摘要，**自动调用 `poll --dispatch-id <DISPATCH_ID>`（不加 `--reset-idle`，延续累计停滞计时；单任务最多自动续听 2 次，避免极端死循环）**，绝不重发 `send`。
  - 超过自动续听次数上限，或 `recent_progress == false` / 存在异常额外 Turn 时，转入下方异常通道按 L0 报用户决定。

#### C. 异常 `outcome`（全部保持单飞锁冻结，严禁自动重发）
- **`SEND_FAILED`（含 `uncertain: true` 投递超时）或 `status` 发现遗留 `active.outcome == "SENDING"`**：先查 `status`、错误信息并请用户核对 Codex GUI 是否已实际入队——若已入队则直接改调 `poll --dispatch-id <DISPATCH_ID>` 监听；仅在确认未投递且无残留执行后才显式 `unlock` 再决定是否重发；无法确认时保持锁定。
- **`INTERRUPTED`**：先判断当前工作区是否为 Git 仓库——是 Git 仓库查 `git status`/`git diff`，普通目录检查近期文件修改与残留进程；**保留现场绝不自动回滚**，按 L0 报用户等待指示；若见额外无 `userMessage` 续接 Turn 改动文件立即告警。
- **`FAILED`**：按 `error_code` / `error_hint`（额度、认证、上下文超限、网络、沙箱）L0 告知用户处理，禁止对额度/认证类错误自动重试。
- **`MAYBE_WAIT_APPROVAL`** / **`WAIT_TIMEOUT`**（`start_timeout` / `stall_timeout` 或超自动续听上限）/ **`QUERY_ERROR`**（含 `baseline_not_found`、`locked_turn_not_found`）/ **`STALE_POLL`**：不判 Codex 失败、不重发；按 L0 汇报最后 `commentary`、已执行命令数与具体原因，由用户看 Codex GUI 后决定继续 `poll --dispatch-id <DISPATCH_ID> --reset-idle` 或手动介入。**注意**：收到 `STALE_POLL` 表示活跃任务已变更，必须立即停止旧监听并先查 `status` 核对现场，严禁直接拿返回的新 `dispatch_id` 接续旧任务。

### 4. 显式解锁（Unlock）
当 `auto_unlocked` 不为 `true` 时，仅在当前轮已处理完毕（验收通过、准备发起下一轮 `REPLY/REWORK/SYNC`、或确认中断/发送失败现场安全可重来）后执行；**常规解锁必须携带本轮返回的 `dispatch_id` 校验归属**：
`<BRIDGE_CMD> unlock --session .coop/session.json --dispatch-id <DISPATCH_ID>`
（仅在人工核对现场确认无并发冲突、需要紧急恢复且无法取得原 `dispatch_id` 时，才允许附加 `--force` 强制解锁。）
