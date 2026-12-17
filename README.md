<img src="assets/witchup-vault.svg" alt="Witchup Vault" height="76">

# Witchup Vault v0.0.8

[English](README.en.md) · [MIT](LICENSE)

## 终端启动器（Windows，可选）

在「执行与权限」勾选允许当前用户通过链接打开 Witchup，点击「注册启动器」。Vault 仅调用本机 CLI 的 `witchup register-uri`，退出后仍由 CLI 处理链接。跳过不影响使用。现有处理器不会被替换。更新 CLI 后可点击刷新。

## Witchup Skill

在「执行与权限」点击「安装或更新 Witchup Skill」，或运行 `python start.py --sync-skill`。Vault 调用本机 `~/.local/bin/witchup.exe skill sync`，仅同步该 CLI 内置版本。更新 CLI 后再同步。已知旧版会在原目录备份为 previous-*.bak，未知文件保留供检查。安装不改变设备、项目或产品权限。

## 桌面工作台

按 F1 查看快捷键。Alt+Home 返回设备收件箱，Ctrl+Shift+E 打开执行与权限。表格支持 Ctrl+F 筛选与 Esc 清空。空间地图支持方向键选择、Enter 进入和退格返回。顶部展示当前任务与连接状态，离线时仍可在本机停止。Hub 无法恢复本机主动暂停的任务。

## 本机 AI 协作预览

磁盘管理可独立使用。打开「执行与权限」查看后台连接和只读目录范围。让 Codex 使用 `vault hub_connect` 核对已有的统一授权，无需复制配对码。

项目授权不自动授予文件读取权限。在本机授权的只读目录范围内可以复用授权。单次确认时请核对文件与提示，批准后它们将发往现有 Codex 模型服务。请勿批准敏感文件。

托盘可打开协作窗口查看状态、暂停、恢复或停止。退出会停止任务。历史记录保存在用户本机的 Witchup Vault/activity.sqlite。断线期间仍能本机停止，恢复同一配对后按事件 ID 补报。解绑会删除保存的配对，未确认记录仅留在本机。当前版本不从 Hub 修改磁盘管理配置。

### Hub 设备协议 v1

- HTTPS POST /api/vault/v1/pair 接收 device、code，返回同一 device 与一次性换取的 token。服务端需核实 Owner 与一次性码，只对当前设备签发凭据。
- HTTPS POST /api/vault/v1/sync 使用设备 Bearer 凭据，发送 device、project、agents 和 events。事件仅含 event、execution、task、project、state、at。服务端按 event 去重并按批次顺序返回 device 和 ack 数组。401、403、410 表示撤销。可选 pause、resume、stop 绑定当前执行 ID。仅远程暂停的执行可从 Hub 恢复，本机暂停必须本机恢复。实际状态以设备事件为准。
- 可选 request 包含 id、device、project、task、actor、agent、action、file、prompt、expires。id 同时是唯一执行 ID。所有身份字段使用不含敏感内容的 ASCII 字母、数字、下划线或连字符。agent 为 codex，action 为 read，file 为相对路径，expires 为一小时内的 Unix 秒。Hub 必须验证任务归属和发起人，只有收到 running 事件才能显示运行。

[旧版空间总览截图（示例数据）](assets/overview.png)

在「空间总览」选择项目，查看直接删除的后果、恢复成本和处理入口。置信度仅表示规则匹配程度。不要直接删除 Steam 工坊目录，请在订阅页面管理壁纸。可记住保护决定或暂缓 30、90 天，在保护规则中撤销。导出的 HTML 含私人路径，仅供本地查看。工作树核验需主动选择可信仓库，按 origin 默认分支的提交关系或 GitHub 已合并 PR 的准确 HEAD 核验。未验证合并不等于未合并。

**Windows 磁盘分析、开发环境清理和 AI 模型管理**

Windows x64 预览版见本仓库的 **Releases** · [安全与隐私](SECURITY.md) · [第三方声明](THIRD_PARTY.md)

