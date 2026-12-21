## 2026-12-18 Phone Work × Zivora

执行依据见 [定稿](PHONE_WORK_ZIVORA_INTEGRATION_PLAN.md)。工作分支 `codex/zivora-integration`，只在本机提交。用户要求聚焦必要验收。以下按阶段记录实况。

### S0 已完成

- 以 main 11c9d16 的 13 项本机修改单独提交 81eb516，标签 `v3.1.7-pre-merge`。Android 3.1.7 / 26。原差异、空暂存差异、状态、协议样例和 Chrome 390×844 模拟首页、聊天、项目、照片库、设置截图在本机 `.git/pw-317/`。演示视频未纳入版本库。回看基线用标签，在独立目录恢复，勿覆盖现工作区或数据库。
- 基线 npm build 和 5 组脚本共 16 个 PASS，PhoneReceipt 3 项、engine-core 2 项通过。隔离 test_cloud_e2e 107 通过，32 个警告含 Windows asyncio 退出清理。未连接 ADB 真机。
- aaac945 单独修复 A17。仅豁免脚本开头导入、新建、直接移除同一默认表的明确写法。先复现 3 项误判，修复后 18 项通过。未执行删除和支付。

### S1 核心服务已上线，真机与真实模型待验

- 新表保存提交摘要、设备绑定、上传与指令回执，旧 submissions 保留五列。手机在 IndexedDB 以连接凭据派生密钥加密待发项，先查回执再允许同 ID 重试。旧连接保留在原连接存储内，切换需目标探测通过并重载。外观带版本。单设备撤销使原凭据失效。
- ECS 使用本机 SSH 别名 phonework-deploy，非 root，只允许 sudo 重启 grokbot.service。/opt/phonework/current 指向 releases/s1c，服务账户 grokbot，数据 /var/lib/grokbot，空工作站。依赖锁在 /opt/phonework/requirements.lock 和 dsh-runtime/package-lock.json。Python 3.12.16，Node 24.24.0 满足 DSH 0.2.2-rc.5 实际要求 >=24.9。Caddy 仅绑定 Tailscale IPv4，使用证书自动集成，后端 127.0.0.1:18870，关闭访问日志与公网隧道。私网域名从 ECS /etc/phonework.env 读取。Tailscale 与阿里云内网地址冲突，tailscaled 启动后只放行指定 DNS 与软件源已建立连接的回包，见 deploy/phonework-ecs-dns。
- 本机核心 9 项、P1/P3 八组通过。ECS 隔离真实 DSH SDK + 合成模型、浏览器、文件交付等 4 项通过。独立验证 Chromium 沙箱、bubblewrap Python 生成中文工作簿、宿主数据目录不可见。隔离 Python 不开放网络工具桥，终端执行禁用。服务重启后私网 HTTPS 未鉴权返回 401。无生产凭据迁移，未做真实手机配对、计费模型或长期压测。尚未验证断线后的手机原生命令终态找回。

### S2 本地关键路径通过，按用户要求暂停

- 用户已确认本人私网托管许可。电脑 BFF 6f78e61 默认关闭，启用需 GROKBOT_DESKTOP=1 和 GROKBOT_ORIGIN。ECS 仍是 S1，未部署原页。长期部署账号已验证，临时管理员授权会过期。禁止向公开仓库或 APK 加入原包。
- desktop-web/build.py 参数为固定 d7344c7 检出根目录、全新输出目录、HTTPS origin。校验原始 Git 对象后只修改入口和可读脚本，生成 SHA256 清单。本机只读输入在 %TEMP%/pw-zivora-d7344c7，产物在 .git/pw-317/desktop，清单在其同级。原页对照用 NODE_PATH 和虚拟环境 Python 执行 desktop-web/smoke.py 加产物目录。清除测试环境变量后再启动日常工作站。
- test_zivora_compat.py 两项通过，覆盖模拟手机起任务、电脑追加附件、同 ID 重交 30 次仅一次插话、过期停止、撤销和输入转换。Chrome 原页配对、历史、上传、发送、刷新恢复、停止接口成功。原页测试通过适配器 RPC 发送，未验全部按钮。修复刷新未重新订阅和 stop 缺 JSON 类型。未启动 OpenMuse。
- 下次从 S2 继续。先补手机电脑配对码和会话管理入口、电脑刷新跨断线持久待发，实测双端接管与核验交还、撤销和版本冲突，补齐未开放控件禁用和资源安全检查，再部署原页及 BFF。未联调真机、未配置云端模型凭据，S3/S4 未开始。旧手机及本机工作站保持原状。

### S2 私网部署及必要隔离验收完成（2026-12-18）

