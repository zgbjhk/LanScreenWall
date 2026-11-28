## 局域网屏幕墙 v1.0

一台电脑同时查看局域网内多台电脑的屏幕。双 exe 架构，**目标电脑无需安装 Python 或任何运行库**。

### 使用方法

1. 下载 `LanScreenWall-v1.0.zip` 并解压
2. **被你查看的电脑**：双击 `监控端\局域网屏幕墙-监控端\局域网屏幕墙-监控端.exe`，点「开始监控」
3. **要共享屏幕的电脑**：双击 `被控端\局域网屏幕墙-被控端\局域网屏幕墙-被控端.exe`，点「开始共享屏幕」

> ⚠️ 首次运行 Windows 防火墙会弹提示，**务必点「允许访问」**，否则其他电脑连不进来。

### 功能

- 宫格界面同时显示 2~30 台电脑的实时画面
- 局域网自动发现，被控端不用填 IP
- 支持跨网段（按真实掩码广播 + 网段扫描 + 多 IP 回退）
- 分辨率 / JPEG 质量 / 彩色灰度 / 帧率均可实时调节
- 单击放大、双击全屏、右键删除离线设备
- 口令保护，未通过验证收不到任何画面
- 内置网页版，手机平板浏览器也能看

### 界面

**监控端**——同时查看多台电脑：

![监控端](https://raw.githubusercontent.com/zgbjhk/LanScreenWall/main/docs/screenshot-monitor.png)

**被控端**——共享本机屏幕：

![被控端](https://raw.githubusercontent.com/zgbjhk/LanScreenWall/main/docs/screenshot-agent.png)

### 实测数据

| 项目 | 结果 |
|---|---|
| 帧率上限（1920宽） | 约 24 fps |
| 画面延迟 | 21 ~ 184 ms |
| 单台带宽（1920宽/质量75/15fps） | 约 31 Mbps |
| 并发能力 | 4 路同时共享满帧无丢帧 |

### 已知限制

- **帧率上限约 25fps**：GDI 抓屏有约 27ms 固定开销（与画面大小无关），是 Windows 桌面合成器的同步成本。改设置无法突破，详见 [README](https://github.com/zgbjhk/LanScreenWall#性能实测)。
- **Windows 锁屏 / UAC 安全桌面无法抓取**，显示为黑屏，这是系统限制。
- **跨网段需要网络允许**：UDP 广播不过路由器，被隔离的网段需手动填 IP 或找管理员开通。
- 杀毒软件可能误报 PyInstaller 打包的 exe，加白名单即可。

### 系统要求

- Windows 7 及以上（推荐 Windows 10/11）
- 无需安装 Python、.NET 或任何运行库
- exe 必须和同文件夹里的 `_internal` 一起使用，**不能单独拷走**

---

完整文档见 [README](https://github.com/zgbjhk/LanScreenWall/blob/main/README.md)。
