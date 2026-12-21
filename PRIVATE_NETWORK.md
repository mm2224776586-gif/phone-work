# 用 Tailscale 连接自己的 Phone Work 工作站

GitHub 公开的是源码和连接方法。每位部署者使用自己的服务器、域名和账号。下面的 phonework.example.ts.net 是示例，不能直接访问。不要公开邀请链接、授权密钥、配对码或工作站令牌。

## 1. 三台设备加入同一个私网

1. 在 Ubuntu ECS 按 [Linux 安装说明](https://tailscale.com/download/linux) 安装 Tailscale。运行 `sudo tailscale up`，本人打开终端给出的授权页面确认设备。运行 `tailscale status` 和 `tailscale ip -4` 核对设备及私网 IPv4。
2. 在 [Tailscale 管理后台](https://login.tailscale.com/admin/machines) 找到服务器，记录完整 DNS 名称。按 [HTTPS 指南](https://tailscale.com/kb/1153/enabling-https) 在 DNS 设置启用 MagicDNS 和 HTTPS。证书签发时主机全名可能进入公开证书日志，设备名不要含敏感信息。
3. 手机和 Windows 从 [官方下载页](https://tailscale.com/download) 安装客户端。登录同一私网，Android 允许系统 VPN 请求。使用另一账号时，由管理员邀请并批准，登录后选服务器所在的网络。只授权需要使用的成员访问服务器 TCP 443。
4. Windows 运行 `tailscale ping phonework.example.ts.net`。能 ping 通只说明私网可达，下一步还要配置应用。

## 2. 服务端准备

已有可用工作站的用户直接看第 3 节。首次部署需先准备 Ubuntu 上的后端、依赖、工作目录和 Caddy。这里介绍私网接入，不是裸机一键安装脚本。

- 参考 [服务单元](cloud-backend/deploy/grokbot.service) 核对用户、目录和环境。后端以单进程监听 127.0.0.1:18870，设置 GROKBOT_PRIVATE=1 和 GROKBOT_AUTO_TUNNEL=0。桌面兼容层需要 GROKBOT_DESKTOP=1 和 GROKBOT_ORIGIN=https://phonework.example.ts.net，末尾不加路径。
- 参考 [Caddyfile](cloud-backend/deploy/Caddyfile)，在 **Caddy 服务环境** 设置 PW_DOMAIN 为服务器完整 DNS 名称，PW_IP 为服务器的 Tailscale IPv4。按 [Tailscale 与 Caddy 集成说明](https://tailscale.com/kb/1190/caddy-certificates) 配置证书获取权限。校验配置后重载服务。不要公开 18870，无需启用 Funnel。
- Caddy 将 /api/ 和 /zivora-api/ 转给后端。/grok/ 对应服务器的 desktop 静态目录。公开仓库不附带受限原页、人物资源或安装包。取得对应授权后按 [开发交接](AI_HANDOFF.md) 构建并部署。仅连接安卓后端无需桌面原页。
- 在已入网的 Windows 执行 `curl.exe --noproxy "*" -i https://phonework.example.ts.net/zivora-api/me`。启用桌面接口后，未登录收到 401 表示接口可达且要求登录。若为 502 先查上游服务，证书报错先查完整域名与签发权限。

## 3. 手机先连接，电脑再配对

1. 手机打开 Phone Bot → 设置 → Bot 的云端电脑。地址填 `https://phonework.example.ts.net`，不加 /grok/。用自己工作站的访问令牌或可用的短时配对码连接。私有模式不在启动日志打印局域网配对码。管理员应在可信环境确认有效令牌配置，文件方式对应后端数据目录的 remote_token.txt。不要把令牌写进 URL 或发到 GitHub。
2. Windows 已安装客户端的 `%LOCALAPPDATA%\PhoneWork\Windows\station.txt` 填同一 HTTPS 地址，保存后重开。也可以在已部署原页时访问 `https://phonework.example.ts.net/grok/`。
3. 在已连接的手机设置点「获取电脑配对码」，在电脑输入 6 位码。浏览器和 Windows 客户端分别配对。换设备时可在手机「管理电脑会话」撤销旧会话。
4. 手机发送一条无敏感内容的测试消息，电脑打开同一工作站、同一云端对话核对。手机本地对话不会自动上传。

## 常见故障

- 手机能用而电脑超时，先查 Tailscale 网络选择、代理和 DNS。只为自己的工作站设置必要的直连规则，不关闭全局防火墙。
- 只看到 404，核对桌面兼容层开关和静态目录。列表 GET 成功但 Bot 仍加载失败，检查启动请求是否出现 409，见开发交接。
- 不要用重装、清数据或取消鉴权排查连接问题。私网连接与应用配对是两个独立步骤。