- 版本 1811b4b、9f8ea3f、ec800a9。ECS current 指向 /opt/phonework/releases/s2a，Caddy 托管仅本人私网的 /grok/，服务通过 current/desktop.env 开启 BFF。S1c 保留。若要回退，核对无人执行后将 current 原子切回 releases/s1c 并重启 grokbot.service，保留数据，旧版无 desktop.env，电脑入口关闭。未推送。
- 固定 d7344c7 输入，校验 1002 个上游文件，独立 HTML 壳不发布，清单与产物在本机 .git/pw-317/desktop-s2.manifest.json 及 desktop-s2/。采用同源 Cookie 和 CSRF，单次码两分钟，电脑会话八小时，后端重启需重配。对话、上传、文件、审批、停止、预览与接管共用一个工作站。日程、插件等未开放目录只返回空集合，不提供写操作。
- Android 3.1.8 / 27 保留原 UI、入口和工作站切换，增加获取电脑配对码及撤销。npm 构建、Gradle、签名与 3.1.7 一致性、P3 两项通过。APK 在根目录，未安装。用户明确实机加入 Tailscale 和升级留在 S4。首次需通过受控管理通道签发手机配对链接，已配对 ECS 的手机才能签发电脑码。
- 本机后端 11 项、Linux 隔离 6 项通过。desktop-web/smoke.py 指向独立产物目录，默认验证停止，设置 PW_HANDOFF=1 验证真实 Chromium 练习页看屏、点击和交还。两次均截断上传及消息响应，核对一份附件、一条消息、一个运行。原页操作调用原适配器 RPC，非全按钮遍历。Windows 测试关闭长连接偶有 WinError 10054 和退出超时日志，断言及进程退出码正常。ECS 用正式 HTTPS 打开配对页，未登录机密接口 401，缺失脚本 404，18870 只监听回环。没有向正式库写测试消息。
- 边界：未跑真实模型、真机、Mac 或跨设备网络。已提交消息可在同一电脑会话刷新后查回执，上传中的文件在整个页面被杀时尚不能跨重启恢复。人物和文件联动按 S3 继续。

## 2026-12-18 S3 手机体验与电脑联动

- 本地提交 3a3d85b，分支 codex/zivora-integration。ECS 空闲时原子切换到 releases/s3a。回退先确认无活动任务，再将 /opt/phonework/current 原子切回 releases/s2a 并重启 grokbot.service，不回滚数据库。重启后电脑网页需重新配对。未推送。原始演示视频未跟踪，保持原样。
- 原页版本 d7344c7、补丁 2，私有产物 .git/pw-317/desktop-s3b。原页菜单搜索支持查看命中上下文、打开会话。revision 映射版本链。手机只有指定 ECS HTTPS 地址加载三个 SRI 固定脚本，播放器限制 DPR 2，原版文件及许可证保留于私网目录，未放进 Git 或 APK。经典 SVG 保留。localStorage 的 pw.motion、pw.cards、pw.crop 分别置 off 后重载可关闭。
- 结果卡仅从交付文件生成，UTF-8 CSV 限 64KiB、2–8 列、1–50 行，校验哈希，绘制首个有限数值列。其他格式保留正文与附件。框选在聊天看屏工具栏，接管时禁用，加入附件后手动发送。电脑原页使用现有版本提示。
- 本机及 Linux 隔离 pytest 各 7 项。desktop-web/mobile-smoke.cjs 传私有 motion 目录，Chrome 模拟角色 21×8、差异、图表引用、版本列表与裁剪零上传通过。desktop-web/smoke.py 原页模拟搜索定位、提交、恢复和控制通过。npm、Capacitor、Gradle 两项指定单测与打包通过。私网 /grok/ 及脚本 200，未知资源 404，未登录搜索及健康接口 401，允许 https://localhost。
- Android v3.1.9 / 28 调试包在项目根目录，签名匹配 v3.1.8，未安装。手机已入私网，S4 再做保数据覆盖安装、新增 ECS 配对、真实跨端外观与版本跳转、断线回执、接管和回退。尚未做真机性能和耗电验证，ECS 未配置真实模型凭据。

### S4 第一轮（2026-12-18，未全部通过）

- 一加 PLK110 真机签名与待装包一致，adb install -r 从 3.1.7/26 覆盖到 3.1.9/28。首次安装时间未变，启动前核对本机聊天与安全配置文件 SHA-256 一致。原 APK 在本机 .git/pw-317/installed-s4.apk，偏好备份在手机应用私有 no_backup/s4_before_319，不含完整 WebView 数据。不可卸载清数据。
- 冷启动 TotalTime 339 ms，真机界面有 11 个对话选项，进入项目、照片库、返回及设置正常。单次采样 PSS 182726 KiB、14931 帧中 203 帧卡顿。真机 WebView 访问 ECS HTTPS 未认证健康接口 401，证书及网络可达。ECS 磁盘占用 21%，服务采样 56832000 B。以上非长时基准。
- 隔离回归 16+8 通过，含提交去重、绑定、版本、桌面撤销、接管断开、离线重放、过期配对、邮件模拟回执和恢复。ECS 执行 cloud-backend/deploy/check_rollback.py，参数为 s3a/cloud-backend、s2a/cloud-backend 的绝对目录。隔离模拟库 S3→S2 写入→S3 保留增量，SQLite 备份恢复通过。线上仍为 s3a，未恢复或覆盖正式库。
- 首次绑定等待管理员签发一次性配对码。临时 root 已过期，部署账号无签发权限。手机原连接保留。待真机 ECS 绑定、正式数据备份、跨端任务与版本、真实模型、移动网络、流量及耗电检查。Windows 原页仅完成此前隔离测试，Mac 未测。未切为日常使用。

