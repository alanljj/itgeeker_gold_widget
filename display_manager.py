"""
ITGeeker Gold Widget - 多显示器硬件识别、相对坐标与原生窗口定位模块
"""

from dataclasses import dataclass
import ctypes
from ctypes import wintypes
import sys
from typing import Optional

from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication, QRegion


# ---------------------------------------------------------------------------
# Win32 常量与结构体定义
# ---------------------------------------------------------------------------
WM_DISPLAYCHANGE = 0x007E
WM_SETTINGCHANGE = 0x001A
WM_POWERBROADCAST = 0x0218
WM_DPICHANGED = 0x02E0

SPI_SETWORKAREA = 0x002F

PBT_APMSUSPEND = 0x0004
PBT_APMRESUMESUSPEND = 0x0007
PBT_APMRESUMEAUTOMATIC = 0x0012
PBT_POWERSETTINGCHANGE = 0x8013

EDD_GET_DEVICE_INTERFACE_NAME = 0x00000001
DISPLAY_DEVICE_ACTIVE = 0x00000001
MONITOR_DEFAULTTONEAREST = 0x00000002
MONITORINFOF_PRIMARY = 0x00000001
MDT_EFFECTIVE_DPI = 0

SNAP_THRESHOLD_PX = 12
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_NOOWNERZORDER = 0x0200
DEVICE_NOTIFY_WINDOW_HANDLE = 0x00000000


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.ULONG),
        ("Data2", wintypes.USHORT),
        ("Data3", wintypes.USHORT),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class POWERBROADCAST_SETTING(ctypes.Structure):
    _fields_ = [
        ("PowerSetting", GUID),
        ("DataLength", wintypes.DWORD),
        ("Data", ctypes.c_ubyte * 1),
    ]


# 显示器开关状态通知 GUID（覆盖 Modern Standby 与独立熄屏唤醒）
GUID_CONSOLE_DISPLAY_STATE = GUID(
    0x6FE69556, 0x704A, 0x47A0,
    (ctypes.c_ubyte * 8)(0x8F, 0x24, 0xC2, 0x8D, 0x93, 0x6F, 0xDA, 0x47),
)
GUID_MONITOR_POWER_ON = GUID(
    0x02731015, 0x4510, 0x4526,
    (ctypes.c_ubyte * 8)(0x99, 0xE6, 0xE5, 0xA1, 0x7E, 0xBD, 0x1A, 0xEA),
)


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("DeviceName", wintypes.WCHAR * 32),
        ("DeviceString", wintypes.WCHAR * 128),
        ("StateFlags", wintypes.DWORD),
        ("DeviceID", wintypes.WCHAR * 128),
        ("DeviceKey", wintypes.WCHAR * 128),
    ]


@dataclass(frozen=True)
class MonitorInfo:
    """单个物理显示器的硬件标识与工作区信息。"""
    device_name: str
    device_id: str
    model: str
    serial: str
    work_x: int
    work_y: int
    work_w: int
    work_h: int
    dpi: int = 96
    is_primary: bool = False
    hmonitor: int = 0


# ---------------------------------------------------------------------------
# 归一化坐标与显示器匹配纯函数（跨平台可测试）
# ---------------------------------------------------------------------------
def compute_relative_position(win_x: int, win_y: int, monitor: MonitorInfo) -> tuple[float, float]:
    """计算窗口左上角相对于所在显示器 WorkArea 的归一化比例。"""
    rel_x = (win_x - monitor.work_x) / max(1, monitor.work_w)
    rel_y = (win_y - monitor.work_y) / max(1, monitor.work_h)
    return round(rel_x, 6), round(rel_y, 6)


