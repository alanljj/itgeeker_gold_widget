# 更新日志 (Changelog)

> 当前软件基准版本：`v1.4.1.0`（以 [config.py](../config.py) 为准）

## v1.4.1.0 (2026-12-07)

### 问题修复 & 优化
- **CNY 黄金价格改为沪金99 实时行情**：参考 Android 版实现，在 [gold_api.py](../gold_api.py) 新增 `fetch_sina_gds_au9999()`（请求新浪财经 `gds_AU9999` 接口，按 `gb18030` 解码解析现价、开盘、最高、最低、昨收及涨跌幅），并将其设为 CNY 模式第一优先级数据源。
- **移除存在较大偏差的 ETF 估算数据源**：因东方财富 `push2` 接口失效后回退至 `sh518880`（华安黄金 ETF × 100），长期管理费折算导致报价与沪金99 偏差较大，现已移除该回退分支。
- **新增 USD 模式备用数据源**：新增 `fetch_sina_hf_xau()`（新浪财经 `hf_XAU` 伦敦金现货），作为 Yahoo Finance `GC=F` 不可用时的 USD 备用行情源。
- **整理与更新测试脚本**：将测试脚本归档至 `tests/` 目录，更新 [tests/test_api.py](../tests/test_api.py) 覆盖 `gds_AU9999`、`hf_XAU` 及 `CNY` / `USD` 完整回退链路校验，并新增 [tests/test_gold_api.py](../tests/test_gold_api.py) 离线单元测试。

---

## v1.4.0.0 (2026-12-05)

### 新增功能
- **字体粗细配置**：在设置对话框「外观」分组新增 `font_weight` 选项（支持 `细体 Light / 常规 Normal / 中等 Medium / 半粗 SemiBold / 粗体 Bold`），并同步保存至 `config_gold.json`。
- **8 方向窗口拖拽缩放与内容自适应**：支持拖动窗口四边与四角（以及右下角 `SizeGrip`）自由调整大小；窗口内全部文本、货币切换按钮、边距、间距与圆角半径随窗口大小与字号自适应缩放，并做文本宽度安全适配避免溢出裁切。
- **多显示器防漂移位置恢复**：
  - 新增 [display_manager.py](../display_manager.py)，通过 Win32 API（`EnumDisplayMonitors` + `GetMonitorInfoW` + `EnumDisplayDevicesW`）识别显示器硬件唯一标识；
  - 保存窗口左上角相对于所在显示器 `WorkArea` 的归一化比例坐标（`window_rel_x` / `window_rel_y`）；
  - 拦截 `WM_DISPLAYCHANGE`、`WM_POWERBROADCAST`（含休眠唤醒与息屏唤醒通知）、`WM_SETTINGCHANGE (SPI_SETWORKAREA)` 与 `WM_DPICHANGED` 消息及 Qt 屏幕拓扑信号，休眠期间抑制中间坐标落盘，唤醒后经 `800ms` 防抖延迟再调用 Win32 `SetWindowPos` 还原位置，绕过跨屏 DPI 转换时的边界钳制回弹。
- **贴边吸附与防拖出屏幕边界校验**：拖拽移动接近屏幕工作区边缘 `12px` 内自动吸附对齐，多屏拖拽可平滑跨越接缝并禁止拖出桌面可视边界或异形屏空白死角；边缘缩放同步受屏幕外边界约束。
- **打包构建与历史版本归档**：
  - 新增 [build.py](../build.py) 打包脚本，并在 [version_info.py](../version_info.py) 中自动联动 `config.APP_VERSION`；
  - 默认以单文件模式（`--onefile`）直接输出 `dist/ITGeekerGoldWidget.exe`（支持 `--onedir` 切换目录模式），打包前自动检测已有 `.exe` 并重命名为 `原文件名_v版本号.exe`（如 `ITGeekerGoldWidget_v0.8.3.exe`）保留；
  - 将版本标记文件 `.last_build_version` 写入 `build/` 目录，保持 `dist/` 目录整洁。
- **文档与静态资源整理**：将图标与截图统一迁移至 `static/` 目录，补充 [使用手册](./USER_GUIDE.md) 与文档目录结构。

### 问题修复 & 优化
- **全局字体大小与字重一致性**：新增 [ui_style.py](../ui_style.py)，修复此前修改 `font_size` 仅局部生效的问题，确保主窗口全部文本、主窗口右键菜单、系统托盘右键菜单、设置对话框与「关于」弹窗均与配置的 `font_size` 和 `font_weight` 保持一致；同时同步主窗口与托盘菜单的置顶状态文案。
- **规避过期本地 `.spec` 导致的打包资源缺失**：默认使用内置最新 PyInstaller 参数打包，自动识别并忽略仍指向旧 `img/` 路径或缺少新模块的本地未跟踪 `.spec` 文件（如需使用自定义 `.spec` 可显式传入 `--spec`）。

---

## v1.3.5.0

- 桌面悬浮黄金行情小组件，支持人民币/克（CNY）与美元/盎司（USD）一键切换。
- 支持多数据源自动回退（东方财富 Au9999、新浪 ETF 518880、新浪财经 Au9999、GoldPrice.org、Yahoo Finance GC=F）。
- 支持无边框透明卡片、背景颜色与透明度自定义、窗口置顶、刷新间隔设置、系统托盘常驻与 Windows 开机自启。
