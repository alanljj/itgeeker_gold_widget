"""
ITGeeker Gold Widget - 主窗口 Widget
开发者: 技术奇客ITGeeker.net
网址: https://www.itgeeker.net
版本: v1.4.0.0
"""

import webbrowser

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QSizeGrip, QApplication, QMenu, QMessageBox
)
from PySide6.QtCore import (
    Qt, QTimer, QThread, Signal, QPoint, QRect, QEvent
)
from PySide6.QtGui import (
    QPainter, QColor, QAction, QPainterPath, QLinearGradient,
    QFontMetrics, QGuiApplication
)

from config import (
    APP_NAME,
    APP_VERSION,
    APP_EMOJI,
    APP_URL,
    APP_DEVELOPER,
    save_config,
    set_auto_start,
    resolve_font_size,
    resolve_font_weight,
    resolve_emphasized_font_weight,
)
from display_manager import (
    enumerate_monitors,
    compute_relative_position,
    find_matching_monitor,
    compute_restore_rect,
    clamp_rect_to_screens,
    snap_and_clamp_rect,
    clamp_resize_rect,
    get_window_physical_rect,
    get_monitor_for_window,
    apply_native_window_bounds,
    register_power_notifications,
    unregister_power_notifications,
    parse_native_display_event,
)
from gold_api import fetch_gold_price, GoldPriceData
from ui_style import (
    create_font,
    apply_app_font,
    apply_menu_style,
    build_messagebox_stylesheet,
)


# ---------------------------------------------------------------------------
# 后台数据拉取线程
# ---------------------------------------------------------------------------
class FetchThread(QThread):
    data_ready = Signal(object)  # GoldPriceData

    def __init__(self, currency: str = "CNY"):
        super().__init__()
        self.currency = currency

    def run(self):
        data = fetch_gold_price(self.currency)
        self.data_ready.emit(data)