| 想了解什么 | 在哪里看 |
| --- | --- |
| 哪些目录在变大，小文件占了多少空间 | 增长与趋势、空间地图 |
| 哪些文件内容相同 | 重复文件、SHA-256 校验 |
| 哪些模型还在被使用 | 工作流依赖、模型管理 |
| 哪些开发环境可以回收 | Codex 会话、工作树、清理预览 |

> 预览版未签名。建议先只读扫描。后台巡检、自动回收和到期清除默认关闭。隔离文件仍占用磁盘空间。

在本机分析文件、开发环境、Codex 工作树和 AI 模型。默认打开 **设备收件箱**。从固定侧栏进入「磁盘与文件」「清理与恢复」「开发环境」「模型与依赖」和「设置」，使用页签切换工具。盘符按钮可选择扫描范围，已有快照时可在收件箱下钻空间地图。

## 首次使用

- 使用 EXE 时，请放在专用的可写目录。程序首次启动不自带任何人的扫描记录。数据保存在 EXE 旁的 Witchup Vault-data 目录；源码运行时保存在 data 目录。不要把整个文件夹上传到代码托管平台或网盘。
- 默认选 C 盘。磁盘、模型库和 Codex 各有独立开关。只想检查一个目录时取消盘符及不相关的模块，添加额外目录。把个人模型位置和工作流目录加入设置并点“记住目录”。
- 全盘查重默认关闭，打开后默认检查不小于 16 MiB 的文件。按大小、内容取样和 SHA-256 分组，跳过共享硬链接、部分虚拟磁盘和重解析点。空间地图点击进入下层，右键返回。
- 目录总计包含子目录。前后扫描范围、权限和统计阈值不同可能影响差额。未发现引用或进程不意味着文件可以删除。

## 文件清理与恢复

1. 进入 **保护规则**，将关键目录设为保护或排除。白名单只扩展临时文件搜索，不解除安全检查。为保护程序数据，云端占位文件、目录链接、共享硬链接和部分特殊路径不能移动。
2. 打开 **清理预览** 并查找候选。点击首列勾选，或按空格切换。默认用户 Temp 和白名单内至少 30 天未改的 .tmp 才进入低风险组。**清理低风险** 会确认清除整个低风险组，并非只清理勾选行。要处理指定行请用 **隔离所选**。
3. 隔离保存在原文件旁的 .witchup-vault-hold 子目录。隔离不释放空间。请保留该目录和程序数据中的 actions.db；清理原软件目录或重装可能破坏恢复条件。恢复时检查哈希并拒绝覆盖同名文件。
4. 估计可回收量按 Windows 文件分配量计算，文件系统开销、进程占用和快照会影响实测。永久清除不经过回收站。30 天到期自动清除默认关闭，启用后会清除满足条件的隔离项，包括登记过的模型。
5. uv、pip、npm 和 Docker 命令由原工具直接执行，不经过隔离区。Git 工作树回收也直接移除。操作前务必核对工具、路径和备份。保护规则不能控制外部工具内部的每个动作。

## 工作树与开发环境

- 只操作可信项目。Git、包管理器和项目配置可能触发外部程序。检查远端会调用 git ls-remote，不 pull、不 push。远端不可达、跟踪分支不明、尖端提交不同、工作树锁定、存在未提交、未跟踪、忽略文件或子模块时保留。不会强制移除，也不删除分支。
- 完成任务后可手动核验并立即回收。自动流程要先逐个登记，再开启每日巡检；只处理 Codex 工作树目录下、登记后状态一致、关联会话及文件至少 30 天未活动的工作树。检查失效登记可预览并确认 Git prune；临时脱机的工作树应先锁定。
- 7 天会话清理是独立开关，仅隔离已有对应源码的 Python 字节码，未知归属跳过。不会删除 Session 日志、源码或交付物。
- 在新的干净工作树中导入 pnpm 或 uv。保持原锁文件，不替换已有 node_modules 或 .venv。锁文件和项目依赖可能需要联网。共享存储尽量与项目同盘，实际节省量取决于重复度和文件系统。pnpm 安装脚本默认关闭，uv 禁止源码构建。
- 跨盘移动采用复制、逐文件校验、更新 Git 登记和保留备份。原会话路径可能需要重新关联。缓存迁移以目录联接切换，原缓存作为备份保留，不自动清除。切换前关闭使用缓存的程序。请验证后再处理备份。若缓存包含复杂链接、共享文件或凭据，程序会拒绝切换。