def find_matching_monitor(
    monitors: list[MonitorInfo],
    cfg: dict,
) -> tuple[Optional[MonitorInfo], bool]:
    """
    按硬件唯一标识优先匹配目标显示器：
    1. device_id（Win32 设备接口路径，包含硬件 PnP/UID）
    2. serial + model（序列号匹配，兼容接口重分配）
    3. 唯一 model 名称匹配
    4. device_name（如 \\\\.\\DISPLAY1，兜底）
    若均未找到（目标屏已断开），返回 (主显示器, False)。
    """
    if not monitors:
        return None, False

    target_id = (cfg.get("monitor_id") or "").strip()
    target_serial = (cfg.get("monitor_serial") or "").strip()
    target_model = (cfg.get("monitor_model") or "").strip()
    target_name = (cfg.get("monitor_name") or "").strip()

    if target_id:
        for mon in monitors:
            if mon.device_id == target_id:
                return mon, True

    if target_serial:
        for mon in monitors:
            if mon.serial == target_serial and (not target_model or mon.model == target_model):
                return mon, True

    if target_model:
        model_matches = [mon for mon in monitors if mon.model == target_model]
        if len(model_matches) == 1:
            return model_matches[0], True

    if target_name:
        for mon in monitors:
            if mon.device_name == target_name:
                return mon, True

    primary = next((mon for mon in monitors if mon.is_primary), monitors[0])
    return primary, False


def compute_restore_rect(
    monitor: MonitorInfo,
    rel_x: float,
    rel_y: float,
    logical_w: int,
    logical_h: int,
    matched_by_identity: bool,
) -> tuple[int, int, int, int]:
    """
    根据目标显示器的 WorkArea 与保存的归一化比例还原物理像素矩形 (x, y, w, h)。
    匹配到原显示器时保持原比例直接落位（不做跨屏边界钳制）；
    仅在目标显示器已断开、回退主屏时才钳制在主屏 WorkArea 内以保证可见。
    """
    dpi_scale = max(0.5, monitor.dpi / 96.0)
    phys_w = max(1, round(logical_w * dpi_scale))
    phys_h = max(1, round(logical_h * dpi_scale))

    target_x = round(monitor.work_x + rel_x * monitor.work_w)
    target_y = round(monitor.work_y + rel_y * monitor.work_h)

    if not matched_by_identity:
        max_x = max(monitor.work_x, monitor.work_x + monitor.work_w - phys_w)
        max_y = max(monitor.work_y, monitor.work_y + monitor.work_h - phys_h)
        target_x = max(monitor.work_x, min(target_x, max_x))
        target_y = max(monitor.work_y, min(target_y, max_y))
    else:
        # 即使匹配到原显示器，若坐标完全脱离该显示器可视范围（如异常配置），也安全钳制回工作区
        disjoint_x = target_x + phys_w <= monitor.work_x or target_x >= monitor.work_x + monitor.work_w
        disjoint_y = target_y + phys_h <= monitor.work_y or target_y >= monitor.work_y + monitor.work_h
        if disjoint_x or disjoint_y:
            max_x = max(monitor.work_x, monitor.work_x + monitor.work_w - phys_w)
            max_y = max(monitor.work_y, monitor.work_y + monitor.work_h - phys_h)
            target_x = max(monitor.work_x, min(target_x, max_x))
            target_y = max(monitor.work_y, min(target_y, max_y))

    return target_x, target_y, phys_w, phys_h