### S4 真机配对完成（2026-12-18）

- 一加 v3.1.9 经 Tailscale 绑定 ECS，配对、健康、重载后 bootstrap 均 200。真机设置显示云端在线、保留 1 个原工作站入口。未覆盖旧站，未合并历史。电脑首次配对、真实模型与跨端任务仍待验证。
- ebff436 只提交了本地云助手规则。ECS 临时规则曾恢复杭州接口 HTTPS，持久化未成功，云助手命令通道仍异常。此次通过 VNC 签发一次性码。

### S4 真机模型联通（2026-12-18）

- 486834e，Android 3.1.10 / 29。设置中增加本机已保存模型同步入口，仅限已配对指定 ECS、云端尚无 Key、指定服务地址。原生弹框确认，手机直连 HTTPS，不跟随重定向，不向 WebView 返回密钥。密钥轮换可在设置中填写新值保存。严禁将密钥或配对码写进仓库。
- npm、Capacitor、Gradle 指定测试与打包成功，签名匹配 3.1.9，覆盖安装后聊天和安全配置哈希一致，首次安装时间保留。实机同步后云端显示 Key 就绪，在新对话只提交一次简短算术问题，HTTP 200，收到 919。未单独核算计费或核验供应商请求日志。没有从聊天复制密钥。
- Windows 已安装 Tailscale，需本人登录 ECS 所在私网后用手机获取电脑码，验证 /grok/ 的历史接力。不把这次手机验证计为 Windows 联调通过。原云助手网络问题独立存在。

### S4 Windows 与真机接力（2026-12-18）

- Windows 已登录同一 Tailscale 私网。Chrome 使用 %LOCALAPPDATA%/PhoneWork/PrivateDesktop 独立配置，旁边 Phone Work.lnk 打开私网原页。手机签发一次性电脑码，ECS 配对 200，/me、/chats 200，打开和刷新均看到手机结果 919，关闭后以同一配置重开 /me 200。未重复请求模型。
- 限制：直接加载原页超时，单次 orca-adapter.js 采样约 13 KB/s。上述浏览器联调使用本地 desktop-s3b 的静态文件，逐个比对 ECS 990 个文件 SHA-256 均一致。HTML、认证和数据来自真实 ECS。普通启动快捷方式不注入缓存，冷启动性能仍未通过。电脑会话有效期 8 小时，服务重启或过期后需重新配对。尚未完成 Mac、长稳、网络切换和正式备份。未推送。

### Windows 独立客户端（2026-12-18）

- 按用户要求直接复用固定 Zivora 原页。desktop-web/windows 是 WinForms + WebView2 x64 独立应用。安装在 %LOCALAPPDATA%/PhoneWork/Windows/PhoneWork.exe，桌面与开始菜单 Phone Work 已指向它。旧浏览器入口保留为 %LOCALAPPDATA%/PhoneWork/Phone Work - Chrome.lnk。WebViewProfile 与 Chrome 会话独立，不同步或复制 Cookie。
- 私有构建在项目根执行 python desktop-web/windows/build.py .git/pw-317/desktop-s3b .git/pw-317/s4-verified.txt .git/pw-317/wv.zip。最后一个文件为 NuGet Microsoft.Web.WebView2 1.0.4402.50，构建时校验固定包摘要。升级前退出客户端，重新核验 ECS 对应桌面发布目录的 SHA-256 清单。原页、资源、授权文件与个人会话不上 Git，不打入 APK。仅供本机私用。
- 990 个本地文件逐一对照 ECS，运行时验证摘要。沿用 HTTPS 原站地址，静态页面走本地，/zivora-api/ 走真实私网，客户端单独直连，未改 Windows 系统代理。真机签发一次性码，配对后确认历史问题及 919。退出重开后约 4.8 秒恢复同一历史，重复打开保持单进程。未发新模型消息。当前为未签名本机版，依赖 WebView2 和 Tailscale，电脑会话有效期 8 小时。未测新壳全部附件、看屏、接管及长稳。

### Windows 原版桌面布局修正

- 旧版仅验历史，未发现高 DPI 下 CSS 宽度进入手机断点。实际窗口截图与固定版本 showcase/desktop-library.png、ocean-create.png 对照后修正。依设备比例及窗口尺寸调整 WebView2 缩放，去重 Windows 标题栏，复用原窗口按键和原生拖动区，宽屏启动展开原版资料库。window.js 作为程序集资源，访问仅限定本站顶层页面，消息只处理窗口动作。
- 已替换本机 EXE。测试 860×560、1280×800、2048×1344 均能看到桌面侧栏及历史。打开新建 Bot 核对原版角色选择器后取消。实机截图在 .git/pw-317/windows-desktop.png、windows-picker.png，仅本机，不发布。原图库示意与固定版本的表情选项折叠方式有差别。未改手机和 ECS。

## 2026-12-18 审查修复与上线（S4 继续）