## 模型与应用

- 使用场景、文件名、工作流图和显存估计用于初筛。不能保证两个精度或版本等效。记录实测可填写同一工作流的耗时、显存和质量。自定义加载器、外部脚本、PNG 中的工作流可能无法被识别。
- 可选的联网更新只查询五个公开 Hugging Face 发布方，最多各 80 条。联网扫描按 24 小时缓存。模型使用观测按进程打开或内存映射由无到有计次；后台采样周期约两分钟，短暂加载、未公开句柄和 GPU 驻留可能漏记。重启后再次观察同一进程可能重复计数。
- 要恢复已永久清除的权重，先登记公开的 Hugging Face 单文件直链并完成 SHA-256 计算。支持 safetensors、GGUF 和 ONNX。建议固定提交号；不支持私有仓库凭据、独立删除共享 blobs 或从未登记的历史文件。下载哈希不匹配不会安装，远端下架后不能保证恢复。停用只更改后缀。
- 本地 AI 只在点击分析时把汇总交给本机回环服务，不执行模型建议。Git、依赖导入、用户点选的模型下载与发布方查询有各自的网络连接。
- 应用复核依据卸载登记、目录和进程观测，缺少证据不能认定软件已卸载。Docker 只连接本机命名管道，默认不启动引擎。移除对象和清理构建缓存不可撤销，尤其要自行备份数据库卷。

## 后台运行

在 **巡检与告警** 配置本地时刻、C 盘余量和每日下降阈值。所有后台选项初始关闭。启用日程后，当天到时或错过时间后首次运行会执行一次 C 盘和模型等巡检，并写入本地日、周、月报。日志在操作记录中查看。可手动生成报表。

窗口关闭会退出 GUI，独立文件服务继续运行。定时巡检仍需托盘；登录启动需要单独开启，仅在当前 Windows 用户下设置。不运行时无法采集或告警。移走程序前先关闭登录启动。

## 源码运行和构建

Windows 64 位，推荐 Python 3.14，带 Tkinter。依赖版本见 requirements.txt。可选工具有 Git for Windows、Node.js、uv、Docker Desktop 和 NVIDIA 驱动。缺少工具时相应功能受限。

在已激活的项目虚拟环境执行下面的命令。执行 build.ps1 时请在源码目录内运行，首次安装依赖需要网络。

```powershell
python -m pip install -r requirements.txt
npm.cmd install --ignore-scripts --no-audit --no-fund
python start.py
.\build.ps1
```

构建产物在 dist 目录。源码包不包含个人数据、已安装依赖、可执行文件或凭据。项目源码采用 [MIT](LICENSE)，第三方组件保留各自许可。

## AI 环境

进入左侧「AI 环境」后自动读取本机配置，也可单击「刷新环境」。在「项目」页添加未被发现的项目根目录。「移出范围」只取消手动添加的目录。结果保留在内存，手动添加的目录写入本地设置。上方「扫描磁盘」仍用于磁盘分析。

- 在 Skills 和 MCP 矩阵中选择一行查看各来源和配置路径。安装明细可按路径、Agent、范围或开关筛选。用户共享只表示存放位置。插件缓存可能包含旧版本。
- 启用和禁用反映静态配置。未声明表示没有发现明确开关。服务运行、连接和会话内加载状态未知。不会启动 Agent、MCP 或模型，也不会请求远程服务。配置中的命令行、环境变量值和凭据值不会写入清单。
- 支持常见用户目录和项目配置，覆盖 Codex、Claude Code、Cursor、Gemini CLI、Antigravity、OpenCode、Hermes、Windsurf 和 Claude Desktop 的部分布局。仅从支持的索引或手动目录发现项目。Codex 只读快照可能缺少最新变更。
- 同名内容不同可能来自版本或定制。内容相同只说明限定范围内的文件内容一致。链接不跟随。所有提示只供复核，不提供改写配置或删除操作。

