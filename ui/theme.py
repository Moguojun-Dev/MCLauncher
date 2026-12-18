"""界面主题与样式表。

深色科技风：近黑背景 + 荧光草绿点缀，像深夜的启动器控制台。
颜色集中在 PALETTE，样式表里不写死浅色常量，方便整体换肤。
"""

from __future__ import annotations

PALETTE = {
    "primary": "#7CFF4F",          # 荧光草绿：MC 绿灯管
    "primary_hover": "#9BFF73",
    "primary_pressed": "#5FD430",
    "primary_soft": "#1C2B19",     # 深绿底：选中态背景
    "bg": "#0E1114",               # 近黑主背景
    "panel": "#171C21",            # 卡片
    "sidebar": "#12171B",          # 侧栏比卡片再暗一档
    "border": "#2A3239",
    "border_hover": "#3D4952",
    "text": "#E6ECEF",
    "text_dim": "#9AA6AE",
    "text_faint": "#66727A",
    "danger": "#FF6B6B",
    "danger_hover": "#FF8A8A",
    "danger_soft": "#2A1A1A",
    "danger_border": "#5A2E2E",
    "warn": "#FFC447",
    "success": "#7CFF4F",
    "hover": "#212A30",
    "selected": "#1C2B19",
    "disabled_bg": "#151A1E",
    "disabled_border": "#222A30",
    "track": "#232C33",            # 进度条 / 表头槽
    "indicator": "#3C484F",        # 复选框未选中描边
    "scroll": "#3A454D",
    "scroll_hover": "#4E5B64",
    "on_primary": "#0B1308",       # 荧光绿按钮上的深色字
}

FONT_FAMILY = '"Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Segoe UI", sans-serif'
MONO_FAMILY = '"Cascadia Mono", "Consolas", "Menlo", monospace'