- 私网 ECS 已切至 /opt/phonework/releases/s4fix，旧版 s3a 保留。切换前后活动任务均为 0，服务 active，未登录 health、原页、me 分别为 401、200、401。旧进程退出较慢，后续留意长连接排空时间。
- 私有沙箱保留网络隔离，提示改走顶层工具。缩小工作簿、列表、表头审批误报。电脑支持邮件草稿复核与版本检查、轻量进度、伙伴职责保存、持久化有期限的会话摘要。邮件仅模拟，未实际发送。
- 支持简单 XLSX 和 CSV、多指标切换、柱线图和新版提示。手机框选转入对应聊天待发。人物选择器更新，首次从私网加载并校验后可用离线缓存，清缓存后需重新加载。未把上游资源提交或打进 APK。
- Android 3.1.11 (30) 同签覆盖，本地聊天与安全配置哈希不变，原站保留。Windows 已更新，启动读取 %LOCALAPPDATA%\PhoneWork\Windows\station.txt，填写 HTTPS 源或回环 HTTP 源，不带路径。换站需目标兼容 BFF 并重新配对。外链经用户确认交默认浏览器。已用手机完成旧版内存会话迁移后的首次重新配对，电脑查到原 919 历史。
- 本地后端 36 + 3 项通过，ECS 隔离库 36 项通过，990 个静态资源摘要一致。Android 构建及选定单测、人物断网重载与框选模拟、桌面隔离冒烟通过。服务重启后会话恢复仅隔离测试。看屏已限频，月流量未实测。
- Caddy 静态压缩与缓存、云助手限定回包规则仅在发布目录，caddy adapt 和 bash -n 通过。系统配置未替换，部署账号只能重启 grokbot。待管理员检查并启用，验证云助手、重启持久性和实际吞吐。尚未完成复杂任务跨端实测、长期弱网和密钥轮换。

## 2026-12-18 S4 隔离验收完成，保留现网

- [S4 验收记录](S4_ACCEPTANCE.md) 列出 A01–A24 的证据、样本和未测边界。后端选测 78 项通过，20 轮界面接力、30 次丢响应、两设备并行和候选版隔离回退通过。正式切换不在本轮范围。
- 用户决定保留现网 s4fix，未确认正式备份。s4rc1 只供隔离测试，新增购物页异常防重试保护未上线。没有使用正式数据库跑测试。私网冷下载超时，Mac 和手机实际换网未测。
- 北京时间 18:27 起，ECS 隔离混合测试完成 7200 秒。48 轮后端各 9 项、45 轮真实 Chromium 接管均通过。49 次采样 OOM 计数为 0，最低可用内存约 6.35 GiB，45 次浏览器退出后残留进程均为 0。11 轮出现 asyncio 子进程退出时 Event loop is closed 警告，未判作无警告通过。现网 s4fix 保持 active，重启计数为 0。

## 2026-12-18 Windows 连接恢复

- 复现桌面连接错误。Windows 全局 TUN 接管 ECS 公网端点，Tailscale ping 曾超时。用户授权仅此实例直连，通过 Clash Verge 的 TUN route-exclude-address 增加单个 /32，并保存本机配置。未关闭全局代理。ECS 端点实测走 WLAN，其他地址抽检仍走 Meta，应用继续使用 Tailscale HTTPS。未重启 Clash 验证持久性。
- 原客户端重新打开恢复历史，私网 ping 32–39 ms。193327 字节的原页适配脚本最后连续四次完整下载约 0.31–0.34 秒。若再次变慢，检查 TUN 例外是否仍存在，换 ECS 地址需重新配置。
- Windows 壳启动错误页在只读探测成功后有限重载。desktop-web/windows/reconnect.cjs 五项通过。校验 990 个文件后构建并替换本机 EXE，旧版留在安装目录 PhoneWork.pre-reconnect.exe，保留原进程和 WebViewProfile，新逻辑下次启动生效。未切换 ECS、未修改正式库。

## 2026-12-18 Windows 侧栏重复空对话

- create_bot 已用 thread-{bot_id} 创建主线程。原页 createAgent 再 POST chats，多出一个 quick 线程。Windows 适配器改用已建主线程。旧数据仅在列表隐藏同伙伴同标题、无消息、空闲且未置顶的冗余 quick 条目，保留项目、未读、待发送和当前会话。未删库或按名称合并伙伴。
- PW_ROSTER=1 的隔离测试和原页上传恢复回归通过。核验 990 项，仅 orca-adapter.js 静态内容变化。已更新并重开 Windows 客户端，收到历史，仍可见 6 行名为 1 的条目。未更换 ECS 上的浏览器原页。

## 2026-12-18 v3.1.12 正式收尾