# ---------------------------------------------------------------------------
# 窗口贴边吸附与屏幕边界防越界校验
# ---------------------------------------------------------------------------
def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not intervals:
        return []
    sorted_iv = sorted(intervals)
    merged = [sorted_iv[0]]
    for start, end in sorted_iv[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _pick_reference_screen(rect: QRect, screen_rects: list[QRect]) -> QRect:
    best_area = -1
    best_screen = screen_rects[0]
    for sr in screen_rects:
        inter = rect.intersected(sr)
        if not inter.isEmpty():
            area = inter.width() * inter.height()
            if area > best_area:
                best_area = area
                best_screen = sr
    if best_area > 0:
        return best_screen

    center = rect.center()
    return min(
        screen_rects,
        key=lambda sr: (center.x() - sr.center().x()) ** 2 + (center.y() - sr.center().y()) ** 2,
    )


def _is_inside_union(rect: QRect, screen_rects: list[QRect]) -> bool:
    union_region = QRegion()
    for sr in screen_rects:
        union_region += sr
    return QRegion(rect).subtracted(union_region).isEmpty()


def clamp_rect_to_screens(rect: QRect, screen_rects: list[QRect]) -> QRect:
    """
    确保窗口矩形完全处于可用屏幕联合区域内（防止拖出所有屏幕边界，同时支持跨屏拖拽）。
    """
    if not screen_rects:
        return QRect(rect)

    if _is_inside_union(rect, screen_rects):
        return QRect(rect)

    ref = _pick_reference_screen(rect, screen_rects)
    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()

    if not any(rect.intersects(sr) for sr in screen_rects):
        x = max(ref.x(), min(x, ref.x() + max(0, ref.width() - w)))
        y = max(ref.y(), min(y, ref.y() + max(0, ref.height() - h)))
        return QRect(x, y, w, h)

    # 先按当前纵向重叠的屏幕合并水平可达范围
    h_screens = [
        sr for sr in screen_rects
        if max(y, sr.y()) < min(y + h, sr.y() + sr.height())
    ] or [ref]
    x_intervals = _merge_intervals([(sr.x(), sr.x() + sr.width()) for sr in h_screens])
    ref_cx = ref.center().x()
    x_min, x_max = next(
        ((a, b) for a, b in x_intervals if a <= ref_cx <= b),
        (ref.x(), ref.x() + ref.width()),
    )
    if x_max - x_min >= w:
        x = max(x_min, min(x, x_max - w))
    else:
        x = x_min

    # 再按更新后的水平覆盖范围，约束垂直边界避免探入异形屏空白死角
    v_screens = [
        sr for sr in screen_rects
        if max(x, sr.x()) < min(x + w, sr.x() + sr.width())
    ] or [ref]
    y_min = max(sr.y() for sr in v_screens)
    y_max = min(sr.y() + sr.height() for sr in v_screens)
    if y_max - y_min >= h:
        y = max(y_min, min(y, y_max - h))
    else:
        y = max(ref.y(), min(y, ref.y() + max(0, ref.height() - h)))

    candidate = QRect(x, y, w, h)
    if _is_inside_union(candidate, screen_rects):
        return candidate

    # 兜底回到主参考屏幕范围内
    x = max(ref.x(), min(x, ref.x() + max(0, ref.width() - w)))
    y = max(ref.y(), min(y, ref.y() + max(0, ref.height() - h)))
    return QRect(x, y, w, h)


def snap_and_clamp_rect(
    cand: QRect,
    work_rects: list[QRect],
    screen_rects: list[QRect],
    snap_px: int = SNAP_THRESHOLD_PX,
) -> QRect:
    """
    对拖拽中的窗口执行贴边吸附（对齐各屏幕 WorkArea 边缘）与防拖出屏幕边界校验。
    """
    x, y, w, h = cand.x(), cand.y(), cand.width(), cand.height()

    best_dx: Optional[int] = None
    best_dy: Optional[int] = None

    for wr in work_rects:
        wr_left = wr.x()
        wr_right = wr.x() + wr.width()
        wr_top = wr.y()
        wr_bottom = wr.y() + wr.height()

        if max(y, wr_top) < min(y + h, wr_bottom) + snap_px:
            for dx in (wr_left - x, (wr_right - w) - x):
                if abs(dx) <= snap_px and (best_dx is None or abs(dx) < abs(best_dx)):
                    best_dx = dx

        if max(x, wr_left) < min(x + w, wr_right) + snap_px:
            for dy in (wr_top - y, (wr_bottom - h) - y):
                if abs(dy) <= snap_px and (best_dy is None or abs(dy) < abs(best_dy)):
                    best_dy = dy

    if best_dx is not None:
        x += best_dx
    if best_dy is not None:
        y += best_dy

    return clamp_rect_to_screens(QRect(x, y, w, h), screen_rects)


def clamp_resize_rect(
    geom: QRect,
    edges: tuple[str, ...],
    screen_rects: list[QRect],
    min_w: int,
    min_h: int,
) -> QRect:
    """限制边缘拖拽缩放时不能将窗口边拖出所有屏幕边界之外。"""
    if not screen_rects or _is_inside_union(geom, screen_rects):
        return QRect(geom)

    ref = _pick_reference_screen(geom, screen_rects)
    res = QRect(geom)

    h_screens = [
        sr for sr in screen_rects
        if max(res.y(), sr.y()) < min(res.y() + res.height(), sr.y() + sr.height())
    ] or [ref]
    x_intervals = _merge_intervals([(sr.x(), sr.x() + sr.width()) for sr in h_screens])
    ref_cx = ref.center().x()
    x_min, x_max = next(
        ((a, b) for a, b in x_intervals if a <= ref_cx <= b),
        (ref.x(), ref.x() + ref.width()),
    )

    if "left" in edges and res.left() < x_min:
        res.setLeft(min(res.right() - min_w + 1, x_min))
    if "right" in edges and res.left() + res.width() > x_max:
        res.setWidth(max(min_w, x_max - res.left()))

    v_screens = [
        sr for sr in screen_rects
        if max(res.x(), sr.x()) < min(res.x() + res.width(), sr.x() + sr.width())
    ] or [ref]
    y_min = max(sr.y() for sr in v_screens)
    y_max = min(sr.y() + sr.height() for sr in v_screens)

    if "top" in edges and res.top() < y_min:
        res.setTop(min(res.bottom() - min_h + 1, y_min))
    if "bottom" in edges and res.top() + res.height() > y_max:
        res.setHeight(max(min_h, y_max - res.top()))

    return res


# ---------------------------------------------------------------------------
# Win32 原生 API 封装与 Qt 回退
# ---------------------------------------------------------------------------
def _get_win32_apis():
    user32 = ctypes.windll.user32
    try:
        shcore = ctypes.windll.shcore
    except Exception:
        shcore = None

    user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL

    user32.EnumDisplayDevicesW.argtypes = [
        wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DISPLAY_DEVICEW), wintypes.DWORD
    ]
    user32.EnumDisplayDevicesW.restype = wintypes.BOOL

    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HMONITOR

    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL

    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL

    if shcore is not None and hasattr(shcore, "GetDpiForMonitor"):
        shcore.GetDpiForMonitor.argtypes = [
            wintypes.HMONITOR, ctypes.c_int,
            ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT),
        ]
        shcore.GetDpiForMonitor.restype = ctypes.c_long

    return user32, shcore