# ---------------------------------------------------------------------------
# 主 Widget 窗口
# ---------------------------------------------------------------------------
class GoldWidget(QWidget):
    RESIZE_MARGIN = 7

    def __init__(self, cfg: dict, tray=None):
        super().__init__()
        self.cfg = cfg
        self.tray = tray
        self._drag_pos: QPoint | None = None
        self._resize_edges: tuple[str, ...] = ()
        self._resize_start_global = QPoint()
        self._resize_start_geom = QRect()
        self._gold_data: GoldPriceData | None = None
        self._fetch_thread: FetchThread | None = None
        self._change_color: str | None = None
        self._corner_radius: int = 14

        self._user_interacting: bool = False
        self._suppress_placement_save: bool = False
        self._initial_restore_done: bool = False
        self._registered_hwnd: int = 0
        self._power_notify_handles: list[int] = []
        self._pending_restore_rect: tuple[int, int, int, int] | None = None

        self._save_geom_timer = QTimer(self)
        self._save_geom_timer.setSingleShot(True)
        self._save_geom_timer.setInterval(200)
        self._save_geom_timer.timeout.connect(self._flush_saved_geometry)

        # 多屏拓扑/休眠唤醒延迟防抖恢复定时器（等待系统完成多屏布局后再还原）
        self._restore_timer = QTimer(self)
        self._restore_timer.setSingleShot(True)
        self._restore_timer.setInterval(800)
        self._restore_timer.timeout.connect(self._restore_window_placement)

        self._repin_timer = QTimer(self)
        self._repin_timer.setSingleShot(True)
        self._repin_timer.setInterval(60)
        self._repin_timer.timeout.connect(self._repin_restored_bounds)

        self._settle_timer = QTimer(self)
        self._settle_timer.setSingleShot(True)
        self._settle_timer.setInterval(300)
        self._settle_timer.timeout.connect(self._end_restore_suppression)

        self._setup_window()
        self._setup_ui()
        self._connect_screen_signals()
        self._apply_responsive_styles()
        self._setup_timer()
        self._fetch_price()   # 启动时立即拉取一次

    # ------------------------------------------------------------------
    # 窗口基础设置
    # ------------------------------------------------------------------
    def _setup_window(self):
        self.setWindowTitle(APP_NAME)
        flags = Qt.FramelessWindowHint
        if self.cfg.get("always_on_top"):
            flags |= Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_Hover, True)
        self.setMouseTracking(True)

        # 恢复上次窗口大小（若已记录相对坐标与硬件标识，暂屏蔽初始移动保存，待 showEvent 用原生 API 精准落位）
        x = int(self.cfg.get("window_x", 100))
        y = int(self.cfg.get("window_y", 100))
        w = max(180, int(self.cfg.get("window_width", 320)))
        h = max(110, int(self.cfg.get("window_height", 180)))
        self.setMinimumSize(180, 110)
        if self._has_saved_relative_placement():
            self._suppress_placement_save = True
            self.setGeometry(x, y, w, h)
        else:
            safe_geom = clamp_rect_to_screens(QRect(x, y, w, h), self._get_qt_screen_rects())
            self.setGeometry(safe_geom)

    def _has_saved_relative_placement(self) -> bool:
        return (
            self.cfg.get("window_rel_x") is not None
            and self.cfg.get("window_rel_y") is not None
            and any(
                bool((self.cfg.get(k) or "").strip())
                for k in ("monitor_id", "monitor_serial", "monitor_model", "monitor_name")
            )
        )

    def _connect_screen_signals(self):
        app = QGuiApplication.instance()
        if app is None:
            return
        app.screenAdded.connect(self._on_screen_added)
        app.screenRemoved.connect(self._on_display_topology_changed)
        app.primaryScreenChanged.connect(self._on_display_topology_changed)
        for screen in QGuiApplication.screens():
            self._bind_screen_geometry_signals(screen)

    def _bind_screen_geometry_signals(self, screen):
        if screen is None:
            return
        screen.availableGeometryChanged.connect(self._on_display_topology_changed)
        screen.geometryChanged.connect(self._on_display_topology_changed)

    def _on_screen_added(self, screen):
        self._bind_screen_geometry_signals(screen)
        self._on_display_topology_changed()

    # ------------------------------------------------------------------
    # UI 布局
    # ------------------------------------------------------------------
    def _setup_ui(self):
        self._main_layout = QVBoxLayout(self)
        self._main_layout.setContentsMargins(14, 10, 14, 8)
        self._main_layout.setSpacing(2)

        # --- 标题行：Emoji + 软件名（左）+ 版本号小字（右）---
        self._title_row = QHBoxLayout()
        self.lbl_icon = QLabel(APP_EMOJI)
        self.lbl_title = QLabel(APP_NAME)
        self.lbl_version = QLabel(APP_VERSION)
        self.lbl_version.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self._title_row.addWidget(self.lbl_icon)
        self._title_row.addWidget(self.lbl_title)
        self._title_row.addStretch()
        self._title_row.addWidget(self.lbl_version)
        self._main_layout.addLayout(self._title_row)

        self._main_layout.addStretch(1)

        # --- 价格行 ---
        self.lbl_price = QLabel("-- --")
        self.lbl_price.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self._main_layout.addWidget(self.lbl_price)

        # --- 涨跌行 + 货币切换按钮 ---
        self._change_row = QHBoxLayout()
        self._change_row.setSpacing(4)
        self.lbl_change = QLabel("--")
        self.lbl_change_pct = QLabel("(--%)")

        # 货币切换按钮（右侧，小胶囊样式）
        self.btn_currency = QPushButton()
        self._update_currency_btn_text()
        self.btn_currency.setCursor(Qt.PointingHandCursor)
        self.btn_currency.clicked.connect(self._toggle_currency)

        self._change_row.addWidget(self.lbl_change)
        self._change_row.addWidget(self.lbl_change_pct)
        self._change_row.addStretch()
        self._change_row.addWidget(self.btn_currency)
        self._main_layout.addLayout(self._change_row)

        # --- 详细行（开/高/低）---
        self._detail_row = QHBoxLayout()
        self._detail_row.setSpacing(8)
        self.lbl_open = QLabel("开: --")
        self.lbl_high = QLabel("高: --")
        self.lbl_low = QLabel("低: --")
        for lbl in (self.lbl_open, self.lbl_high, self.lbl_low):
            self._detail_row.addWidget(lbl)
        self._detail_row.addStretch()
        self._main_layout.addLayout(self._detail_row)

        self._main_layout.addStretch(1)

        # --- 底部行（时间 左 | 数据来源 右 | SizeGrip）---
        self._bottom_row = QHBoxLayout()
        self._bottom_row.setSpacing(4)
        self._bottom_row.setContentsMargins(0, 0, 0, 0)

        self.lbl_time = QLabel("")
        self._bottom_row.addWidget(self.lbl_time)
        self._bottom_row.addStretch()

        self.lbl_source = QLabel("")
        self.lbl_source.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._bottom_row.addWidget(self.lbl_source)

        # 右下角 SizeGrip
        self.size_grip = QSizeGrip(self)
        self.size_grip.setStyleSheet("background: transparent;")
        self._bottom_row.addWidget(self.size_grip, 0, Qt.AlignBottom | Qt.AlignRight)
        self._main_layout.addLayout(self._bottom_row)

        # 非交互文本标签对鼠标事件透明，便于边缘拖拽缩放与全局拖动
        for lbl in (
            self.lbl_icon, self.lbl_title, self.lbl_version,
            self.lbl_price, self.lbl_change, self.lbl_change_pct,
            self.lbl_open, self.lbl_high, self.lbl_low,
            self.lbl_time, self.lbl_source,
        ):
            lbl.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            lbl.setAttribute(Qt.WA_TranslucentBackground, True)

    def _update_currency_btn_text(self):
        cur = self.cfg.get("currency", "CNY")
        if cur == "CNY":
            self.btn_currency.setText("$ USD")
        else:
            self.btn_currency.setText("¥ CNY")

    def _apply_currency_btn_style(self, font_px: int = 10, weight: int = 700, btn_w: int = 54, btn_h: int = 22):
        cur = self.cfg.get("currency", "CNY")
        accent = "#f5a623" if cur == "CNY" else "#52c8ff"
        radius = max(7, btn_h // 2)
        self.btn_currency.setFixedSize(btn_w, btn_h)
        self.btn_currency.setFont(create_font(font_px, weight))
        self.btn_currency.setStyleSheet(f"""
            QPushButton {{
                background: rgba(255,255,255,0.10);
                color: {accent};
                border: 1px solid {accent};
                border-radius: {radius}px;
                font-size: {font_px}px;
                font-weight: {weight};
                padding: 0 {max(4, round(btn_h * 0.25))}px;
            }}
            QPushButton:hover {{
                background: rgba(255,255,255,0.20);
            }}
            QPushButton:pressed {{
                background: rgba(255,255,255,0.08);
            }}
        """)

    def _toggle_currency(self):
        cur = self.cfg.get("currency", "CNY")
        self.cfg["currency"] = "USD" if cur == "CNY" else "CNY"
        save_config(self.cfg)
        self._update_currency_btn_text()
        self._apply_responsive_styles()
        self._fetch_price()

    @staticmethod
    def _rgba_css(color_hex: str, alpha: int) -> str:
        c = QColor(color_hex)
        if not c.isValid():
            c = QColor("#ffffff")
        return f"rgba({c.red()}, {c.green()}, {c.blue()}, {max(0, min(255, alpha))})"

    def _apply_label_style(
        self,
        lbl: QLabel,
        size: int,
        weight: int,
        color_hex: str | None = None,
        alpha: int = 255,
    ):
        color = color_hex or self.cfg.get("text_color", "#ffffff")
        rgba = self._rgba_css(color, alpha)
        lbl.setFont(create_font(size, weight))
        lbl.setStyleSheet(
            f"color: {rgba}; font-size: {size}px; font-weight: {weight}; "
            f"background: transparent;"
        )

    @staticmethod
    def _reference_size_for_font(font_size: int) -> tuple[float, float]:
        factor = max(1.0, font_size / 16.0)
        return 320.0 * factor, 180.0 * factor

    def _compute_metrics(self, effective_fs: float) -> dict:
        ratio = effective_fs / 14.0
        btn_h = max(16, round(22 * ratio))
        return {
            "icon_px": max(9, round(18 * ratio)),
            "title_px": max(7, round(11 * ratio)),
            "version_px": max(6, round(8.5 * ratio)),
            "price_px": max(11, round(24 * ratio)),
            "change_px": max(8, round(16 * ratio)),
            "detail_px": max(7, round(13 * ratio)),
            "time_px": max(6, round(9.5 * ratio)),
            "source_px": max(6, round(10 * ratio)),
            "btn_font_px": max(7, round(10 * ratio)),
            "btn_w": max(38, round(54 * ratio)),
            "btn_h": btn_h,
            "margin_h": max(8, round(14 * ratio)),
            "margin_top": max(5, round(10 * ratio)),
            "margin_bottom": max(4, round(8 * ratio)),
            "spacing": max(1, round(2 * ratio)),
            "change_spacing": max(3, round(4 * ratio)),
            "detail_spacing": max(4, round(8 * ratio)),
            "grip_size": max(10, round(14 * ratio)),
        }

    def _apply_responsive_styles(self):
        """根据配置字体大小、字重与当前窗口尺寸自适应更新所有内容样式与布局间距。"""
        cfg_fs = resolve_font_size(self.cfg)
        base_weight = resolve_font_weight(self.cfg.get("font_weight", "normal"))
        bold_weight = resolve_emphasized_font_weight(self.cfg.get("font_weight", "normal"))

        ref_w, ref_h = self._reference_size_for_font(cfg_fs)
        win_scale = min(self.width() / ref_w, self.height() / ref_h)
        effective_fs = max(6.0, cfg_fs * win_scale)

        metrics = self._compute_metrics(effective_fs)
        avail_w = max(80, self.width() - 2 * metrics["margin_h"])

        # 基于实际文本宽度做安全防溢出微调
        price_sample = self.lbl_price.text() if self.lbl_price.text() != "-- --" else "$ 5000.00  美元/盎司"
        price_w = QFontMetrics(create_font(metrics["price_px"], bold_weight)).horizontalAdvance(price_sample)

        detail_text = "  ".join(lbl.text() for lbl in (self.lbl_open, self.lbl_high, self.lbl_low))
        detail_w = (
            QFontMetrics(create_font(metrics["detail_px"], base_weight)).horizontalAdvance(detail_text)
            + 2 * metrics["detail_spacing"]
        )

        change_w = (
            QFontMetrics(create_font(metrics["change_px"], bold_weight)).horizontalAdvance(self.lbl_change.text())
            + QFontMetrics(create_font(metrics["change_px"], base_weight)).horizontalAdvance(self.lbl_change_pct.text())
            + metrics["btn_w"]
            + 2 * metrics["change_spacing"]
        )

        title_w = (
            QFontMetrics(create_font(metrics["icon_px"], base_weight)).horizontalAdvance(self.lbl_icon.text())
            + QFontMetrics(create_font(metrics["title_px"], bold_weight)).horizontalAdvance(self.lbl_title.text())
            + QFontMetrics(create_font(metrics["version_px"], base_weight)).horizontalAdvance(self.lbl_version.text())
            + 16
        )

        max_row_w = max(price_w, detail_w, change_w, title_w, 1)
        if max_row_w > avail_w:
            fit_ratio = max(0.5, avail_w / max_row_w)
            effective_fs = max(6.0, effective_fs * fit_ratio)
            metrics = self._compute_metrics(effective_fs)

        # 应用边距与间距
        self._main_layout.setContentsMargins(
            metrics["margin_h"],
            metrics["margin_top"],
            metrics["margin_h"],
            metrics["margin_bottom"],
        )
        self._main_layout.setSpacing(metrics["spacing"])
        self._change_row.setSpacing(metrics["change_spacing"])
        self._detail_row.setSpacing(metrics["detail_spacing"])
        self._bottom_row.setSpacing(metrics["change_spacing"])
        self.size_grip.setFixedSize(metrics["grip_size"], metrics["grip_size"])
        self._corner_radius = max(8, round(14 * min(self.width() / 320.0, self.height() / 180.0)))

        # 应用各文本样式
        self._apply_label_style(self.lbl_icon, metrics["icon_px"], base_weight)
        self._apply_label_style(self.lbl_title, metrics["title_px"], bold_weight, alpha=180)
        self._apply_label_style(self.lbl_version, metrics["version_px"], base_weight, alpha=110)
        self._apply_label_style(self.lbl_price, metrics["price_px"], bold_weight)

        change_color = self._change_color or self.cfg.get("text_color", "#ffffff")
        self._apply_label_style(self.lbl_change, metrics["change_px"], bold_weight, color_hex=change_color)
        self._apply_label_style(self.lbl_change_pct, metrics["change_px"], base_weight, color_hex=change_color)

        for lbl in (self.lbl_open, self.lbl_high, self.lbl_low):
            self._apply_label_style(lbl, metrics["detail_px"], base_weight, alpha=170)

        self._apply_label_style(self.lbl_time, metrics["time_px"], base_weight, alpha=130)
        self._apply_label_style(self.lbl_source, metrics["source_px"], base_weight, alpha=120)

        self._apply_currency_btn_style(
            font_px=metrics["btn_font_px"],
            weight=bold_weight,
            btn_w=metrics["btn_w"],
            btn_h=metrics["btn_h"],
        )

    # ------------------------------------------------------------------
    # 定时器
    # ------------------------------------------------------------------
    def _setup_timer(self):
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._fetch_price)
        interval_sec = self.cfg.get("refresh_interval", 60)
        self._timer.start(interval_sec * 1000)

    def _restart_timer(self):
        self._timer.stop()
        interval_sec = self.cfg.get("refresh_interval", 60)
        self._timer.start(interval_sec * 1000)

    # ------------------------------------------------------------------
    # 数据拉取
    # ------------------------------------------------------------------
    def _fetch_price(self):
        if self._fetch_thread and self._fetch_thread.isRunning():
            return
        self.lbl_source.setText("刷新中…")
        currency = self.cfg.get("currency", "CNY")
        self._fetch_thread = FetchThread(currency)
        self._fetch_thread.data_ready.connect(self._on_data_ready)
        self._fetch_thread.start()

    def _on_data_ready(self, data: GoldPriceData):
        self._gold_data = data
        self._update_ui(data)

    # ------------------------------------------------------------------
    # 更新 UI 显示
    # ------------------------------------------------------------------
    def _update_ui(self, data: GoldPriceData):
        if data.error:
            self._change_color = None
            self.lbl_price.setText("获取失败")
            self.lbl_change.setText(data.error)
            self.lbl_change_pct.setText("")
            self.lbl_source.setText("--")
            self._apply_responsive_styles()
            return

        # 价格
        if data.currency == "CNY":
            price_str = f"¥ {data.price:.2f}"
        else:
            price_str = f"$ {data.price:.2f}"
        unit_str = data.unit

        self.lbl_price.setText(f"{price_str}  {unit_str}")

        # 涨跌颜色
        up = data.is_up
        self._change_color = "#ff4d4f" if up else "#52c41a"
        arrow = "▲" if up else "▼"
        sign = "+" if up else ""

        change_val = (
            f"{arrow} {sign}{data.change:.3f}"
            if data.currency == "CNY"
            else f"{arrow} {sign}{data.change:.2f}"
        )
        pct_val = f"({sign}{data.change_pct:.2f}%)"

        self.lbl_change.setText(change_val)
        self.lbl_change_pct.setText(pct_val)

        # 开高低
        if data.open_price:
            self.lbl_open.setText(f"开: {data.open_price:.2f}")
        if data.high:
            self.lbl_high.setText(f"高: {data.high:.2f}")
        if data.low:
            self.lbl_low.setText(f"低: {data.low:.2f}")

        # 时间和来源
        self.lbl_time.setText(data.timestamp.strftime("%H:%M:%S"))
        self.lbl_source.setText(data.source)

        self._apply_responsive_styles()

        # 更新系统托盘提示
        if self.tray:
            self.tray.setToolTip(
                f"{APP_EMOJI} {APP_NAME}\n"
                f"版本: {APP_VERSION}\n"
                f"黄金: {price_str} {unit_str}\n"
                f"涨跌: {change_val} {pct_val}\n"
                f"更新: {data.timestamp.strftime('%H:%M:%S')}"
            )

    # ------------------------------------------------------------------
    # 绘制背景
    # ------------------------------------------------------------------
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        bg_color = QColor(self.cfg.get("bg_color", "#1a1a2e"))
        bg_color.setAlpha(self.cfg.get("bg_opacity", 220))

        radius = self._corner_radius
        path = QPainterPath()
        path.addRoundedRect(0.5, 0.5, max(1, self.width() - 1), max(1, self.height() - 1), radius, radius)

        painter.fillPath(path, bg_color)

        # 微妙的顶部高光渐变
        grad = QLinearGradient(0, 0, 0, min(40, self.height()))
        grad.setColorAt(0, QColor(255, 255, 255, 18))
        grad.setColorAt(1, QColor(255, 255, 255, 0))
        painter.fillPath(path, grad)

        # 边框
        border_color = QColor(255, 255, 255, 30)
        painter.setPen(border_color)
        painter.drawPath(path)

    # ------------------------------------------------------------------
    # 鼠标拖拽移动与边缘缩放
    # ------------------------------------------------------------------
    def _hit_test_edges(self, pos: QPoint) -> tuple[str, ...]:
        m = self.RESIZE_MARGIN
        w = self.width()
        h = self.height()
        edges = []
        if pos.x() <= m:
            edges.append("left")
        elif pos.x() >= w - m:
            edges.append("right")
        if pos.y() <= m:
            edges.append("top")
        elif pos.y() >= h - m:
            edges.append("bottom")
        return tuple(edges)

    @staticmethod
    def _cursor_for_edges(edges: tuple[str, ...]) -> Qt.CursorShape | None:
        edge_set = set(edges)
        if not edge_set:
            return None
        if edge_set in ({"left", "top"}, {"right", "bottom"}):
            return Qt.SizeFDiagCursor
        if edge_set in ({"right", "top"}, {"left", "bottom"}):
            return Qt.SizeBDiagCursor
        if edge_set <= {"left", "right"}:
            return Qt.SizeHorCursor
        return Qt.SizeVerCursor

    def _update_hover_cursor(self, pos: QPoint):
        if self.btn_currency.geometry().contains(pos):
            self.unsetCursor()
            return
        edges = self._hit_test_edges(pos)
        cursor = self._cursor_for_edges(edges)
        if cursor is not None:
            self.setCursor(cursor)
        else:
            self.unsetCursor()

    def event(self, ev):
        ev_type = ev.type()
        if ev_type == QEvent.HoverMove:
            if not self._resize_edges and self._drag_pos is None:
                self._update_hover_cursor(ev.position().toPoint())
        elif ev_type == QEvent.HoverLeave:
            if not self._resize_edges and self._drag_pos is None:
                self.unsetCursor()
        return super().event(ev)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._user_interacting = True
            edges = self._hit_test_edges(event.position().toPoint())
            if edges:
                self._resize_edges = edges
                self._resize_start_global = event.globalPosition().toPoint()
                self._resize_start_geom = self.geometry()
                event.accept()
                return
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    @staticmethod
    def _get_qt_screen_rects() -> list[QRect]:
        return [s.geometry() for s in QGuiApplication.screens()]

    @staticmethod
    def _get_qt_work_rects() -> list[QRect]:
        return [s.availableGeometry() for s in QGuiApplication.screens()]

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            if self._resize_edges:
                delta = event.globalPosition().toPoint() - self._resize_start_global
                geom = QRect(self._resize_start_geom)
                min_w = self.minimumWidth()
                min_h = self.minimumHeight()
                if "left" in self._resize_edges:
                    geom.setLeft(min(geom.right() - min_w + 1, geom.left() + delta.x()))
                if "right" in self._resize_edges:
                    geom.setWidth(max(min_w, geom.width() + delta.x()))
                if "top" in self._resize_edges:
                    geom.setTop(min(geom.bottom() - min_h + 1, geom.top() + delta.y()))
                if "bottom" in self._resize_edges:
                    geom.setHeight(max(min_h, geom.height() + delta.y()))
                geom = clamp_resize_rect(
                    geom, self._resize_edges, self._get_qt_screen_rects(), min_w, min_h
                )
                self.setGeometry(geom)
                event.accept()
                return
            if self._drag_pos is not None:
                cand_pos = event.globalPosition().toPoint() - self._drag_pos
                snapped = snap_and_clamp_rect(
                    QRect(cand_pos.x(), cand_pos.y(), self.width(), self.height()),
                    self._get_qt_work_rects(),
                    self._get_qt_screen_rects(),
                )
                self.move(snapped.topLeft())
                event.accept()
                return
        self._update_hover_cursor(event.position().toPoint())

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        self._resize_edges = ()
        self._user_interacting = False
        self._update_hover_cursor(event.position().toPoint())
        self._save_geometry(immediate=True, force_placement=True)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive_styles()
        self._save_geometry()

    def moveEvent(self, event):
        super().moveEvent(event)
        self._save_geometry()

    def showEvent(self, event):
        super().showEvent(event)
        self._ensure_power_notifications()
        if not self._initial_restore_done:
            self._initial_restore_done = True
            if self._has_saved_relative_placement():
                self._restore_window_placement()
            else:
                self._save_geometry(immediate=True, force_placement=True)

    def closeEvent(self, event):
        if self._power_notify_handles:
            unregister_power_notifications(self._power_notify_handles)
            self._power_notify_handles = []
            self._registered_hwnd = 0
        super().closeEvent(event)

    def nativeEvent(self, eventType, message):
        action = parse_native_display_event(eventType, message)
        if action == "suspend":
            self._on_system_suspend()
        elif action == "layout_changed":
            self._on_display_topology_changed()
        elif action == "dpi_changed" and not self._user_interacting:
            self._on_display_topology_changed()
        return super().nativeEvent(eventType, message)

    def _ensure_power_notifications(self):
        try:
            hwnd = int(self.winId())
        except Exception:
            return
        if hwnd and hwnd != self._registered_hwnd:
            if self._power_notify_handles:
                unregister_power_notifications(self._power_notify_handles)
            self._power_notify_handles = register_power_notifications(hwnd)
            self._registered_hwnd = hwnd

    def _on_system_suspend(self):
        self._suppress_placement_save = True
        self._save_geom_timer.stop()
        self._settle_timer.stop()

    def _on_display_topology_changed(self, *args):
        if not self._initial_restore_done:
            return
        self._suppress_placement_save = True
        self._save_geom_timer.stop()
        self._settle_timer.stop()
        self._restore_timer.start()

    def _restore_window_placement(self):
        if not self._has_saved_relative_placement():
            self._suppress_placement_save = False
            return

        monitors = enumerate_monitors()
        target_mon, matched = find_matching_monitor(monitors, self.cfg)
        if target_mon is None:
            self._suppress_placement_save = False
            return

        try:
            rel_x = float(self.cfg["window_rel_x"])
            rel_y = float(self.cfg["window_rel_y"])
        except (TypeError, ValueError):
            self._suppress_placement_save = False
            return

        logical_w = max(180, int(self.cfg.get("window_width", 320)))
        logical_h = max(110, int(self.cfg.get("window_height", 180)))
        tx, ty, pw, ph = compute_restore_rect(
            target_mon, rel_x, rel_y, logical_w, logical_h, matched
        )

        self._suppress_placement_save = True
        self._pending_restore_rect = (tx, ty, pw, ph)
        apply_native_window_bounds(self, tx, ty, pw, ph)
        self._repin_timer.start()
        self._settle_timer.start()

    def _repin_restored_bounds(self):
        if self._pending_restore_rect is None:
            return
        tx, ty, pw, ph = self._pending_restore_rect
        cur_x, cur_y, cur_w, cur_h = get_window_physical_rect(self)
        if (cur_x, cur_y, cur_w, cur_h) != (tx, ty, pw, ph):
            apply_native_window_bounds(self, tx, ty, pw, ph)
        self._apply_responsive_styles()

    def _end_restore_suppression(self):
        self._pending_restore_rect = None
        self._suppress_placement_save = False
        self._apply_responsive_styles()

    def _capture_placement_to_cfg(self):
        self.cfg["window_width"] = self.width()
        self.cfg["window_height"] = self.height()

        monitors = enumerate_monitors()
        mon = get_monitor_for_window(self, monitors)
        win_x, win_y, _, _ = get_window_physical_rect(self)
        self.cfg["window_x"] = win_x
        self.cfg["window_y"] = win_y

        if mon is not None:
            rel_x, rel_y = compute_relative_position(win_x, win_y, mon)
            self.cfg["monitor_id"] = mon.device_id
            self.cfg["monitor_name"] = mon.device_name
            self.cfg["monitor_serial"] = mon.serial
            self.cfg["monitor_model"] = mon.model
            self.cfg["window_rel_x"] = rel_x
            self.cfg["window_rel_y"] = rel_y

    def _save_geometry(self, immediate: bool = False, force_placement: bool = False):
        if self._suppress_placement_save and not force_placement:
            return
        self._capture_placement_to_cfg()
        if immediate:
            self._save_geom_timer.stop()
            save_config(self.cfg)
        else:
            self._save_geom_timer.start()

    def _flush_saved_geometry(self):
        if self._suppress_placement_save:
            return
        save_config(self.cfg)

    # ------------------------------------------------------------------
    # 右键菜单
    # ------------------------------------------------------------------
    def contextMenuEvent(self, event):
        self._show_context_menu(event.globalPos())

    def _show_context_menu(self, pos: QPoint):
        menu = QMenu(self)
        apply_menu_style(menu, self.cfg)

        act_refresh = QAction("🔄 立即刷新", menu)
        act_refresh.triggered.connect(self._fetch_price)
        menu.addAction(act_refresh)

        menu.addSeparator()

        # 置顶菜单：文本随状态动态变化
        is_on_top = self.cfg.get("always_on_top", False)
        act_top = QAction("🔓 取消置顶" if is_on_top else "📌 窗口置顶", menu)
        act_top.setCheckable(True)
        act_top.setChecked(is_on_top)
        act_top.triggered.connect(self._toggle_always_on_top)
        menu.addAction(act_top)

        act_settings = QAction("⚙️ 设置", menu)
        act_settings.triggered.connect(self._open_settings)
        menu.addAction(act_settings)

        menu.addSeparator()

        act_url = QAction("🌐 访问官网", menu)
        act_url.triggered.connect(lambda: webbrowser.open(APP_URL))
        menu.addAction(act_url)

        act_about = QAction(f"ℹ️ 关于  {APP_VERSION}", menu)
        act_about.triggered.connect(self._show_about)
        menu.addAction(act_about)

        menu.addSeparator()

        act_quit = QAction("❌ 退出", menu)
        act_quit.triggered.connect(QApplication.quit)
        menu.addAction(act_quit)

        menu.exec(pos)

    # ------------------------------------------------------------------
    # 菜单动作
    # ------------------------------------------------------------------
    def _toggle_always_on_top(self, checked: bool):
        self.cfg["always_on_top"] = checked
        flags = Qt.FramelessWindowHint
        if checked:
            flags |= Qt.WindowStaysOnTopHint
        # 先隐藏再设置标志，避免 setWindowFlags 失效；期间保持坐标不被重建过程覆盖
        prev_suppress = self._suppress_placement_save
        self._suppress_placement_save = True
        self.hide()
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.show()
        if self._has_saved_relative_placement():
            self._restore_window_placement()
        else:
            self._suppress_placement_save = prev_suppress
        save_config(self.cfg)
        if self.tray:
            self.tray.apply_config(self.cfg)

    def _open_settings(self):
        from settings_dialog import SettingsDialog
        old_font_size = resolve_font_size(self.cfg)
        dlg = SettingsDialog(self.cfg, parent=self)
        if dlg.exec():
            new_cfg = dlg.get_config()
            self.cfg.update(new_cfg)
            save_config(self.cfg)
            self._apply_config(old_font_size=old_font_size)

    def _apply_config(self, old_font_size: int | None = None):
        """配置变更后重新应用"""
        # 同步全局应用字体（保证所有弹窗、菜单、原生控件一致）
        apply_app_font(self.cfg)

        # 更新置顶（仅在状态变化时重建窗口标志，避免无谓闪烁）
        want_top = bool(self.cfg.get("always_on_top", False))
        has_top = bool(self.windowFlags() & Qt.WindowStaysOnTopHint)
        rebuilt_flags = want_top != has_top
        if rebuilt_flags:
            self._suppress_placement_save = True
            flags = Qt.FramelessWindowHint
            if want_top:
                flags |= Qt.WindowStaysOnTopHint
            self.hide()
            self.setWindowFlags(flags)
            self.setAttribute(Qt.WA_TranslucentBackground, True)

        # 若字体大小增大且当前窗口小于新字号所需基准尺寸，自动扩展窗口以防裁切
        new_font_size = resolve_font_size(self.cfg)
        ref_w, ref_h = self._reference_size_for_font(new_font_size)
        if old_font_size is not None and new_font_size != old_font_size:
            target_w = max(self.width(), round(ref_w)) if new_font_size > old_font_size else self.width()
            target_h = max(self.height(), round(ref_h)) if new_font_size > old_font_size else self.height()
            if target_w != self.width() or target_h != self.height():
                screen = self.screen() or QApplication.primaryScreen()
                if screen is not None:
                    avail = screen.availableGeometry()
                    target_w = min(target_w, avail.width())
                    target_h = min(target_h, avail.height())
                clamped = clamp_rect_to_screens(
                    QRect(self.x(), self.y(), target_w, target_h),
                    self._get_qt_screen_rects(),
                )
                self.setGeometry(clamped)
                self._save_geometry(immediate=True, force_placement=True)

        # 更新货币按钮、全局响应样式与托盘样式
        self._update_currency_btn_text()
        self._apply_responsive_styles()
        if self.tray:
            self.tray.apply_config(self.cfg)

        # 更新自启动设置
        auto_start = self.cfg.get("auto_start", False)
        set_auto_start(auto_start)

        # 重启定时器
        self._restart_timer()
        self.show()
        if rebuilt_flags:
            if self._has_saved_relative_placement():
                self._restore_window_placement()
            else:
                self._suppress_placement_save = False
        self.update()
        save_config(self.cfg)

        # 立即刷新数据
        self._fetch_price()

    def _show_about(self):
        box = QMessageBox(self)
        box.setWindowTitle(f"关于 {APP_NAME}")
        box.setTextFormat(Qt.RichText)
        box.setText(
            f"<b>{APP_EMOJI} {APP_NAME}</b><br>"
            f"版本: {APP_VERSION}<br>"
            f"开发者: {APP_DEVELOPER}<br>"
            f"<a style='color:#ffd700;' href='{APP_URL}'>{APP_URL}</a>"
        )
        box.setIcon(QMessageBox.Information)
        box.setFont(create_font(resolve_font_size(self.cfg), resolve_font_weight(self.cfg.get("font_weight", "normal"))))
        box.setStyleSheet(build_messagebox_stylesheet(self.cfg))
        box.exec()
