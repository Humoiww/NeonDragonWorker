# AGY 与 Codex 协作协议 v2.0.3

## 生图与改图

本机一次单图探针在 `--mode plan --sandbox --output-format stream-json -p` 下成功。开启 image_gen 无需放宽调度权限。仅为有明确视觉需求的回合调用内置 image-generator，改图用现有截图的绝对路径，输出默认制品目录。执行者只在派单明确要求且获读写授权时另存工作副本。禁止直接修改项目原件，禁止用生成图冒充实拍。关闭时 Worker 明令禁止生成，跳过采集。旁路巡检强制关闭此项，不挂载额外目录，不续接历史，使用只读 plan、严格工具审批和无工具提示。CLI 对工具权限的实际执行取决于本机版本。

流事件 `step_update` 中的 `tool_name=invoke_subagent` 配合 `subagent_info.subagents[].type_name=image-generator` 标识生图。initial_prompt 为需求摘要。子代理 DONE 只说明派发完成，子会话 ID 和 log_uri 不是主会话或图片。最终路径由 agent_response.text_delta 及 result.response 返回。本机 JPG 落在 `~/.gemini/antigravity-cli/brain/<主会话 ID>/`，另兼容 antigravity 路径。无需手动复制。

运行 `agy login --status`、`codex login status` 检查本机登录。Windows 回退路径为 %LOCALAPPDATA%\agy\bin\agy.exe 和 %LOCALAPPDATA%\Programs\OpenAI\Codex\bin\codex.exe。

## 权限与材料

AGY 调度直接以真实项目为当前目录，使用 `--mode plan --sandbox --add-dir <房间 dispatch>`。只有 AGY 在读写模式担任执行者时才用 auto。升级后原先使用项目镜像的 AGY 会话首次运行会从共享记录重建。Codex 调度以 dispatch 为工作区，执行者在实际项目内按房间授权工作。

SKILLS.md 合并选中的技能入口，并列出外部参考目录绝对路径。Worker 不复制项目、技能树或参考目录。只有 AGY plan 使用 --add-dir 挂载选中的技能根和参考目录。Codex 与 AGY auto 不接收这些额外目录。默认情况下，AGY 只读调度仅使用 read_file 核对文件、图片和既有测试证据，禁止运行命令或写计划。宿主将调度摘要追加到 dispatch/BOARD.md。实际读取范围仍由原生沙箱决定。执行者收到独立的 dispatch 副本。

调度回合前后比较项目的相对路径、大小、纳秒修改时间。排除 .git、node_modules、__pycache__、链接及运行库。变化会触发告警和挂起，不自动回滚。外部编辑也会触发，保持大小与时间的修改可能漏检。隔离依赖本机 CLI 沙箱，不能替代独立系统账户。联网开关向双方发送工具策略，并配置 Codex 工作区网络和搜索。AGY --sandbox 与第三方 MCP 的具体限制由客户端决定，开关不提供系统级断网。

## 独立巡检

巡检调用不带会话 ID、外部挂载或历史上下文，使用 AGY plan 加 sandbox 或 Codex read-only。提示词禁止工具调用，只传当前任务重点与公开遥测。90 秒上限，失败不重试。巡检输出的 ndw-patrol JSON 包含 verdict、summary 和纠偏用 instruction。CONTINUE 不替换执行进程。REDIRECT 保存原生会话与半截发言，调度者指令作为新消息进入下一次执行者输入。ASK_USER 保留现场并挂起。用户截停或执行者已结束时丢弃迟到裁决。

标准输出与错误输出每次有字节到达即刷新活跃时间。只有真正的早期启动故障才清理轨迹后重试。超时无论持续多久都不自动清空会话。CLI 旧 timeout 设置不再覆盖房间级监控。

## 原生会话

AGY 使用 `--output-format stream-json --sandbox --mode plan --add-dir <目录> -p <指令>`。保留技能扩展，避免斜杠开头。续接传 --conversation 和收到的 conversation_id。包含当前轮次、角色、上下文路径、新增要求和最新 Codex 回复。超过 4000 字符保留前 1500 和末 2000，全文见 context.md。命令行可能被本机其他进程看到，请勿输入凭证。

Codex 从 thread.started 提取 thread_id。续接示例

```text
codex.exe -s workspace-write --add-dir <副本> exec resume --json --skip-git-repo-check -c approval_policy="never" -o <final> -m <model> -c model_reasoning_effort="<effort>" <thread_id> -
```

