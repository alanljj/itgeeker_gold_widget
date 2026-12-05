# ITGeeker Gold Widget 使用手册

## 1. 简介

**ITGeeker Gold Widget** 是一款基于 Python 与 PySide6 编写的轻量级桌面黄金价格悬浮小组件，支持人民币/克（Au9999）与美元/盎司实时切换展示。

---

## 2. 运行与安装

### 环境要求
- Windows 10 / Windows 11（推荐）
- Python `>= 3.14`
- 依赖包：`PySide6 >= 6.11.1`、`requests >= 2.34.2`

### 从源码运行
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

使用 `uv` 运行：
```powershell
uv sync
uv run python main.py
```

### 打包构建 EXE
项目提供打包脚本 [build.py](../build.py)，默认以单文件模式直接输出 `dist/ITGeekerGoldWidget.exe`；每次打包前会自动检测 `dist/` 中已有的 `.exe` 文件，读取其版本信息并重命名为 `原文件名_v版本号.exe` 保留（例如 `ITGeekerGoldWidget_v0.8.3.exe`）：

```powershell
uv run python build.py
# 如需目录模式或自定义输出目录：
uv run python build.py --onedir --distpath dist
```

---

## 3. 桌面交互说明

- **拖动移动**：在浮窗内部按住鼠标左键拖动即可移动位置；靠近屏幕工作区边缘（约 `12px`）时会自动贴边吸附，且无法将窗口拖出所有屏幕边界之外。
- **拖拽缩放**：将鼠标移至浮窗四边、四角或右下角缩放手柄处，光标变为缩放箭头后按住左键拖拽即可调整浮窗大小，窗内字体、按钮与间距会自动等比适应。
- **币种切换**：点击浮窗右侧的 `$ USD` / `¥ CNY` 胶囊按钮，立即在美元/盎司与人民币/克之间切换并刷新行情。
- **右键菜单**：在浮窗任意位置点击鼠标右键，或右键点击系统托盘图标，可执行：
  - `立即刷新`
  - `窗口置顶 / 取消置顶`
  - `设置`
  - `访问官网`
  - `关于`
  - `退出`
- **托盘图标**：左键单击或双击系统托盘图标可快速显示/隐藏主浮窗。

---

## 4. 设置项说明

打开 **右键菜单 → 设置** 可配置以下选项（点击确定后立即生效并保存）：

### 外观
- **背景颜色**：自定义卡片背景色。
- **背景透明度**：范围 `30 ~ 255`，数值越小越透明。
- **文字颜色**：自定义主窗口文字颜色。
- **字体大小**：范围 `8 ~ 32 px`，同步作用于主窗口、右键菜单、托盘菜单与弹窗；增大字号时若当前窗口不足以容纳新字号，窗口会自动适度扩大以避免文字裁切。
- **字体粗细**：支持 `细体 (Light)`、`常规 (Normal)`、`中等 (Medium)`、`半粗 (SemiBold)`、`粗体 (Bold)`。

### 数据
- **刷新间隔**：自动拉取行情的周期，范围 `10 ~ 3600 秒`（默认 `60 秒`）。
- **价格单位**：`CNY (人民币/克)` 或 `USD (美元/盎司)`。

### 窗口
- **启用窗口置顶**：使浮窗始终显示在其他普通窗口之上。
- **开机自动启动**：写入 Windows 当前用户注册表启动项 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`。

---

## 5. 配置文件说明

配置文件保存在用户目录下：

```text
%USERPROFILE%\itgeeker_widget_config\config_gold.json
```

常用字段说明（默认值定义见 [config.py](../config.py)）：

| 字段 | 默认值 | 说明 |
|------|--------|------|
| `window_x` / `window_y` | `100` / `100` | 窗口左上角屏幕坐标（像素） |
| `window_width` / `window_height` | `320` / `180` | 窗口逻辑宽高（像素） |
| `monitor_id` | `""` | 所在显示器硬件接口标识 |
| `monitor_name` | `""` | 显示器系统名称（如 `\\.\DISPLAY1`） |
| `monitor_serial` / `monitor_model` | `""` | 显示器序列号与型号（辅助匹配） |
| `window_rel_x` / `window_rel_y` | `null` | 窗口相对当前显示器 `WorkArea` 的归一化比例坐标 |
| `always_on_top` | `false` | 是否窗口置顶 |
| `bg_color` | `"#1a1a2e"` | 背景颜色 HEX |
| `bg_opacity` | `220` | 背景透明度（`30 ~ 255`） |
| `font_size` | `14` | 字体大小（`8 ~ 32 px`） |
| `font_weight` | `"normal"` | 字体粗细（`light` / `normal` / `medium` / `semibold` / `bold`） |
| `text_color` | `"#ffffff"` | 文字颜色 HEX |
| `refresh_interval` | `60` | 数据刷新间隔（秒） |
| `currency` | `"CNY"` | 默认货币单位（`CNY` / `USD`） |
| `auto_start` | `false` | 是否开机自启 |

---

## 6. 多显示器位置记忆机制

在多显示器、混合 DPI（如 100% 与 150% 混用）或显示器休眠唤醒场景下，组件会自动记录目标显示器的硬件唯一标识与窗口在工作区内的相对比例坐标：
- 休眠或显示器拓扑变化期间会暂缓保存临时坐标，避免系统将窗口暂时聚拢到主屏时覆盖原位置；
- 待系统完成多屏布局（约 `800ms` 防抖后），通过原生 Win32 `SetWindowPos` 将浮窗精准还原到原显示器的对应比例位置；
- 若目标外接显示器已被物理拔出，则自动安全回退到主显示器工作区内显示。