def stylesheet() -> str:
    p = PALETTE
    return f"""
* {{
    font-family: {FONT_FAMILY};
    font-size: 13px;
    color: {p['text']};
}}

QWidget {{
    background: {p['bg']};
}}

/* 文字标签不该有自己的底色：否则放在卡片上会显示成一条灰带 */
QLabel {{
    background: transparent;
}}

QMainWindow, QDialog {{
    background: {p['bg']};
}}

/* ---------- 侧边导航 ---------- */
#Sidebar {{
    background: {p['sidebar']};
    border-right: 1px solid {p['border']};
}}

#AppTitle {{
    font-size: 16px;
    font-weight: 600;
    color: {p['primary']};
    padding: 0px;
}}

#AppSubtitle {{
    font-size: 11px;
    color: {p['text_faint']};
}}

#NavButton {{
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 10px 14px;
    text-align: left;
    font-size: 14px;
    color: {p['text_dim']};
}}

#NavButton:hover {{
    background: {p['hover']};
    color: {p['text']};
}}

#NavButton:checked {{
    background: {p['selected']};
    color: {p['primary']};
    font-weight: 600;
}}

#NavSection {{
    font-size: 11px;
    color: {p['text_faint']};
    padding: 12px 8px 4px 10px;
    letter-spacing: 1px;
}}

#AccountChip {{
    background: {p['track']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 8px 10px;
    text-align: left;
    color: {p['text']};
    font-size: 12px;
}}

#AccountChip:hover {{
    border-color: {p['primary']};
    background: {p['hover']};
}}

/* ---------- 首页 ---------- */
#HeroValue {{
    font-size: 30px;
    font-weight: 700;
    color: {p['text']};
}}

#HeroMeta {{
    font-size: 12px;
    color: {p['text_dim']};
}}

#StatValue {{
    font-size: 22px;
    font-weight: 700;
    color: {p['text']};
}}

#StatLabel {{
    font-size: 12px;
    color: {p['text_faint']};
}}

QPushButton#BigLaunch {{
    background: {p['primary']};
    border: 1px solid {p['primary']};
    color: {p['on_primary']};
    font-weight: 700;
    font-size: 17px;
    border-radius: 10px;
    padding: 14px 30px;
}}

QPushButton#BigLaunch:hover {{
    background: {p['primary_hover']};
    border-color: {p['primary_hover']};
}}

QPushButton#BigLaunch:pressed {{
    background: {p['primary_pressed']};
}}

QPushButton#BigLaunch:disabled {{
    background: {p['primary_soft']};
    border-color: {p['primary_soft']};
    color: {p['text_faint']};
}}

/* ---------- 卡片 ---------- */
#Card {{
    background: {p['panel']};
    border: 1px solid {p['border']};
    border-radius: 10px;
}}

#PageTitle {{
    font-size: 19px;
    font-weight: 600;
    color: {p['text']};
}}

#PageDesc {{
    font-size: 12px;
    color: {p['text_faint']};
}}

#SectionTitle {{
    font-size: 14px;
    font-weight: 600;
    color: {p['text']};
}}

#Hint {{
    color: {p['text_faint']};
    font-size: 12px;
}}

#TipTicker {{
    color: {p['text_dim']};
    font-size: 12px;
    background: transparent;
}}
#TipTicker:hover {{
    color: {p['text']};
}}

#Mono {{
    font-family: {MONO_FAMILY};
    font-size: 12px;
}}

/* ---------- 按钮 ---------- */
QPushButton {{
    background: {p['panel']};
    border: 1px solid {p['border']};
    border-radius: 7px;
    padding: 7px 16px;
    color: {p['text']};
}}

QPushButton:hover {{
    background: {p['hover']};
    border-color: {p['border_hover']};
}}

QPushButton:pressed {{
    background: {p['hover']};
}}

QPushButton:disabled {{
    color: {p['text_faint']};
    background: {p['disabled_bg']};
    border-color: {p['disabled_border']};
}}

QPushButton#Primary {{
    background: {p['primary']};
    border: 1px solid {p['primary']};
    color: {p['on_primary']};
    font-weight: 600;
    padding: 8px 22px;
}}

QPushButton#Primary:hover {{
    background: {p['primary_hover']};
    border-color: {p['primary_hover']};
}}

QPushButton#Primary:pressed {{
    background: {p['primary_pressed']};
}}

QPushButton#Primary:disabled {{
    background: {p['primary_soft']};
    border-color: {p['primary_soft']};
    color: {p['text_faint']};
}}

QPushButton#Danger {{
    color: {p['danger']};
    border-color: {p['danger_border']};
}}

QPushButton#Danger:hover {{
    background: {p['danger_soft']};
    border-color: {p['danger_hover']};
}}

QPushButton#Link {{
    border: none;
    background: transparent;
    color: {p['primary']};
    padding: 4px 6px;
    text-decoration: underline;
}}

QPushButton#Link:hover {{
    color: {p['primary_hover']};
    background: transparent;
}}

/* ---------- 输入控件 ---------- */
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit {{
    background: {p['disabled_bg']};
    border: 1px solid {p['border']};
    border-radius: 7px;
    padding: 6px 10px;
    selection-background-color: {p['primary']};
    selection-color: {p['on_primary']};
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus {{
    border-color: {p['primary']};
}}

QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{
    background: {p['disabled_bg']};
    color: {p['text_faint']};
}}

QComboBox::drop-down {{
    border: none;
    width: 22px;
}}

QComboBox QAbstractItemView {{
    background: {p['panel']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    selection-background-color: {p['selected']};
    selection-color: {p['primary']};
    outline: none;
    padding: 4px;
}}

QSpinBox::up-button, QSpinBox::down-button {{
    width: 18px;
    border: none;
    background: transparent;
}}

/* ---------- 列表 ---------- */
QListWidget, QTreeWidget, QTableWidget {{
    background: {p['panel']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    outline: none;
    padding: 4px;
}}

QListWidget::item {{
    padding: 9px 10px;
    border-radius: 6px;
    color: {p['text']};
}}

QListWidget::item:hover {{
    background: {p['hover']};
}}

QListWidget::item:selected {{
    background: {p['selected']};
    color: {p['primary']};
}}

QHeaderView::section {{
    background: {p['track']};
    border: none;
    border-bottom: 1px solid {p['border']};
    padding: 7px 10px;
    color: {p['text_dim']};
    font-weight: 600;
}}

QTableWidget::item, QTreeWidget::item {{
    padding: 5px;
}}

/* ---------- 进度条 ---------- */
QProgressBar {{
    background: {p['track']};
    border: none;
    border-radius: 5px;
    height: 9px;
    text-align: center;
    color: transparent;
}}

QProgressBar::chunk {{
    background: {p['primary']};
    border-radius: 5px;
}}

/* ---------- 其他 ---------- */
QCheckBox, QRadioButton {{
    spacing: 7px;
    color: {p['text']};
}}

QCheckBox::indicator, QRadioButton::indicator {{
    width: 15px;
    height: 15px;
    border: 1px solid {p['indicator']};
    border-radius: 4px;
    background: {p['panel']};
}}

QCheckBox::indicator:checked {{
    background: {p['primary']};
    border-color: {p['primary']};
    image: none;
}}

QRadioButton::indicator {{
    border-radius: 8px;
}}

QGroupBox {{
    border: 1px solid {p['border']};
    border-radius: 9px;
    margin-top: 14px;
    padding: 14px 12px 12px 12px;
    background: {p['panel']};
    font-weight: 600;
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 5px;
    color: {p['text_dim']};
}}

QTabWidget::pane {{
    border: 1px solid {p['border']};
    border-radius: 9px;
    background: {p['panel']};
    top: -1px;
}}

QTabBar::tab {{
    background: transparent;
    border: none;
    padding: 8px 16px;
    margin-right: 3px;
    border-radius: 7px;
    color: {p['text_dim']};
}}

QTabBar::tab:selected {{
    background: {p['selected']};
    color: {p['primary']};
    font-weight: 600;
}}

QTabBar::tab:hover:!selected {{
    background: {p['hover']};
}}

QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {p['scroll']};
    border-radius: 5px;
    min-height: 30px;
}}

QScrollBar::handle:vertical:hover {{
    background: {p['scroll_hover']};
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}

QScrollBar::handle:horizontal {{
    background: {p['scroll']};
    border-radius: 5px;
    min-width: 30px;
}}

QScrollBar::add-line, QScrollBar::sub-line {{
    height: 0px;
    width: 0px;
}}

QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}

QSplitter::handle {{
    background: {p['border']};
}}

QToolTip {{
    background: {p['panel']};
    color: {p['text']};
    border: 1px solid {p['border']};
    border-radius: 5px;
    padding: 5px 8px;
}}
"""