def _query_win32_device_identity(user32, device_name: str) -> tuple[str, str]:
    """通过 EnumDisplayDevicesW 获取稳定硬件接口路径（DeviceID）与设备描述。"""
    fallback_id = ""
    fallback_str = ""
    idx = 0
    while idx < 8:
        dev = DISPLAY_DEVICEW()
        dev.cb = ctypes.sizeof(DISPLAY_DEVICEW)
        if not user32.EnumDisplayDevicesW(device_name, idx, ctypes.byref(dev), EDD_GET_DEVICE_INTERFACE_NAME):
            break
        dev_id = (dev.DeviceID or "").strip()
        dev_str = (dev.DeviceString or "").strip()
        if dev.StateFlags & DISPLAY_DEVICE_ACTIVE:
            return dev_id, dev_str
        if not fallback_id and dev_id:
            fallback_id = dev_id
            fallback_str = dev_str
        idx += 1
    return fallback_id, fallback_str


def enumerate_monitors() -> list[MonitorInfo]:
    """枚举当前系统所有活动显示器及其硬件标识与 WorkArea。"""
    screens_by_name = {s.name(): s for s in QGuiApplication.screens()}
    primary_screen = QGuiApplication.primaryScreen()

    if sys.platform != "win32":
        result = []
        for s in QGuiApplication.screens():
            avail = s.availableGeometry()
            result.append(MonitorInfo(
                device_name=s.name(),
                device_id=s.name(),
                model=(s.model() or "").strip(),
                serial=(s.serialNumber() or "").strip(),
                work_x=avail.x(),
                work_y=avail.y(),
                work_w=avail.width(),
                work_h=avail.height(),
                dpi=max(96, round(96 * s.devicePixelRatio())),
                is_primary=(s == primary_screen),
                hmonitor=0,
            ))
        return result

    user32, shcore = _get_win32_apis()
    monitors: list[MonitorInfo] = []
    MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
    )

    def _callback(hmonitor, _hdc, _lprc, _lparam):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if not user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            return True

        dev_name = (info.szDevice or "").strip()
        dev_id, dev_str = _query_win32_device_identity(user32, dev_name)
        qscreen = screens_by_name.get(dev_name)

        serial = (qscreen.serialNumber() or "").strip() if qscreen else ""
        model = ((qscreen.model() or "").strip() if qscreen else "") or dev_str

        dpi = 96
        if shcore is not None and hasattr(shcore, "GetDpiForMonitor"):
            dpi_x = wintypes.UINT()
            dpi_y = wintypes.UINT()
            if shcore.GetDpiForMonitor(hmonitor, MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) == 0:
                dpi = max(96, int(dpi_x.value))
        elif qscreen is not None:
            dpi = max(96, round(96 * qscreen.devicePixelRatio()))

        rc = info.rcWork
        monitors.append(MonitorInfo(
            device_name=dev_name,
            device_id=dev_id or dev_name,
            model=model,
            serial=serial,
            work_x=int(rc.left),
            work_y=int(rc.top),
            work_w=max(1, int(rc.right - rc.left)),
            work_h=max(1, int(rc.bottom - rc.top)),
            dpi=dpi,
            is_primary=bool(info.dwFlags & MONITORINFOF_PRIMARY),
            hmonitor=int(hmonitor),
        ))
        return True

    cb = MONITORENUMPROC(_callback)
    user32.EnumDisplayMonitors(None, None, cb, 0)
    return monitors