- 本节取代此前“保留 s4fix”“尚无正式备份”的状态。基于 d38a3c6，Android 31 同签覆盖，前后聊天与安全配置文件摘要一致，原工作站保留。APK 为 grok-bot-v3.1.12.apk，沿用本机 debug 签名。
- ECS 当前 /opt/phonework/releases/v3112，前版 s4fix 保留。版本目录 cloud-backend/snapshot-before-start 标记 pre-v3112。服务在工作站锁内、初始化数据库之前，以 grokbot 自身权限生成 /var/lib/grokbot/backups/pre-v3112，核心压缩包试解包并验证数据库完整性和密钥，uploads、workspace、watch 文件另存并逐项校验，verified.json 是校验清单。手机鉴权健康检查 snapshot_verified=true。仅同机升级前快照，含密钥，严禁公开。未覆盖恢复正式库，不含后续新增任务和浏览器登录态。回退前保留增量，先用副本演练；核心恢复与文件目录恢复分开操作。后续发布使用独立标记，不重复使用本次目录。
- 本地前端构建、Android 单测和打包成功，后端选测 17 项，ECS 隔离 12+7 项，990 份原页资源校验通过。服务切换时旧进程退出约 90 秒；切换后未认证 health、原页、me 分别 401、200、401。新版私网禁用 watch_page，通知监听未主动授权。日历跨时区及通知验证码过滤仍有限制。
- 真实手机经 ECS 已配置模型完成虚构销售制表。Windows 重开免重配，侧栏出现验收任务。下载 sales.xlsx 用 openpyxl 验证双表、静态数值、去重 A2 与取消 A3。上海 2050、杭州 1780、北京 1400；5 笔销售 5650、退款 420、净额 5230。验收记录和文件保留。此次未修改云助手和 Caddy 系统配置。

## 2026-12-19 手机旅行卡片 v3.1.13

- Android 32 同签覆盖，聊天和安全配置摘要一致。ECS 已切到 releases/v3113，前版 v3112 保留。启动前快照 pre-v3113 已校验，健康回执通过。
- 内置 travel MCP 提供 search_hotels、map_link、flight_link，既有天气与铁路 MCP 的结构化结果也可在手机 ResultCards 展示。航班及高德仅为查询链接，不代表实时票价、营业状态或预订。酒店数据取 Trip.com 公开页面，部分字段为繁体，源站变更或限流可能无法取得价格。图片直连 Trip.com CDN。
- 本地 9 项及 ECS 11 项选测通过，Android 构建与选定单测通过。真机杭州西湖 2027-01-08 至 09、两位成人一间房，模型实际调用 travel MCP，返回 3 张酒店详情，图片全部加载，宽 363 无横向溢出。点击酒店详情打开系统浏览器。未下单。天气、火车结果转换及航班、地图链接有单测，未逐一真机核验。

## 2026-12-19 · Android 3.1.14（33）
酒店卡片、全部酒店及匹配的 Trip.com Markdown 链接在独立 HotelActivity 内打开，保留返回聊天按钮，不注入 Capacitor 桥。来源页需联网，地图仍为外链。构建及选定单测通过，一加真机覆盖安装后本地聊天与安全配置哈希一致，旧杭州卡片加载酒店相册、地址、评分和评论数，系统返回后 3 条酒店仍在。未改 ECS。

## 2026-12-19 · ECS v3114b 重复伙伴
发现 8 个独立同名同形同色伙伴，未捕获原始触发动作。双端共用创建接口对同名同形同色同提示词且未指定外观或外观一致的请求返回 409，不自动合并。云端 cloud-backend/duplicate-bots.json 记录已核对的重复 ID 到原 ID 的映射，部署保留该文件，移除后重启即可恢复显示。仅隐藏未使用且符合检查的副本及原伙伴创建两秒内的同名空 quick。未删库。隔离测试 11 项通过，追加 quick 检查后复测 4 项通过。实机刷新 8→1，列表仅一条，备份验证通过。

## 2026-12-19 · Windows 读取重试
已安装 win-retry，私有构建目录 roster-retry、retry-verified.txt。登录、伙伴、会话 GET 遇网络错误或 408/502/503/504 最多重试 3 次。模拟断网后 503 再成功，创建 POST 仅一次。Windows 重启实测 Guide 和单行 1 可见，初次失败原因未复现。未更改 ECS 网页。

## 2026-12-19 · Windows 右侧文件预览
已安装 win-dock，构建输入仍为 roster-retry / retry-verified.txt。Windows 构建校验原件后生成分栏版资源并重新计算内嵌摘要。PW_DOCK=1 的 desktop-web/smoke.py 对打包后 frontend 测试 sample.txt，1000/1280/1560 宽度、草稿和关闭通过。原版支持的预览生效，纯下载入口不变。启动曾观察到列表 GET 200 后自动 POST bots 409，未交互时改为只读匹配唯一配置，不创建。安装后 Windows 可见 Guide 和单个 1，未证实所有加载故障都由此引起。

## 2026-12-19 · Windows 链接右侧预览
已更新 win-dock 安装版。聊天 HTTP(S) 外链在单独 LinkProfile 的 WebView2 打开，保留浏览器打开、刷新、返回、关闭。预览禁用下载、宿主桥和权限请求。PW_DOCK 模拟切换文件与链接保留草稿通过。实机从杭州西湖聊天点击查看详情，确认 Trip.com 酒店名和相册加载，左侧输入框仍可见。

