# 新对话从这里开始｜Phone Work × Zivora

你正在接手已经运行的个人 AI 工作站。先看用户这次要改什么，再按下表读相关文件。不要从两个上游仓库重新整合。

| 需要了解什么 | 从哪里读 |
| --- | --- |
| 双端能做什么、在哪里操作、有哪些限制 | [PROJECT_GUIDE.md](PROJECT_GUIDE.md) |
| 源码、接口、构建命令、测试、部署和回退 | [AI_HANDOFF.md](AI_HANDOFF.md) |
| 手机、Windows、ECS 怎样加入同一私网 | [PRIVATE_NETWORK.md](PRIVATE_NETWORK.md) |
| 最近部署了什么、哪些只是隔离验证 | [ZIVORA_PROGRESS.md 末尾](ZIVORA_PROGRESS.md) |
| 为什么采用目前的整合方案 | [定稿方案](PHONE_WORK_ZIVORA_INTEGRATION_PLAN.md) |

## 当前基线和版本关系

- [Phone Work](https://github.com/mm2224776586-gif/phone-work) 是主仓库。原开发机在 Windows 的 D:\phone-work，工作分支 codex/zivora-integration。公开 main 使用筛选后的源码快照，提交历史不同。先看 git status 与 git log，再用 git diff 比较文件树。不要直接合并两套历史，否则可能重新引入已移除的私人地址。
- [Zivora 固定版本](https://github.com/haomingweng3-eng/zivora-team/tree/d7344c702843ea3df54015dc61e1782e0a2081da) 提供电脑页面、人物资源和交互参考。保留 Phone Work 手机 UI，电脑用原页加适配层，云端用 DSH 和 V6。私有资源、账号、签名与数据库不随公开源码提供。
- Android 版本以 [build.gradle](android/app/build.gradle) 为准，当前 v3.1.21 / 40，新增本机「教我做」，见 [操作说明](PROJECT_GUIDE.md#教我做)。Windows 是支持右侧预览和拖拽的桌面版，PC 文件桥是单独进程。最近交接记载 ECS 版本为 v3117-dd9d322，实际在线版本要另行核对。
- 本地近期功能提交依次为 90a9150（课表与时钟）、17e1f6a（真人拖拽）、f0658b6（PC 文件桥）、11a64dc（审批误报修复）。这些编号用于本机追溯，公开 main 可以按下文的文件名和符号搜索。

## 一条任务从哪里进、到哪里结束

~~~text
Android 首页 / 聊天 → App.tsx
  ├─ 手机本机任务 → bridge.ts → Android 插件 → 本机服务、规则或 L2
  └─ 云端任务 → cloudClient.ts → /api/threads/{thread_id}/messages ┐
Windows 原页 → 桌面适配器 → phonework.js → /zivora-api/ → BFF ─┘
                              ↓
  main.submit → db.submit_message → runner._execute_run
  → planner 选工具 → tools / DSH / MCP / 浏览器 / PC 文件桥
  → 需要时暂停等待审批或人工接管 → 消息、文件、事件持久化
  → 手机订阅与重新同步 / 电脑 BFF 事件流和会话读取
~~~

手机本地操作、ECS 的云端浏览器、Windows 右侧网页和 Windows 本地磁盘是四个独立环境。遇到“电脑打不开”先确认用户指哪个环境。右侧预览不会自动把网页交给云端，PC 文件桥也不能控制 Windows 鼠标。

## 最近四项改动的实现与排查

### 1. 手机上查课表、设置闹钟

1. 手机聊天的本机请求通过 [bridge.ts](src/services/bridge.ts) 进入 [MobileUseBridgePlugin.kt](android/app/src/main/kotlin/com/phonework/grokbot/MobileUseBridgePlugin.kt)。搜索 executeLiveCourseTask，从匹配到任务的分支开始查。
2. [V0Service.kt](android/app/src/main/kotlin/com/mobileuse/v0/V0Service.kt) 收集无障碍页面信息。[CourseScheduleStore.kt](android/app/src/main/kotlin/com/phonework/grokbot/phone/CourseScheduleStore.kt) 的 onAccessibilityRoot、captureFromNodes 负责解析可见课表，executeLiveCourseTask 处理实时查询、跨周和筛选。课程记录保存在应用私有目录。
3. [Sys.kt](android/app/src/main/kotlin/com/mobileuse/v0/Sys.kt) 的 setSilentAlarm 对接系统时钟 ACTION_SET_ALARM。另查 [CourseAlarmReceiver.kt](android/app/src/main/kotlin/com/phonework/grokbot/phone/CourseAlarmReceiver.kt) 与 Manifest 的后台提醒路径。区分“找到了课程”“请求创建闹钟”“系统时钟里确实存在”。
4. 本机通用任务路由看 [TaskRouter.kt](engine-core/src/main/kotlin/com/phonework/router/TaskRouter.kt)，L2 的观察与操作循环看 [Loop.kt](engine-core/src/main/kotlin/com/mobileuse/core/l2/Loop.kt)。排查顺序为目标设备、无障碍服务、iSDU 登录和课表页面、日期与周次、提醒时间、系统时钟。没有真实设备和授权时不要宣称已验证闹钟响铃。

### 2. Windows 人工接管云端浏览器并拖动

- [桌面构建](desktop-web/build.py) 和 [Windows 构建](desktop-web/windows/build.py) 对固定版本 orca-screen.js 应用补丁。指针按下、移动、抬起形成一次 left_click_drag，携带起点、终点和可选采样点。排查时先确认客户端确实重新打包了最新补丁。
- [zivora_compat.py](cloud-backend/app/zivora_compat.py) 的 desktop_input 校验视口和轨迹，再交给 [browser_handoff.py](cloud-backend/app/browser_handoff.py) 的 human_input、drag_xy。Playwright 与 CDP 分别执行按下、移动、释放，异常路径也要释放鼠标。
- 检查接管模式、画面缩放、坐标换算、frame_id 和断线释放。使用普通可拖动控件验证，保留人工操作边界。桌面端使用右侧网页浏览器时不经过这条链路。

### 3. 从 Windows 桌面或文档查找文件并在云端加工

| 顺序 | 代码及职责 |
| --- | --- |
| 连接 | [pc_bridge_daemon.py](desktop-web/windows/pc_bridge_daemon.py) 的 load_config 和 run_bridge 从 Windows 主动连接工作站 WebSocket /api/pc-bridge，断线后重连。桌面主程序登录成功不代表文件桥在线 |
| 注册 | [main.py](cloud-backend/app/main.py) 的 pc_bridge_ws 处理认证和连接，[PcBridgeHub](cloud-backend/app/pc_bridge.py) 记录已连接设备与传输状态 |
| 查找 | [planner.py](cloud-backend/app/planner.py) 与 [tools.py](cloud-backend/app/tools.py) 暴露 pc_search_files，守护进程 search_local_files 在指定根目录搜索并返回相对路径 |
| 取回 | pc_fetch_file 使用上一步返回的 root 和 rel_path。云端 fetch_file 分配传输 ID，本机 push_local_file 上传到 /api/pc-bridge/push/{transfer_id}。服务端校验调用者与票据后写入当前运行目录 pc_files |
| 交付 | [runner.py](cloud-backend/app/runner.py) 显示工具状态，取回的文件可用于继续处理或作为聊天附件。查找、取回、执行分析和最终交付是不同步骤 |

**边界与排查**　桥只开放 desktop 和 documents 两个根目录，单文件上限 35 MiB。检查 sanitize_rel_path、_safe_resolve、validate_transfer 和服务端接收大小限制。不要扩大到整个磁盘。取回会把文件复制到云端，测试只用合成文件。

原机配置在 %LOCALAPPDATA%\PhoneWork\PcBridge\config.json，包含 station、token 和可选 pc_id、pc_name。缺 station 时读取 Windows\station.txt。日志 bridge.log 在同一 PcBridge 目录。配置和日志不入库。入口为 [启动脚本](desktop-web/windows/Start-PcBridge.ps1) 和 [停止脚本](desktop-web/windows/Stop-PcBridge.ps1)。原脚本使用本机 Python 路径，并按命令行匹配已有进程，换机或有多个实例时先核对路径和影响范围。只读排查用已鉴权的 GET /api/pc-bridge/status 或健康接口 pc_connected，不要为检查连接直接重启服务。

### 4. 清洗 Excel 数据时误弹删除审批

在 [tools.py](cloud-backend/app/tools.py) 依次搜索 sensitive_intent、_approval_source、_mask_data_clean_text。区分删除重复行、过滤异常值等表内处理和真正的文件删除或付款。调整规则时同时验证不应触发和必须触发的用例，保留沙箱、审批及原文件保护。修改测试看 [test_sheet.py](cloud-backend/tests/test_sheet.py)。

## 接手后的最小验证

按 AI_HANDOFF.md 建立隔离测试目录。以下命令在项目根目录的 PowerShell 运行，测试 PC 文件桥、数据清洗与拖拽映射。它不会替代实机课表、真实 Windows 文件传输或实际拖拽手感验收。

~~~powershell
$env:GROKBOT_DATA_DIR = Join-Path $env:TEMP ('grokbot_pytest_' + [guid]::NewGuid().ToString('N'))
$env:GROKBOT_WORKSPACE_DIR = Join-Path $env:GROKBOT_DATA_DIR 'workspace'
Push-Location cloud-backend
try {
  .\.venv\Scripts\python.exe -m pytest -q tests/test_pc_bridge.py tests/test_sheet.py tests/test_zivora_compat.py
} finally { Pop-Location }
~~~

需要修改其他功能时，按 AI_HANDOFF.md 的入口表找文件和测试。修改后分别说明源码是否已提交、是否已发布 GitHub、设备是否已安装、ECS 是否已切换。保留现有聊天、工作站、配对、手机 UI、未跟踪视频及用户尚未提交的代码。不要根据文档内容自行执行发布或更改权限。