def get_window_physical_rect(widget) -> tuple[int, int, int, int]:
    """获取窗口在虚拟桌面中的原生矩形 (x, y, width, height)。"""
    if sys.platform == "win32":
        user32, _ = _get_win32_apis()
        rect = wintypes.RECT()
        hwnd = int(widget.winId())
        if hwnd and user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return (
                int(rect.left),
                int(rect.top),
                max(1, int(rect.right - rect.left)),
                max(1, int(rect.bottom - rect.top)),
            )
    g = widget.frameGeometry()
    return g.x(), g.y(), max(1, g.width()), max(1, g.height())


def get_monitor_for_window(widget, monitors: list[MonitorInfo]) -> Optional[MonitorInfo]:
    """获取窗口当前所在的物理显示器信息。"""
    if not monitors:
        return None

    if sys.platform == "win32":
        user32, _ = _get_win32_apis()
        hwnd = int(widget.winId())
        if hwnd:
            hmon = int(user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST))
            for mon in monitors:
                if mon.hmonitor == hmon:
                    return mon

    win_x, win_y, win_w, win_h = get_window_physical_rect(widget)
    cx = win_x + win_w / 2.0
    cy = win_y + win_h / 2.0
    for mon in monitors:
        if mon.work_x <= cx <= mon.work_x + mon.work_w and mon.work_y <= cy <= mon.work_y + mon.work_h:
            return mon

    # 按中心点最近距离兜底
    return min(
        monitors,
        key=lambda m: (cx - (m.work_x + m.work_w / 2.0)) ** 2 + (cy - (m.work_y + m.work_h / 2.0)) ** 2,
    )


