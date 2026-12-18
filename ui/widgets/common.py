"""通用小组件。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ..theme import PALETTE


class Card(QFrame):
    """带边框和圆角的白色卡片容器。"""

    def __init__(self, parent: QWidget | None = None, padding: int = 18) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(padding, padding, padding, padding)
        self._layout.setSpacing(12)

    def body(self) -> QVBoxLayout:
        return self._layout

    def add(self, widget: QWidget) -> QWidget:
        self._layout.addWidget(widget)
        return widget


class PageHeader(QWidget):
    """页面标题区：大标题 + 说明文字 + 右侧操作区。"""

    def __init__(self, title: str, description: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(12)

        text_col = QVBoxLayout()
        text_col.setSpacing(3)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("PageTitle")
        text_col.addWidget(self.title_label)

        self.desc_label = QLabel(description)
        self.desc_label.setObjectName("PageDesc")
        self.desc_label.setWordWrap(True)
        text_col.addWidget(self.desc_label)

        row.addLayout(text_col)
        row.addStretch(1)

        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        row.addLayout(self.actions)

    def add_action(self, widget: QWidget) -> QWidget:
        self.actions.addWidget(widget)
        return widget

    def set_description(self, text: str) -> None:
        self.desc_label.setText(text)


class StatusPill(QLabel):
    """小徽标，用于展示状态（已安装 / 未安装 等）。"""

    def __init__(self, text: str = "", tone: str = "neutral", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_tone(tone)

    def set_tone(self, tone: str) -> None:
        tones = {
            "neutral": (PALETTE["track"], PALETTE["text_dim"]),
            "success": (PALETTE["primary_soft"], PALETTE["success"]),
            "warn": ("#3A2E14", PALETTE["warn"]),
            "danger": (PALETTE["danger_soft"], PALETTE["danger"]),
        }
        background, color = tones.get(tone, tones["neutral"])
        self.setStyleSheet(
            f"background: {background}; color: {color};"
            "border-radius: 9px; padding: 2px 9px; font-size: 11px; font-weight: 600;"
        )


def divider() -> QFrame:
    """一条水平分隔线。"""
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setStyleSheet(f"background: {PALETTE['border']}; max-height: 1px; border: none;")
    return line


def hline_spacer(height: int = 8) -> QWidget:
    spacer = QWidget()
    spacer.setFixedHeight(height)
    return spacer