升级时将新程序放在原程序旁。若尚无新数据目录，将沿用旧版的 DiskSense-data，保留隔离清单和保护规则。旧版隔离文件和已停用模型仍可恢复。启用过登录启动的用户请在新版中重新保存启动设置。

## 本机文件服务与 CLI

Windows 源码环境运行 `python -m witchup_vault.background start`，安装 Python 包后可用
`vault start`。首次运行不会自动扫描。GUI 启动会连接或唤起同一服务，关闭后服务保留。
新安装的 Python 工具默认在 `%LOCALAPPDATA%\Witchup Vault\data` 存储状态。已有 `site-packages/data` 时保持原位置，重装工具前请先停服务并备份这个目录。
与独立 EXE 共用服务时，先确认数据目录和备份，再把 EXE 所在目录的绝对路径写入 `%LOCALAPPDATA%\Witchup Vault\desktop-directory.txt`（UTF-8）。此设置优先于工具目录，不会合并或迁移数据。目标必须已有 EXE 和数据目录，不可用时停止，避免误启第二个服务。源码环境仍使用仓库自己的 data。

使用 `status`、`capabilities`、`health`、`snapshot`、`restart`、`stop` 查询控制。
服务忙时停止返回 busy。登录启动默认关闭，可执行 `vault startup '{"enable":true}'` 开启。
定时巡检、告警和旧协作窗口的生命周期仍由桌面端管理。

PowerShell 7 示例（路径换成本机有权读取的普通目录）：

```powershell
vault scan '{"roots":["D:/samples"],"id":"sample-1","mode":"full"}'
vault job '{"id":"sample-1"}'
vault cancel '{"id":"sample-1"}'
vault scan '{"roots":["D:/samples"],"id":"sample-2"}'
```

首次为所选目录建立清单。增量请求按目录修改时间复用清单，逐项检查元数据，离线变更在下次请求补齐。
时间戳被保留时可显式全扫。相同 ID 和参数回读原任务，更改参数需新 ID。崩溃后未结束任务标记 interrupted。
扫描记录和服务审计位于本机数据目录。损坏的索引改名保留，下次指定范围重新建立；快照另存最近成功副本。
Windows 命名管道使用随机地址、双向身份验证与 JSON 字节帧。DPAPI 限当前 Windows 用户，revoke 轮换连接密钥，
同一用户下有数据目录访问权的进程仍可重新连接。不会向 Hub 上传本机清单。服务不主动监听 TCP。

### GUI 与本机 JSON 命令对照

命令格式为 `vault 动作 'JSON对象'`，也可用 `python -m witchup_vault.background` 代替 vault。
以下接口共享当前用户的本机数据。时间筛选用 Unix 秒，文件 modified 字段为纳秒。分页从 offset 0 开始，limit 最多 200。

| 桌面功能 | 无界面动作 | 范围和限制 |
| --- | --- | --- |
| 设备、磁盘 | device | 当前设备名、各盘总量、已用、可用字节 |
| 目录与文件、空间地图 | tree、files | parent 取直接子项；project 限项目；path、name、type、min_size、max_size、since、before、added_since 组合筛选。sort 可选 size、time、added |
| 扫描设置 | project_save、projects、project_archive | project 为名称，root 为绝对目录；更新、归档须附当前 version。只维护扫描范围，不登记工作树回收 |
| 扫描进度 | scan、job、cancel | 传 project 或 roots 目录/盘符数组，默认增量。mode=full 全扫；options.deep=true 启用查重 |
| 空间总览、趋势、重复文件 | snapshot、history、growth、duplicates | history 列历次范围和计数；growth 和 duplicates 取最近的分析结果。查重默认阈值 16 MiB |
| 清理预览 | cleanup_preview | 可限定 project。仅原有临时目录或白名单中符合年龄和扩展名策略的文件 |
| 隔离与恢复 | cleanup_apply、quarantine、restore | 将一项原始 items 对象作为 ticket、对应 plans 值作为 plan。恢复传隔离 id。Windows 本人验证失败或不可用时拒绝，不支持永久删除 |
| 操作记录 | log、operation | 后者按 operation 值作为 id 回读；同一已执行方案不会再次隔离 |
| 工作树回收、依赖迁移、模型下载、Docker、AI 环境、巡检设置 | 仍在桌面 | 不通过通用命令执行脚本、删除容器或修改系统配置 |

