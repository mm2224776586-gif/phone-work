# Phone Work × Zivora｜给下一位 AI 的开发交接

维护日期 2026-12-19。本文用于定位源码、修改、测试和发布。先执行 Git 检查，若代码比本文更新，以实际版本和用户最新要求为准。

优先阅读 [新对话交接](NEXT_CHAT.md)，其中包含课表与系统时钟、本地文件桥、云浏览器拖拽和审批修复的源码入口。

## 最初整合的两个 GitHub 仓库

1. [Phone Work · mm2224776586-gif/phone-work](https://github.com/mm2224776586-gif/phone-work) 是本项目的基础仓库。保留手机 UI、工作站、DSH 与 V6 执行逻辑。整合前的 v3.1.7 和 13 个文件的本地改动已保存在本机提交 `81eb516`。
2. [Zivora Team · haomingweng3-eng/zivora-team](https://github.com/haomingweng3-eng/zivora-team) 提供桌面原页、角色资源和交互参考。构建使用 [固定版本 d7344c7](https://github.com/haomingweng3-eng/zivora-team/tree/d7344c702843ea3df54015dc61e1782e0a2081da)，重点查看 `web/grok`、`desktop` 和 `mobile`。

继续开发时使用本机 `codex/zivora-integration` 分支。两个仓库的默认分支都不能替代本机已整合的代码。

## 1. 开始前先确认环境

公开 main 以合并快照发布，包含截至本机 11a64dc 的功能变化。下文短提交号与分支名用于原开发机追溯，公开克隆以 main 的文件为准。连接步骤见 [私网教程](PRIVATE_NETWORK.md)。

当前开发机是 Windows，项目根目录 `D:\phone-work`，使用 PowerShell。以下命令均从项目根目录执行，除非另有说明。

```powershell
Set-Location 'D:\phone-work'
git status --short --branch
git log -8 --oneline
git diff --stat
git diff --cached --stat
```

- 工作分支为 `codex/zivora-integration`。功能基线 `1d091cd`，项目说明 `f8e13e3`。不要直接切回较早的 main。仅有远端仓库的 AI 要先核对是否包含这些提交，本机提交不代表已推送。
- 初始 v3.1.7 的本地改动已保存在前序提交。根目录未跟踪的 `演示.mp4` 是用户文件，保留原样。只暂存本次修改，避免 `git add .`、清理工作树或覆盖用户改动。
- 手机保留现有 UI、布局、应用数据和工作站。Windows 复用 Zivora 固定版本原页。云端沿用 DSH + V6，双端经同一工作站同步。不要为单个功能另建一套伙伴或聊天存储。
- 按任务需要阅读 [功能指南](PROJECT_GUIDE.md)、[定稿方案](PHONE_WORK_ZIVORA_INTEGRATION_PLAN.md)、[近期发布记录](ZIVORA_PROGRESS.md)。历史记录跨多次发布，可从末尾向前看。原机另有 `CODEX_CURRENT_HANDOVER.md`，它未被 Git 跟踪，新克隆缺少该文件不影响阅读本文。
- 私有原页、工作站地址、密钥、签名、浏览器会话、数据库和备份不要提交。不要向其他 AI 发送聊天中出现过的密钥。共享仓库前另查 Git 历史中的私人域名和敏感配置。

## 2. 如何判断该改哪一层

| 现象 | 第一处检查 | 第二处检查 |
| --- | --- | --- |
| 手机界面、入口或切换会话异常 | [App.tsx](src/App.tsx) 的路由、状态、hydrateFromCloud | [HomeView](src/components/HomeView.tsx)、[ChatView](src/components/ChatView.tsx) |
| 手机发不出去、重复发送、断线后不同步 | [cloudClient.ts](src/services/cloudClient.ts) 的 sendMessage、subscribeEvents、bootstrap | [main.py](cloud-backend/app/main.py) 的 submit 和 [db.py](cloud-backend/app/db.py) 的 submit_message |
| 两端都有重复伙伴 | [main.py](cloud-backend/app/main.py) 的 create_bot、[db.py](cloud-backend/app/db.py) 的 list_bots、summary、_hidden_bots、_hidden_threads | [桌面适配器生成脚本](desktop-web/build.py) 与 [Windows 打包补丁](desktop-web/windows/build.py) 内的 createAgent |
| 只有电脑显示无法加载 Bot | [phonework.js](desktop-web/phonework.js) 的 login、readStation、request | [zivora_compat.py](cloud-backend/app/zivora_compat.py) 的 bots、chats、send、stream，再查 Windows 启动阶段有无额外 POST |
| 模型不选择工具 | [planner.py](cloud-backend/app/planner.py) 的 _select_tools、[tools.py](cloud-backend/app/tools.py) 的 runtime_tools | [mcp_hub.py](cloud-backend/app/mcp_hub.py) 的工具清单、服务启动、schema 和调用结果 |
| 工具已执行但没有卡片 | [runner.py](cloud-backend/app/runner.py) 的 _execute_run 和 [cards.py](cloud-backend/app/cards.py) 的转换条件 | [ResultCards](src/components/ResultCards.tsx) 与桌面 BFF 的 message、project_messages |
| 云端代码执行、文档处理或审批异常 | [tools.py](cloud-backend/app/tools.py) 的 _run_python、_python_child、_office | [dsh_bridge.py](cloud-backend/app/dsh_bridge.py)、[runner.py](cloud-backend/app/runner.py)。保留私有模式沙箱与审批 |
| 电脑右侧文件布局、输入焦点异常 | [window.js](desktop-web/windows/window.js) 中的 sand-file-viewer__panel | [Windows 构建脚本](desktop-web/windows/build.py) 的原页焦点限制补丁 |
| 电脑点链接、网页跳转或返回异常 | [window.js](desktop-web/windows/window.js) 的 link-open、link-closed 和链接点击监听 | [PhoneWork.cs](desktop-web/windows/PhoneWork.cs) 的 External、LayoutDock、PublicLink、CloseDock、OpenBrowser |
| 手机酒店页打不开 | [TravelCard](src/components/TravelCard.tsx)、[ChatMarkdown](src/components/ChatMarkdown.tsx) → [bridge.ts](src/services/bridge.ts) 的 openHotelLink | [MobileUseBridgePlugin.kt](android/app/src/main/kotlin/com/phonework/grokbot/MobileUseBridgePlugin.kt) 的 openHotel → [HotelActivity.kt](android/app/src/main/kotlin/com/phonework/grokbot/HotelActivity.kt) |
| 手机截图、角色或通知有问题 | [ComputerSheet](src/components/ComputerSheet.tsx)、[FrameCrop](src/components/FrameCrop.tsx)、[OceanAvatar](src/components/OceanAvatar.tsx)、[BotEditorModal](src/components/BotEditorModal.tsx) | [SettingsView](src/components/SettingsView.tsx)、[ImportantMessages.kt](android/app/src/main/kotlin/com/phonework/grokbot/ImportantMessages.kt)、[AndroidManifest.xml](android/app/src/main/AndroidManifest.xml) |
| 备份、启动或发布回退 | [main.py](cloud-backend/app/main.py) 查 snapshot-before-start | [maintenance.py](cloud-backend/app/maintenance.py) 的 release_snapshot、validate、restore，及 [部署配置](cloud-backend/deploy) |

## 3. 沿着真实调用链改代码

### 消息和交付

1. 手机在 ChatView 输入，App.tsx 调用 cloudClient.sendMessage。手机接口为 `POST /api/threads/{thread_id}/messages`，初始化读取 `GET /api/bootstrap`。
2. 电脑由 Zivora 页面发出请求，经桌面适配器、phonework.js 和 `/zivora-api/` 进入 zivora_compat.py，再进入工作站共享的提交逻辑。不要把手机的访问令牌塞进网页。
3. main.py 的 submit 负责提交入口。db.py 保存消息与执行记录。runner.py 协调执行，planner.py 选择工具，tools.py、DSH 和 MCP 服务各自执行。运行结果通过事件和重新同步返回客户端。
4. 区分 `bot_id`（伙伴）、`thread_id`（对话）、`run_id`（一次执行）、`client_message_id`（客户端提交标识）和 `artifact_id`（交付物）。重连后先核对回执，避免重复运行或外发。
5. 文件相关接口在 main.py 搜索 download_artifact、versions、file_preview。桌面读取文件要经过 BFF 的鉴权和映射，不要直接把服务器本地路径拼成外部链接。

### 示例 A：给酒店卡增加一个字段

从 [mcp_travel_server.py](cloud-backend/app/mcp_travel_server.py) 的 search_hotels 和 parse_hotels 开始，确认来源有该字段，再检查 cards.travel_card 的字段白名单。runner.py 按工具名称收集结果，手机在 TravelCard.tsx 处理字段缺失和显示。电脑还要看 BFF 返回的消息与 Markdown 链接，手机卡片不会自动变成电脑组件。

测试至少覆盖正常值、缺字段和来源不可用。不要臆造房价、房态或预订成功。改酒店数据用 [test_travel.py](cloud-backend/tests/test_travel.py)。只改打开方式时，优先检查相应平台的链接处理，不必改模型。

### 示例 B：新增 MCP 能力或交付卡

先在 [后端应用目录](cloud-backend/app) 找同类 `mcp_*_server.py` 作为参考。检查 mcp_hub.py 是否注册，核对模型看到的真实工具名和参数，再追踪 runner.py 怎样处理返回值。需要交互卡时同时补 cards.py、手机渲染、桌面投影和无卡片时的可读文本。可对照 `compare_options`、`travel_card`、[CalendarCard.tsx](src/components/CalendarCard.tsx)。

需要联网、读写文件或外发时沿用权限边界。不要通过关闭沙箱、放开私网 URL 或跳过审批解决兼容问题。网页监控主要看 [watch_tools.py](cloud-backend/app/watch_tools.py) 和 [proactive_polish.py](cloud-backend/app/proactive_polish.py)。

### 示例 C：修复“无法加载 Bot”或空伙伴

先检查私网和站点，再按时间顺序查 `/zivora-api/me`、`/bots`、`/chats` 的完整请求路径、方法与状态码。一次实测中两个列表 GET 都成功，启动流程又发出 POST 创建伙伴并收到 409。不能仅凭“加载失败”判定是网络问题。日志只记录必要的状态，不记录请求凭据和聊天正文。

- 创建伙伴时数据库已经创建主对话 `thread-{bot_id}`。桌面不能再无条件补一个 quick 会话。
- Windows 启动恢复阶段尚无用户操作时，仅尝试匹配唯一已有伙伴。GET 暂时失败可重试，消息提交和创建伙伴不能随意重放。
- 正式版本目录中 `cloud-backend/duplicate-bots.json` 是经核对的重复 ID 映射。更新服务时保留它。隐藏逻辑在 db.py，保留原始数据。不要批量删除同名伙伴或空对话。

## 4. 如何测试

下列为按改动范围选择的命令。先检查本机已有工具。示例假定依赖已经安装。新设备的基础依赖见 [README](README.md)。本机临时目录、私有构建目录和 Python 虚拟环境不会随仓库克隆。

### 手机前端和 Android

```powershell
npm run build
npm run lint
# 修改了要打入 APK 的页面或原生插件时
npx cap sync android
Push-Location android
try { .\gradlew.bat :app:assembleDebug :app:testDebugUnitTest --no-daemon }
finally { Pop-Location }
```

- [android/app/build.gradle](android/app/build.gradle) 管理 versionCode、versionName 和 applicationId。当前包名 `com.phonework.grokbot`。本机 SDK 可检查 `.android-sdk`，JDK 和 AAR 依赖见 README。
- 产物 `android/app/build/outputs/apk/debug/app-debug.apk`。已有可用安装包 `grok-bot-v3.1.21.apk`（前版 `grok-bot-v3.1.20.apk`）在本机项目根目录。发布新版本时更新版本号，核对签名证书摘要与已安装版本一致。
- 需要真机升级时用 `adb install -r` 覆盖。遇到签名不匹配先找原签名。不要卸载、清数据、重置手机工作站或重新生成用户身份。
- 改动后检查首页、旧聊天、工作站及本次功能。纯 Windows 改动不需要更新 APK。

### 后端隔离测试

在独立 PowerShell 会话中使用临时数据目录，避免测试读写正式库。按功能选测试文件。

```powershell
$py = (Resolve-Path '.\cloud-backend\.venv\Scripts\python.exe').Path
$env:GROKBOT_DATA_DIR = Join-Path $env:TEMP ('grokbot_pytest_' + [guid]::NewGuid().ToString('N'))
$env:GROKBOT_WORKSPACE_DIR = Join-Path $env:GROKBOT_DATA_DIR 'workspace'
Push-Location cloud-backend
try {
  & $py -m pytest -q tests/test_zivora_compat.py tests/test_cards.py tests/test_travel.py
} finally { Pop-Location }
```

| 改动 | 追加测试 |
| --- | --- |
| 伙伴、配对、审批、桌面消息 | [test_zivora_compat.py](cloud-backend/tests/test_zivora_compat.py) |
| 交付、角色、监控等整合功能 | [test_highlights.py](cloud-backend/tests/test_highlights.py)、[test_cards.py](cloud-backend/tests/test_cards.py) |
| 断线恢复、跨设备办公 | [test_s4.py](cloud-backend/tests/test_s4.py)、[test_cloud_e2e.py](cloud-backend/tests/test_cloud_e2e.py) |

真实模型、真实网站、真实邮件与模拟测试分开记录。使用虚构样例，不读取私人资料或实际外发。真实接口可能产生费用。

### Windows 两层构建

桌面页面与 Windows 外壳有两层构建。只改 C#、window.js 或 Windows 专用补丁可直接从已核验输入执行第二层。改 phonework.js 或 desktop-web/build.py 必须先更新第一层输入，否则程序会继续打包旧页面。

**第一层：私有 Zivora 原页 → 适配后的桌面资源。** [desktop-web/build.py](desktop-web/build.py) 接受上游 Git 工作目录、尚不存在的新输出目录和 HTTPS 工作站源地址。固定上游提交为 `d7344c702843ea3df54015dc61e1782e0a2081da`。脚本从 `web/grok` 提取资源并适配。检查原页补丁是否仍匹配，禁止把私有产物放进公开仓库。

**第二层：已核验资源 → Windows 客户端。** [desktop-web/windows/build.py](desktop-web/windows/build.py) 读取资源路径、SHA-256 清单和固定的 WebView2 SDK 压缩包。清单每一行是 64 位哈希、两个空格、`./` 和相对路径。原页提取时的 JSON 不能直接当作该清单。输入变化时先审查差异和来源，再为适配后的资源生成新清单。不要绕过校验。

原开发机已有以下私有输入，换机时先检查是否存在。

| 路径 | 用途 |
| --- | --- |
| `.git/pw-317/roster-retry/` | 截至当前 Windows 构建的第一层输入，含读取重试 |
| `.git/pw-317/retry-verified.txt` | 与上述静态目录对应的输入摘要清单 |
| `.git/pw-317/wv.zip` | 固定版本 WebView2 SDK，脚本校验包摘要 |
| `%LOCALAPPDATA%\PhoneWork\Windows\station.txt` | 当前工作站源地址，安装升级要保留 |
| `%LOCALAPPDATA%\PhoneWork\WebViewProfile` | 主客户端会话。不要清空 |
| `%LOCALAPPDATA%\PhoneWork\LinkProfile` | 右侧普通网页的独立浏览数据。不要与主会话合并 |

以下命令只构建到新暂存目录，避免直接覆盖用户正在运行的程序。脚本默认写入 LOCALAPPDATA，因此须在构建后恢复变量。

```powershell
$py = (Resolve-Path '.\cloud-backend\.venv\Scripts\python.exe').Path
$b = Join-Path (git rev-parse --git-dir) 'pw-317'
$stage = Join-Path $env:TEMP ('pw-build-' + [guid]::NewGuid().ToString('N'))
$previous = $env:LOCALAPPDATA
try {
  $env:LOCALAPPDATA = $stage
  & $py desktop-web/windows/build.py "$b/roster-retry" "$b/retry-verified.txt" "$b/wv.zip"
  if ($LASTEXITCODE) { throw 'Windows build failed' }
} finally { $env:LOCALAPPDATA = $previous }
$package = Join-Path $stage 'PhoneWork\Windows'
```

本机测试依赖曾安装在 `%TEMP%\phonework-ui-test-deps\node_modules`。确认 Node 能解析 Playwright、Chrome 可用、本地 18953 端口空闲。沿用上一步的 $package，在已配置隔离数据目录的测试会话执行以下命令。

```powershell
$env:NODE_PATH = Join-Path $env:TEMP 'phonework-ui-test-deps\node_modules'
$env:PW_DOCK = '1'
try { & $py desktop-web/smoke.py "$package/frontend" }
finally { Remove-Item Env:PW_DOCK -ErrorAction SilentlyContinue }
```

[smoke.py](desktop-web/smoke.py) 启动合成工作站，[smoke.cjs](desktop-web/smoke.cjs) 驱动浏览器。PW_DOCK 覆盖文件分栏、草稿和模拟链接切换。它不会启动真实 WebView2。Windows 安装后另测真实链接、窗口关闭、输入框和已配对会话。更新时先保存用户草稿、正常退出、备份旧版、同步匹配的程序与前端资源，保留 station.txt 和两个 Profile。不要把测试环境或调试开关留在正式版。

## 5. ECS 发布与回退

仅在任务包含云端发布时使用。普通源码修改先在本地完成。当前使用 Tailscale 私网，经 HTTPS 接入，由 Caddy 和 grokbot.service 提供服务。不要为排障直接开放公网或关闭鉴权。

- 本机部署 SSH 别名为 `phonework-deploy`，权限有限。先确认连通性和 `/opt/phonework/current` 实际指向。记录中的当前发布为 `releases/v3117-dd9d322`（前版 `releases/v3117b`、`releases/v3117pc`、`releases/v3116drag`、`releases/v3114b` 已保留），不要凭本文覆盖更新的目录。
- 新建独立版本目录，保留上一版和部署专用配置。对照 [服务单元](cloud-backend/deploy/grokbot.service) 和 [Caddy 配置](cloud-backend/deploy/Caddyfile)，核实实际机器配置。不要编辑运行中的正式数据库。
- 切换前检查活动任务，使用隔离数据运行相关测试。为新版本设置独立的 `cloud-backend/snapshot-before-start` 标记。服务启动时在数据库初始化前执行 release_snapshot。不要照搬上版标记或跳过备份失败。
- 快照位于 `/var/lib/grokbot/backups/<标记>`。核对 verified.json 和鉴权健康接口 `snapshot_verified`。备份含敏感数据，属于同机升级前快照，不能替代异地备份。
- 切换 current 后重启服务，旧连接可能使退出耗时约 90 秒。检查服务状态、`/grok/`、未登录 `/zivora-api/me` 应返回 401，以及已登录双端的伙伴、聊天和文件。HTTP 200 首页不能替代真实业务检查。
- 出错时先判断旧代码是否兼容新数据，保留切换后的增量。兼容时可回切旧版本目录。涉及数据库恢复时在副本上演练，分别核对核心库、工作区和附件，不能直接覆盖正式数据。

## 6. 完成修改后如何交接

1. 列出修改文件、行为变化、测试结果和未验证的场景。注明结果属于本地代码、已安装客户端还是已部署 ECS。
2. 用 `git diff --check` 和 `git diff --cached --stat` 检查范围。只提交相关源码、测试和说明。没有明确要求时不推送远程。
3. 改了用户可见入口，更新 PROJECT_GUIDE.md。改了版本、构建、发布或回退流程，更新本文和 ZIVORA_PROGRESS.md。不要把历史测试结果说成新版本已经验证。

### 可以直接发给下一个 AI 的话

> 请接手 D:\phone-work，先读 AI_HANDOFF.md 和 PROJECT_GUIDE.md，检查当前分支、最近提交与未提交文件。按我接下来描述的功能，沿调用链定位必要源码，保留手机 UI、已有聊天、配对和工作站。先做最小范围修改和隔离验证，别把只在本地完成的改动说成已上线。完成后告诉我改了什么、在哪里使用、测了哪些、哪些还没部署，并提交相关文件到本地 Git。