## 2026-12-19 · Android 3.1.15（34）手机稳定性、L2 跨 App 记忆与后台静默查课定闹钟
- 移动端前端修复：移除 [App.tsx](src/App.tsx) 高频 SSE/同步与 [ChatView.tsx](src/components/ChatView.tsx) 发送路径中多余的 `flushSync`，新增 `routeSlotRef` 孤儿视图节点清理守卫防止 WebView 堆积僵尸页面导致输入框和返回键失灵；优化 [OceanAvatar.tsx](src/components/OceanAvatar.tsx) 调度器与 [index.css](src/index.css) 模糊半径，一加真机首页待机 GPU 占用由 ~81% 降至 ~3.1%。
- L2 引擎修复（`engine-core`）：支持跨步 `memo` 记事与离屏文本摘要，修复跳 App 失忆（课表 08:00 被误设为 14:00）；调整 `Prompts.kt` 复核 JSON 顺序（`reason` 先于 `ok`）并提升复核 `max_tokens` 至 1024；增加 `com.phonework.grokbot` 起始转圈防误判 `wait` 提示与课表周次/日期核对规则；新增 L2 原生 `set_alarm` 静默动作。
- 后台查课与静默闹钟增强：新增 [CourseScheduleStore.kt](android/app/src/main/kotlin/com/phonework/grokbot/phone/CourseScheduleStore.kt)（无障碍自动捕获已查看过的 i山大真实周课表并联合系统日历查询）与 [CourseAlarmReceiver.kt](android/app/src/main/kotlin/com/phonework/grokbot/phone/CourseAlarmReceiver.kt)（经 `AlarmManager.setAlarmClock` + `USE_EXACT_ALARM` 静默定闹钟、同步系统日历提醒，全程不切换当前聊天页）。
- 验证：`engine-core` 全部 17 项单测通过、`npm run lint`（0 errors）与 `npm run build` / `cap sync` / `assembleDebug` 通过；APK 同签（`e5086f28...`）覆盖安装至一加 PLK110（`grok-bot-v3.1.15.apk`），原聊天/配对/工作站保留；真机实测自动捕获 i山大第 16 周与第 17 周全部 14 天真实课表（含 12/17 08:00 与 19:00 两节课、12/20 无课、12/24 两节课），`set_alarm` 17.5ms 静默完成且前台始终保持 `com.phonework.grokbot`。未改 Windows 与 ECS。

## 2026-12-19 · Android 3.1.16（35）实时查课、跨周翻页与系统「时钟」真实建闹钟
- 实时查课与系统时钟落地：针对 v3.1.15 仅用缓存回复及 `AlarmManager` 闹钟不在 ColorOS「时钟」列表显示的问题，在 [CourseScheduleStore.kt](android/app/src/main/kotlin/com/phonework/grokbot/phone/CourseScheduleStore.kt) 新增 `executeLiveCourseTask`：真实切至 `i山大`（`cn.sduonline.isdu`），自动关闭残留遮罩/周次弹窗（`纱罩`/`第X周`/`课程信息`），通过 Flutter `PageView` 最大可滚动容器的 `ACTION_SCROLL_BACKWARD`/`ACTION_SCROLL_FORWARD` 确定性跨周翻页至目标周，读取目标日全天真实课程（早/午/晚全节次）并同步缓存。
- 真实可见闹钟与步骤展示：[Sys.kt](android/app/src/main/kotlin/com/mobileuse/v0/Sys.kt) 新增 `setSystemClockAlarm`（调用 `AlarmClock.ACTION_SET_ALARM` 并携带课程标签与 `EXTRA_SKIP_UI`）并在 [V0Service.kt](android/app/src/main/kotlin/com/mobileuse/v0/V0Service.kt) 接入 `set_alarm`，直接在系统内置「时钟」创建并开启真实可见闹钟，同时写入系统日历；完成后自动切回 Phone Bot。[MobileUseBridgePlugin.kt](android/app/src/main/kotlin/com/phonework/grokbot/MobileUseBridgePlugin.kt)、[bridge.ts](src/services/bridge.ts) 与 [App.tsx](src/App.tsx) 打通 `phoneProgress.detail` 实时步骤推送与消息气泡可折叠步骤卡（`steps` → `computerSteps`）。
- 路由补全：[TaskRouter.kt](engine-core/src/main/kotlin/com/phonework/router/TaskRouter.kt) 将 `i山大` 与课表查询词纳入手机端路由，修复无“闹钟”关键词的纯查课指令被判到 `cloud_vm` 的问题。
- 真机全链路实测（一加 PLK110，覆盖安装 `grok-bot-v3.1.16.apk`，聊天/配对/工作站保留）：`engine-core` 全部 17 项单测与前端 `lint`/`build` 通过；①“12.17 号的课程并订闹钟”6.1s 自动从第 18 周回翻至第 16 周，读出 08:00《大数据管理与分析》与 19:00《神经网络与深度学习》两节课并生成 5 步轨迹；②“下周四有什么课并订闹钟”5.4s 自动前翻至第 17 周（12/24）读出两节课并完成设闹钟；③截图系统内置「时钟」列表确认 `08:00 响一次 | 大数据管理与分析` 与 `19:00 响一次 | 神经网络与深度学习` 均真实存在且开关已开启、状态栏闹钟图标点亮；④“明天有没有课”2.9s 回翻至第 16 周准确返回无课并完整推送 `phoneProgress` 实时步骤、自动回到 Phone Bot 前台。未改 Windows 与 ECS。

