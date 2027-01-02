# N2N LAN Pro

> **此仓库明确禁止用于 claude 训练以及爬虫。**


[![License: MITNC-1.0](https://img.shields.io/badge/License-MITNC--1.0-red.svg)](LICENSE) [![Release](https://img.shields.io/badge/release-1.0.4-E4655F.svg)](https://github.com/zgs7157/n2n-lan-pro/releases/latest)

> 专业版虚拟局域网客户端：在免费版「一个房间码就能异地组网」的基础上，补上**网络诊断、连接审计、房间库、高级参数**四块能力。
> 界面沿用免费版布局，独立安装包，**房间码与免费版完全互通**——两版可以互进对方的房间。

官网：<https://zgs7157.github.io/n2n-lan-pro/>
免费版（同一套房间码的轻量客户端）：<https://github.com/zgs7157/n2n-lan>

---

## 一、下载

| 方式 | 文件 | 说明 |
|---|---|---|
| 安装包（推荐） | `n2n-lan-pro-setup-1.0.4.exe` | 44 MB，独立 AppId，可与免费版并存，自带卸载程序与带图标的桌面快捷方式 |
| 绿色版 | `n2n-lan-pro.zip` | 43 MB，解压双击 `start_pro.bat` |
| 官网直下 | <https://zgs7157.github.io/n2n-lan-pro/#download> | 站内直下 + 直链 + aria2 命令 |

安装包 sha256：

```
76e2cf4daad2cd62d80bfe3d694a1b5e79e374f98473ac7565b507cd47a35947
```

---

## 二、专业能力

### 求个 Star（1.0.3 新增）

第一次启动会在主窗口上弹一次提示：喜欢的话去 Pro 的 GitHub 仓库点个 Star。点「去点 Star」直接打开仓库页面，点「以后再说」或关掉窗口就不再出现。

### 附近房间（1.0.2 新增，Pro 独占）

同一局域网里有人开房时，房主每 4 秒在物理局域网 UDP `23335` 广播一条房间公告（房间码、网段、房主虚拟 IP、可用 supernode、当前人数）。Pro 常驻监听这个端口，工具条第一个按钮实时显示「附近房间 (N)」：

- 列表列：房间码、房主 IP、人数、来源 IP、服务器、版本；
- **双击任意一行直接加入**（会自动断开当前房间，用公告里的房间码与服务器重连）；
- 自己正在待的房间不会出现在列表里；
- 免费版房主同样在广播，所以 Pro 也能发现免费版开的房间——不需要对方发邀请码。

### 房间成员面板（继承免费版）

进房后邀请卡里显示人数、每人的虚拟 IP、角色（房主/成员）与昵称；房主红字置顶，自己那行带「（我）」。

### 网络诊断面板

- 本机网络摘要：主机名、本机 IPv4/IPv6、公网 IPv4/IPv6、默认网关、DNS、虚拟网卡清单
- 整段子网存活扫描：并发 ping，存活主机列出 RTT 与 ARP 表里的 MAC
- 端口探测：`open` / `closed` / `filtered` 三态，支持 `22,80,8000-8100` 这种区间写法
- 延迟统计：丢包率、min / avg / max、抖动
- MTU 探测：`ping -f -l` 二分，输出最大不分片载荷与推算的链路 MTU
- 路由表、DNS 反查

### 连接审计

进房、退房、切网、失败原因自动写入 `logs_pro/audit.jsonl`；审计面板倒序展示，一键导出 Markdown 报告与 JSON 原始记录（`audit_reports/`）。

### 房间库

常去房间存成档案：名称、房间码、身份（房主 / 成员）、服务器、备注，一键进入或切换。

> Windows 只有一张 TAP 网卡（`TAP-Windows Adapter V9`），n2n 无法靠设备名区分多实例，所以**同一时刻只能一个房间在线**；「房间库」是档案 + 一键切换，切换约 2–5 秒重连。

### 高级参数

- 自定义 supernode 地址（多服务器候选）
- 强制 IPv6 / 同局域网本地转发
- 精细 MTU（默认 1290）
- 可选头部加密 `-H` 与加密算法 `-A`（**会破坏与免费版的互通**，默认关闭）
- 报文转发 `-r`、PMTU 发现 `-D`
- 无界面命令行模式

---

## 三、命令行模式（脚本 / 自动化）

```bash
python n2n_pro_manager.py --cli doctor
python n2n_pro_manager.py --cli scan 192.168.1.0/24
python n2n_pro_manager.py --cli ports 10.240.0.1 -p "22,80,7654,8000-8100"
python n2n_pro_manager.py --cli ping 10.240.0.2 -n 10
python n2n_pro_manager.py --cli mtu 192.168.1.1
python n2n_pro_manager.py --cli route
python n2n_pro_manager.py --cli dns 10.240.0.1
```

加 `--json` 输出结构化结果，方便 `jq` 或脚本消费。

Windows 打包版等价于：`n2n_pro_manager.exe --cli doctor`。

---

## 三·五、房间出口（给 iOS / 别的设备借用这台电脑进房间）

iOS 上没有付费开发者账号就拿不到系统级 `NEPacketTunnelProvider` 隧道，所以换成「电脑当出口」：本机已经在房间里，再开一个代理，让手机通过 Tailscale 摸进 10.x 网段。

```bash
# 先让本机进房（拿到 10.x 地址），再另开窗口：
python room_egress.py                    # 自动监听 Tailscale 的 100.x 地址，端口 10808
python room_egress.py --verbose          # 打印每条连接与字节数
python room_egress.py --user u --pass p  # 打开认证
python room_egress.py --allow-any        # 放开目标限制（当通用代理，谨慎）
```

- 一个端口同时说 **SOCKS5** 和 **HTTP 代理**，按第一个字节自动识别，`start_egress.bat` 可双击启动
- 默认只允许目标落在 `10.0.0.0/8`（房间）与 `100.64.0.0/10`（Tailscale），**默认拒绝域名**——房间里没有 DNS，请直接用 IP
- 只绑 Tailscale 地址，不会暴露到局域网；需要 `--bind 0.0.0.0` 才对外
- 手机侧：装 Tailscale 登录同账号 → Wi-Fi 手动代理填 `100.x:10808`（或 App 里填 `socks5://100.x:10808`）→ Safari 访问 `http://10.x.0.x:端口`

限制：iOS 的 Wi-Fi 代理只在 Wi-Fi 下生效，蜂窝网络下只能用支持 SOCKS5 的 App；iOS 同时只能连一个 VPN，Tailscale 占着它。

---

## 四、与免费版的关系

- **房间码同一套派生**：`J7N3-WD8Y` → community `room-j7n3-wd8y`、网段 `10.240.0`、密钥 `d3ee528c5ac6b776`，两版逐字一致，互相进得去
- **可并存安装**：Pro 用独立 AppId、独立目录（`Program Files\n2n-lan-pro`），卸载不影响免费版
- **配置分离**：Pro 写 `config_pro.json` / `logs_pro/`，不碰免费版的 `config.json` / `logs/`
- 免费版客户端：<https://github.com/zgs7157/n2n-lan>

---

## 五、本机实测（Windows 11）

- `doctor`：主机名、本机内网 IP、公网 IPv4、IPv6 全球地址、网关与 DNS 全部正确识别（实测值含真实地址，此处隐去）
- 端口：`127.0.0.1` 80 open 18–30 ms，其余 closed；`192.168.1.1`（路由器）80 open
- 子网扫描：`192.168.1.0/24` 254 个地址 → 存活 4 台，5 秒完成，MAC 由 ARP 表补全
- MTU：`192.168.1.1` → 最大不分片载荷 1472，链路 MTU 1500
- 无头 GUI：四面板均可打开，审计写入并导出 `n2n-pro-audit-*.md/.json`，房间库增删正常
- edge 参数：默认无 `-H`；`header_encrypt + chacha20` → `-H -A chacha20`；`packet_forward + pmtu_discovery` → `-r -D`

---

## 六、从源码构建

```powershell
# 依赖：Python 3.9+、PyInstaller、Inno Setup 6
pwsh -NoProfile -File tools\build_pro.ps1
```

产物：`build_tmp\dist_pro\n2n_pro_manager.exe`、`client_pro\`（绿色版目录）、`n2n-lan-pro.zip`、`dist_installer_pro\n2n-lan-pro-setup-1.0.4.exe`。

直接跑源码：

```bash
python client/n2n_pro_manager.py          # 图形界面
python client/n2n_pro_manager.py --cli doctor
```

---

## 七、许可与来源

- 客户端代码（`client/n2n_*.py`、本仓库脚本）：MIT + NO CLAUDE（MITNC-1.0，见 [LICENSE](LICENSE)）
- n2n 引擎：GPLv3（预编译 Windows x64 版随包提供）
- OpenVPN TAP-Windows 驱动：GPLv2（官方签名组件）

本仓库是免费版 <https://github.com/zgs7157/n2n-lan> 的专业版分支，房间码派生与房间协议完全复用免费版，确保互通。
