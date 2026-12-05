"""
ITGeeker Gold Widget - 共享字体与弹窗/菜单样式工具
"""

from PySide6.QtWidgets import QApplication, QMenu
from PySide6.QtGui import QFont

from config import (
    resolve_font_size,
    resolve_font_weight,
    resolve_emphasized_font_weight,
)

APP_FONT_FAMILY = "Microsoft YaHei UI"


def create_font(size_px: int, weight: int = 400) -> QFont:
    """创建统一字族、像素大小与字重的 QFont。"""
    font = QFont()
    font.setFamily(APP_FONT_FAMILY)
    font.setPixelSize(max(6, int(size_px)))
    font.setWeight(QFont.Weight(max(100, min(900, int(weight)))))
    return font


def apply_app_font(cfg: dict) -> QFont:
    """将配置中的字体大小和粗细同步到 QApplication 全局字体。"""
    size_px = resolve_font_size(cfg)
    weight = resolve_font_weight(cfg.get("font_weight", "normal"))
    font = create_font(size_px, weight)
    app = QApplication.instance()
    if app is not None:
        app.setFont(font)
    return font


def build_menu_stylesheet(cfg: dict) -> str:
    """生成右键菜单统一样式表（保证主窗口与托盘菜单字体大小与粗细一致）。"""
    bg = cfg.get("bg_color", "#1a1a2e")
    text = cfg.get("text_color", "#ffffff")
    font_size = resolve_font_size(cfg)
    font_weight = resolve_font_weight(cfg.get("font_weight", "normal"))
    v_pad = max(4, round(font_size * 0.4))
    h_pad = max(12, round(font_size * 1.3))
    return f"""
        QMenu {{
            background-color: {bg};
            color: {text};
            border: 1px solid rgba(255,255,255,0.15);
            border-radius: 8px;
            padding: 4px;
            font-size: {font_size}px;
            font-weight: {font_weight};
        }}
        QMenu::item {{
            padding: {v_pad}px {h_pad}px;
            border-radius: 5px;
            font-size: {font_size}px;
            font-weight: {font_weight};
        }}
        QMenu::item:selected {{
            background-color: rgba(255,255,255,0.12);
        }}
        QMenu::separator {{
            height: 1px;
            background: rgba(255,255,255,0.1);
            margin: 3px 8px;
        }}
    """


def apply_menu_style(menu: QMenu, cfg: dict) -> None:
    """将字体与样式表同步应用到 QMenu。"""
    size_px = resolve_font_size(cfg)
    weight = resolve_font_weight(cfg.get("font_weight", "normal"))
    menu.setFont(create_font(size_px, weight))
    menu.setStyleSheet(build_menu_stylesheet(cfg))


def build_messagebox_stylesheet(cfg: dict) -> str:
    """生成与全局配置字体一致的深色弹窗样式表。"""
    font_size = resolve_font_size(cfg)
    font_weight = resolve_font_weight(cfg.get("font_weight", "normal"))
    bold_weight = resolve_emphasized_font_weight(cfg.get("font_weight", "normal"))
    return f"""
        QMessageBox {{
            background-color: #1a1a2e;
            color: #ffffff;
            font-size: {font_size}px;
            font-weight: {font_weight};
        }}
        QMessageBox QLabel {{
            color: #ffffff;
            background: transparent;
            font-size: {font_size}px;
            font-weight: {font_weight};
        }}
        QMessageBox QPushButton {{
            background: rgba(255,255,255,0.1);
            color: #ffffff;
            border: 1px solid rgba(255,255,255,0.2);
            border-radius: 6px;
            padding: 6px 18px;
            font-size: {font_size}px;
            font-weight: {bold_weight};
        }}
        QMessageBox QPushButton:hover {{
            background: rgba(255,255,255,0.2);
        }}
        QMessageBox QPushButton:pressed {{
            background: rgba(255,255,255,0.05);
        }}
    """