def apply_native_window_bounds(widget, x: int, y: int, phys_w: int, phys_h: int) -> bool:
    """
    直接调用底层 Win32 SetWindowPos 设置窗口位置和物理尺寸，
    绕过 UI 框架内部的屏幕边界钳制与自动吸附。
    """
    if sys.platform == "win32":
        user32, _ = _get_win32_apis()
        hwnd = int(widget.winId())
        if hwnd:
            flags = SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER
            return bool(user32.SetWindowPos(hwnd, 0, int(x), int(y), int(phys_w), int(phys_h), flags))

    widget.setGeometry(int(x), int(y), max(1, int(phys_w)), max(1, int(phys_h)))
    return True


def register_power_notifications(hwnd: int) -> list[int]:
    """注册显示器开关与电源状态变更通知（Windows Modern Standby 支持）。"""
    if sys.platform != "win32" or not hwnd:
        return []
    handles: list[int] = []
    try:
        user32 = ctypes.windll.user32
        user32.RegisterPowerSettingNotification.argtypes = [
            wintypes.HWND, ctypes.POINTER(GUID), wintypes.DWORD
        ]
        user32.RegisterPowerSettingNotification.restype = wintypes.HANDLE
        for guid in (GUID_CONSOLE_DISPLAY_STATE, GUID_MONITOR_POWER_ON):
            handle = user32.RegisterPowerSettingNotification(
                wintypes.HWND(hwnd), ctypes.byref(guid), DEVICE_NOTIFY_WINDOW_HANDLE
            )
            if handle:
                handles.append(int(handle))
    except Exception:
        pass
    return handles


def unregister_power_notifications(handles: list[int]) -> None:
    """注销电源状态通知句柄。"""
    if sys.platform != "win32" or not handles:
        return
    try:
        user32 = ctypes.windll.user32
        user32.UnregisterPowerSettingNotification.argtypes = [wintypes.HANDLE]
        user32.UnregisterPowerSettingNotification.restype = wintypes.BOOL
        for handle in handles:
            if handle:
                user32.UnregisterPowerSettingNotification(wintypes.HANDLE(handle))
    except Exception:
        pass


def parse_native_display_event(event_type, message) -> Optional[str]:
    """
    解析 Win32 原生消息，返回语义事件:
    - 'suspend': 休眠或息屏，暂停坐标保存以防中间布局污染配置
    - 'layout_changed': 显示器拓扑/分辨率/工作区变化或唤醒，触发防抖延迟还原
    - 'dpi_changed': DPI 变化，若非用户主动拖拽则触发还原
    """
    if sys.platform != "win32":
        return None

    try:
        ev_name = bytes(event_type)
    except Exception:
        return None
    if ev_name not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
        return None

    try:
        msg = wintypes.MSG.from_address(int(message))
    except Exception:
        return None

    u_msg = int(msg.message)
    w_param = int(msg.wParam)
    l_param = int(msg.lParam)

    if u_msg == WM_DISPLAYCHANGE:
        return "layout_changed"
    if u_msg == WM_SETTINGCHANGE and w_param == SPI_SETWORKAREA:
        return "layout_changed"
    if u_msg == WM_DPICHANGED:
        return "dpi_changed"
    if u_msg == WM_POWERBROADCAST:
        if w_param == PBT_APMSUSPEND:
            return "suspend"
        if w_param in (PBT_APMRESUMEAUTOMATIC, PBT_APMRESUMESUSPEND):
            return "layout_changed"
        if w_param == PBT_POWERSETTINGCHANGE and l_param:
            try:
                setting = POWERBROADCAST_SETTING.from_address(l_param)
                if setting.DataLength >= 4:
                    state = ctypes.c_ulong.from_address(
                        l_param + POWERBROADCAST_SETTING.Data.offset
                    ).value
                    return "suspend" if state == 0 else "layout_changed"
            except Exception:
                return None
    return None