沙箱与挂载选项放在 exec 前，续接不传 --color。正常续接通过 stdin 传入角色、黑板路径和新增消息。会话失效时移除 ID，使用规则、技能、黑板、总目标、追加要求和最近六次交锋重建。切换模型或强度只清空对应端，修改房间权限或挂载会清空两端。

调度者使用四段式施工单并在末尾给出 ndw-decision JSON 或独立尾标。无法解析时暂停请示，执行者除 ASK_USER 外默认回交调度。房间对外状态为 idle、running、awaiting_user、paused 或 failed。兼容字段 phase 细分 ready、calling 与 waiting。

## 流式执行记录

AGY 的 read_file 参数中若有图片后缀或 ImageOptions，可作为看图记录。run_command 从输出的 Command exited with code N 提取退出码。无数值时兼容无错误的 DONE 或 completed，明确非零退出码优先。

AGY 读取 NDJSON 的 init、step_update、command_result、result 和同名嵌套对象。首次收到 conversation_id 时立即记入 live 并异步写入任务，变更模型后旧会话不能覆盖新会话。Codex exec 使用 --json 和 -o，按项目编号合并更新，最终文件优先。两个管道各用独立线程读取。只记录 CLI 公开的进度摘要和执行事件，未公开的推理不采集。

SQLite 在原 events 表新增 trace 和 interrupted，旧记录的过程为空。当前发言通过 live.rev 更新。Windows 使用独立进程组和 taskkill /F /T /PID，POSIX 终止进程组。截停保留原角色、已收到的公开内容、会话信息和可核查的输出节选，写入 transcript.md。恢复时 context.md 会纳入近期截停记录。云端请求能否撤销取决于服务商。

## 模型与额度协议

- AGY 从 `agy models` 提取精确 ID。按显示名末尾的强度聚合，例如 Gemini Neon 的 XHigh 对应 `--model gemini-4-neon-xhigh`。Orchestrator 保留完整名称，禁用档位选择。仅在 CLI 默认模型下可以单独传递 `--effort`。额度由 `agy usage` 读取，未返回重置时间的窗口保持未知。
- Codex 通过 app-server 标准输入输出完成 initialize、initialized、model/list 与 account/rateLimits/read，按响应 ID 匹配并支持翻页。剩余比例为 100 减去 usedPercent，最低为 0。模型调用使用 `--model` 和 `-c model_reasoning_effort="high"` 等参数。
- 发言开始时复制本轮设置。中途更改 AGY 选项后，旧会话 ID 不会写回覆盖新设置。新会话带全部历史追加要求，续接时只包含尚未送达的新增要求。续接失败会重新生成包含历史要求的短指令，超长内容按上述规则转到 context.md。切换 Codex 不会重置 AGY 会话。
- 模型和额度查询独立于发言调度。点数、可用模型与重置时间均以本机 CLI 返回为准，界面不推测未返回的额度。

## 兼容桌面模式

先在网页创建桌面任务，在已登录的 Antigravity 中打开 NeonDragonWorker 并粘贴网页交接指令。桌面端只读要求依靠该会话自身权限和指令。

1. 在项目根目录运行 `.\Bridge.bat`。对照网页的任务 ID，仅处理匹配的任务。
2. 按指令读取资料，把 UTF-8 Markdown 写到输出指定的 runtime/<ticket>.json。为兼容旧版保留后缀，旧 JSON 文本也会完整保存。不要修改其他文件。
3. 执行输出中指定的 `.\Bridge.bat <ticket>` 提交一次。默认等待 90 秒，可以用 `.\Bridge.bat <ticket> --wait 15` 修改本次等待时间。
4. 如果返回 calling 或 ready，表示等待超时而非提交失败。只能执行不带票据的 `.\Bridge.bat --wait 15` 再次领取。不要重发之前的票据。追加要求、暂停或停止会使原票据失效。
5. 任务 ID 发生变化或者显示 paused、idle、awaiting_user、failed 时停止。网页暂停或停止只会废弃桌面票据与终止调度器自己启动的 CLI，无法杀掉外部桌面会话。

## 周限额与调度者交接

AGY 默认、Gemini 和 orchestrator 只看 Gemini 周池，Claude 或 GPT 看 Claude/GPT 周池。仅在周窗口均无可识别分组名时检查全部周项。Codex 独立检查周窗口，短时窗口不参与保护。

任一有效周剩余不高于 quota_floor（默认 2%，0 关闭）时，调度者停止派单和生图，列出已验收的文件路径、未完成事项和恢复后的首步，末尾给出 COMPLETE。若额度已耗尽，恢复后先核对宿主交接、transcript.md 与实际文件，再继续。