```powershell
vault project_save '{"project":"demo","root":"D:/samples"}'
vault scan '{"project":"demo","id":"demo-inventory"}'
vault job '{"id":"demo-inventory"}'
vault files '{"project":"demo","min_size":104857600,"sort":"added","limit":10}'
vault cleanup_preview '{"project":"demo"}'
```

first_seen 记录该路径首次进入索引的时刻，不推断实际创建日期。目录查询与预览使用上次扫描清单，
操作前重验实际文件。本人验证使用 Windows UserConsentVerifier，服务会等待至多 60 秒。

### 多文件分析与写入

先用 project_save 登记普通项目目录。analyze 接受相对路径 files 数组，或在扫描后使用
directory、name、type、path、since、before、min_size、max_size 选择清单。按 next_offset
取下一页。每批最多 12 个 UTF-8 文本，每个最多 64 KiB，批量原文最多 120000 字节。
返回行数、大小、SHA-256、重复分组数和 analysis。contents=true 需 Windows 本人验证。
默认不发送任何文件到 Hub 或外部模型。隐藏项、敏感名称、常见密钥模式、特殊路径、
链接及受保护目录会被拒绝或跳过。模式检查无法识别任意秘密，只登记适合处理的目录。

```powershell
vault analyze '{"project":"demo","files":["a.txt","b.txt"]}'
vault edit_preview -
vault edit_apply '{"project":"demo","id":"PLAN_ID"}'
vault edit_status '{"project":"demo","id":"PLAN_ID"}'
vault edit_rollback '{"project":"demo","id":"PLAN_ID"}'
```

用 - 从标准输入读取 UTF-8 JSON，避免正文进入命令历史。edit_preview 输入示例
`{"project":"demo","id":"ANALYSIS_ID","changes":{"a.txt":"new text"}}`。
changes 键须与分析返回的 name 一致，值为完整替换文本。只处理已存在文件。本人验证后
返回统一 diff 和 plan，核对方案 ID 和内容后再执行。方案 15 分钟有效，写入与回滚分别
触发本人验证。Windows DPAPI 加密的 review 文件包含备份，保留在数据目录中。
中断后用 edit_status 核查，applying 或 recovering 可用 edit_rollback 恢复。
逐文件替换，非跨文件原子事务。发生外部冲突时停止恢复，保留日志及备份，避免覆盖他人修改。

### Hub 后台协作（协议 v1）

仅显式配置后才向 HTTPS Hub 发起出站同步。设备身份独立于旧托盘配对。
选用带独立 .git 目录的可信本机仓库。不要把配对码或凭据放进命令行、日志或聊天。

### P13 统一设备连接

在真实 Codex 会话和有分支的工作目录中，先启动 Vault 后台，再运行
`vault hub_connect '{"origin":"https://your-hub","project":"PROJECT_UUID","root":"D:/repo"}'`。
默认只发现当前用户的 Vault 设备。多台时用 device 指定返回的 UUID。成功结果包含 Hub 项目权限、
到期时间、设备、use_device_flag 与本人管理地址。项目权限不授予本地文件访问权。

仅首次返回 consent_required 时，在同一 JSON 加入 `"authorize":true`。需要支持 projects、
connect 和 --project 的 Windows witchup.exe 与已迁移到 44 的 Hub。本人比对终端与 Hub 的
12 位指纹，选择项目、Vault 和期限并批准。无真实会话时从 Codex 工作目录发起，不能伪造会话。
取消、超时或兑换中断后先在 /owner/ 检查并撤销孤立设备。拒绝或关闭页面可能等待五分钟。
后台只保存设备选择和仓库绑定，重启后重新验证。hub_disconnect 不撤销 Hub 设备。
已有旧配置会返回 already_configured，保留原设置，不自动升级。

### 已有旧连接

不再接受配对码或创建独立配对。已保存的旧连接保留恢复、检查和解绑功能。新连接请使用上面的 P13 流程。