## 2026-12-19 · ECS v3116drag 与 Windows 桌面端远程接管手动拖拽
- 后端拖拽透传：在 [zivora_compat.py](cloud-backend/app/zivora_compat.py) 的 `desktop_input` 中支持 `left_click_drag`（校验 `startX/startY/x/y` 视口边界及可选采样轨迹 `points`），在 [browser_handoff.py](cloud-backend/app/browser_handoff.py) 新增 CDP `drag_xy` 与 `human_input` 的 `action="drag"`（Playwright 与 CDP 双引擎按用户实际指针轨迹执行 `mouse.down → move → finally mouse.up`）；补充 [test_zivora_compat.py](cloud-backend/tests/test_zivora_compat.py) 边界与轨迹单测。
- 桌面画面交互：在 [desktop-web/build.py](desktop-web/build.py) 与 [desktop-web/windows/build.py](desktop-web/windows/build.py) 的 `orca-screen.js` 补丁中恢复手动拖拽转发，并在 `pointerdown`/`pointermove`/`pointerup` 采样真实鼠标移动轨迹一并原子发送，避免与 200ms 推帧 `frame_id` 校验冲突。
- 验证与发布：本地隔离 `pytest` 4/4 通过、ECS 隔离 `pytest` 4/4 通过；ECS 已切至新版本目录 `/opt/phonework/releases/v3116drag`（保留 `releases/v3114b`，启动前触发 `pre-v3116drag` 快照标记），`grokbot.service` 状态 `active`，`/grok/` 200、未登录 `/zivora-api/me` 401；Windows 客户端已从已核验输入构建 990 文件并更新至 `%LOCALAPPDATA%\PhoneWork\Windows\PhoneWork.exe`（备份 `PhoneWork.pre-drag.exe`，保留 `station.txt` 与双 Profile），实机重开已自动恢复配对会话与「购物」对话及资料库。待用户在真实页面接管时手动实测滑块拖拽手感。

## 2026-12-19 · ECS v3117pc 与 Windows PC 本地文件反向桥（桌面 & 文档）
- 云端反向文件桥与模型工具：新增 [pc_bridge.py](cloud-backend/app/pc_bridge.py)（`PcBridgeHub`，严格白名单仅限 `desktop`/`documents`、防路径穿越与 35MB 大小限制、一次性传输票据），在 [main.py](cloud-backend/app/main.py) 暴露 `WS /api/pc-bridge`、`POST /api/pc-bridge/push/{transfer_id}` 与 `GET /api/pc-bridge/status`，在 [zivora_compat.py](cloud-backend/app/zivora_compat.py) 新增经桌面登录态+CSRF 鉴权的 `POST /zivora-api/pc-bridge/token` 签发可吊销的专属设备令牌；在 [tools.py](cloud-backend/app/tools.py)、[planner.py](cloud-backend/app/planner.py) 与 [runner.py](cloud-backend/app/runner.py) 注册 `pc_search_files` / `pc_fetch_file` 工具，拉取后自动调用 `register_artifact` 作为聊天附件卡片直推手机与桌面端（手机端零改动）。
- Windows 本地守护进程：新增 [pc_bridge_daemon.py](desktop-web/windows/pc_bridge_daemon.py) 与 [Start-PcBridge.ps1](desktop-web/windows/Start-PcBridge.ps1) / [Stop-PcBridge.ps1](desktop-web/windows/Stop-PcBridge.ps1)，通过 `SHGetFolderPathW` 识别本机真实「桌面」与「文档」目录，直连 Tailscale 私网 WSS（禁用系统代理避免受 Clash 影响）、支持断线指数退避重连，配置与日志存放于 `%LOCALAPPDATA%\PhoneWork\PcBridge\`（不入库）。
- 验证与发布：新增 [test_pc_bridge.py](cloud-backend/tests/test_pc_bridge.py) 覆盖路径越权拦截、鉴权/CSRF、模拟 PC 桥搜索→上传→`artifact` 交付下载全链路；本地隔离 `pytest` 6/6 通过、ECS 隔离 `pytest` 6/6 通过；ECS 已切至 `/opt/phonework/releases/v3117pc`（保留 `v3116drag`、`v3114b`），`grokbot.service` `active`，`/grok/` 200、未登录 `/zivora-api/me` 401；本机已签发令牌启动守护进程，ECS 实测 `pc_bridge` 状态 `connected: true`（`roots: ["desktop", "documents"]`），本机双目录扫描 ~578ms。待用户从手机发一句真实取文件指令做录屏实测。

## 2026-12-19 · ECS v3117b 修复数据清洗脚本误触发敏感审批
- 修复 [tools.py](cloud-backend/app/tools.py) 中 `run_python` 的 `sensitive_intent` 误判：对脚本 `purpose`、Python 注释/字符串/f-string 中无害的数据清洗表述（如“删除重复行/缺失值/异常值”“remove outliers”）及纯局部计数变量（如 `removed_rows`）做精确脱敏，不再误弹「允许执行可能删除文件或付款的操作吗？」；真正删除磁盘文件（`os.remove` / `unlink` / `删除原始文件`）和付款操作保持严格拦截。
- 补充 [test_sheet.py](cloud-backend/tests/test_sheet.py) 回归测试，本地与 ECS 隔离 `pytest` 均 34/34 通过；ECS 已切至 `/opt/phonework/releases/v3117b`（保留 `v3117pc`），`grokbot.service` `active`，本机 PC 文件桥自动重连恢复 `connected: true`。真机此前实测已从桌面拉取 `实验数据.xlsx` 并成功输出 `方案对比图.png` 与 `实验数据_清洗汇总.xlsx`。

## Grok 卡片与 Pages 整合

基于 haomingweng3-eng/phone-work 的 feat/grok-cards-and-fixes（57359e8）移植，保留本地 Git 历史。手机设置中的「界面风格」可切换经典玻璃和 Grok 暖白，默认经典。聊天支持周日程、购物、消费分类、重复及跨日 ICS、建议追问。桌面增加卡片和邮件草稿映射。

Pages 的版本、批注和清单操作使用工作站数据目录中的 pages.db。/api/pages 和 /api/templates 需要工作站认证，尚无独立手机端管理页。页面视图通过 HTTPS 提供 15 分钟单页会话。计划字段只保存配置。私网 watch_page 默认关闭，显式设置 GROKBOT_ALLOW_PRIVATE_WATCH=1 才开放。

本机独立保留 desktop/motion 与 public/motion（含许可证），不随本仓库提交。需要离线构建时，从上述固定提交单独取这两个目录，保留 LF 和原始字节，手机校验 SHA-384。未提供本地资源时可回退到已校验的缓存或 HTTPS 服务。设置 PW_OFFLINE_MOTION=1 后运行 node desktop-web/mobile-smoke.cjs public/motion 可测试离线资源。

## Android v3.1.17（36）教我做

- 设置页 TeachingPanel.tsx 通过 MobileUseBridgePlugin.teaching 连接 PhoneTeaching.kt、TeachingRules.kt 和 TeachingStore.kt。手机聊天使用明确的「执行技能」前缀。本机技能独立加密保存，不修改云端浏览器技能、麦克风或语音通话。
- 录制限本人主动选择的应用，3 分钟超时。只按用户核对后的按钮标签请求 L2，固定顺序和控件，AI 输出限命名、别名和步骤说明。回放仅使用可见且唯一的无障碍节点，不按坐标盲点。常用导航之外的点击需确认，敏感步骤交还。
- PLK110 真机同签名覆盖升级，录制世界时钟和秒表，L2 生成名称与说明，保存后再次覆盖验证持久化及自动切换，删除测试技能。未验证医院小程序、医保码或交易。前端构建通过，Android 9 项单测通过。独立 APK 在本机项目根目录，不含另行分发的 motion 资源。

## 三端更新 3.1.18（37）

- ECS 从 v3117b 切换至 v3117-dd9d322，标记 pre-v3117-dd9d322，健康接口验证启动前快照。启用公开网页监控。隔离测试 27 项通过，实测商品搜索及网页读取。
- Windows 基于 roster-retry 重建，990 项资源验证，保留原工作站与两个 Profile，重启后进入原聊天，PC 桥在线。旧安装保留在本机临时目录 pw-release-dd9d322/previous。
- 手机同签名覆盖，私人本机包含已校验离线头像。新增设置中的 Pages 与模板入口。真机读取模板和页面，隔离工作站测试清单、批注、版本和导入，不在正式环境新增测试数据。APK 和私有资源不入库。

## Android 3.1.19（38）

- 教我做支持同页重复点击、选项目标状态和草稿补录。i山大自习室观察可见楼栋列表，结合楼名补齐校区导航，旧技能只在加载时补齐。真机验证原技能成功抵达「青岛校区振声苑」，从头示范也录到三步。
- VideoTeaching.tsx 导入录屏，默认用 ML Kit 本机中文识别、核对文字后提交 L2。已有 DeepSeek 配置用文字模式，直接视觉输入返回 400。真机测试视频抽取 11 帧，纠正文字后产生三步草稿。没有上报事件且无画面变化的点击仍可能漏记。
- 原签名覆盖，安装包哈希核对一致，Android 10 项单元测试通过。本次无云端或 Windows 变更。

## Android 3.1.20（39）

官方 DeepSeek 接口使用 deepseek-flash 分析视频预览帧。核对文字模式继续使用手机 L2 文本模型，调整 JSON 输出和超时、截断提示，增加无需发送数据的手动草稿。真机使用合成视频抽取 11 帧，两条路径均返回三步。没有发送用户原录屏。安装包与真机哈希一致。