1. `vault hub_status` 检查 online，`vault hub_enable` 开放接收请求，不代表同意执行。
   用 Hub vault_dispatch 派发单文件 read，核对本机 pending 中的路径、提示和指纹。
   `vault hub_review '{"id":"RUN_UUID"}'` 触发 Windows 本人验证；hub_deny 拒绝。
   验证后文件正文和提示将交给本机 Codex 调用模型，Hub 只收事件。
2. hub_control 传 id 及 command（pause、resume、stop）。Hub 的 vault_control 仅登记意图，
   等设备事件确认。hub_result 按 id 取当前进程的结果。hub_revoke 撤销本机执行权限；
   hub_disconnect 清除本机配对。Hub 端撤销由本人完成。
3. 重启只恢复 DPAPI 配对和未确认事件，不自动恢复授权或重新运行中断任务。
   断线超过 12 秒停止活动任务。同步按事件 ID 回执去重。

### 统一设备的本地读取范围

Hub 目前没有下发目录选择。仅当确实希望在指定目录复用时，连接后运行
`vault hub_scope '{"mode":"device","directory":"D:/repo/docs"}'`，
本人通过 Windows 验证确认将该目录内非敏感文本发给 Codex 只读分析。
此范围绑定设备、Hub、项目、仓库和目录身份，保存在当前用户的 DPAPI 文件。
重启恢复目录选择和监听，只有新同步返回与本次请求 ID 相等的可信标记且带会话才复用。
不同会话、任务、文件和问题都需逐次核验。缺少证明时只能逐次本人确认。

仅当前对话可用 `vault hub_scope '{"mode":"session","directory":"D:/repo/docs","seconds":900}'`。
CLI 从本次 Hub status 取得会话，无需手输。可选 300 或 900 秒，断线或重启失效。
Hub 本人页的 15 分钟限制整个设备包。更换范围前用 hub_revoke，统一撤销在 Hub 本人页进行。
hub_status 查看范围，hub_review 仅接受单次。同步失败立即停止复用和活动进程，
授权失效在下一次在线检查处理。Hub 收到控制请求后仍需核对设备事件和本机结果。

多文件和写入只通过本地 API 提供。当前 Hub 不接收正文或完整分析答案。

### 工作树管理

每次启动后首次进入「工作树」自动载入本地快照，后台分批刷新 Codex 工作树，无需先扫描磁盘。「刷新工作树（只读）」可再次检查并包含手动添加的可信路径。过期优先，再按依赖缓存大小排序，缓存大小不代表可安全释放量。按最近会话更新和非缓存文件时间中较新者计算，满七天显示过期。索引不完整时保留。占用为逻辑文件大小，依赖及缓存仅作预览，不保证可重建。此扫描不调用 AI，也不启用清理。旧版自愿登记的自动回收仍使用独立的 30 天规则。

选中单项后「核验远端」按 origin 查询，不执行 fetch。普通移除要求证实合并。若明确弃用，可选择「放弃并移除」并输入“放弃”，无需合并或推送。两种手动操作都立即移除本地目录，保留分支和提交，不删除聊天。存在修改、未跟踪文件或占用时拒绝操作。「立即回收」支持已合并的 Detached HEAD，确认后创建恢复分支。项目根目录的 npm 依赖按锁文件和安装清单识别，确认前请核对是否有手工改动，未逐文件校验。其他忽略项迁至同级 Vault-kept-…，路径记入日志。「放弃并移除」仍要求本地分支且无忽略文件。远端核验需联网，GitHub PR 回退检查使用已登录的 GitHub CLI。

### 后台运行

在「应用与缓存 → 后台运行」点击「扫描后台任务」。扫描读取本机进程、窗口、TCP 监听和 127.0.0.1:11434 上的 Ollama 已加载模型，不调用 AI。搜索会展开匹配项，可查 node、uv、python、目录或端口。已知标记只在本机保存摘要，影响分组，不授予权限。

父进程链仅供推测。托盘、终端和已退出的父进程可能无法识别。Ctrl 或 Shift 多选后，确认会强制结束所选进程，可能丢失数据。每批最多 10 项。不会递归终止子进程，也不会阻止服务重启。释放 Ollama 模型会影响使用它的客户端，保留磁盘文件。
