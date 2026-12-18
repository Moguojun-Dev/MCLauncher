"""运行日志面板 —— 带级别着色、过滤与崩溃前兆预警的控制台。

设计动机（毕设答辩场景）：评委看黑白日志没感觉；但看到
「红色异常行 + 顶部预警横幅 + 一键定位」的瞬间，就能理解
「崩溃前兆一眼看到」这句话的分量。

日志级别解析规则：
  - Minecraft（log4j 控制台格式）：
      [10:18:15] [Render thread/INFO]: ...
      [10:18:15] [main/ERROR] [mixin/]: ...
    级别取第二个方括号里 `/` 之后的部分。
  - 启动器自身日志：`[启动器] ...` 前缀，视为 INFO。
  - 匹配不上的行（异常堆栈 `at xxx`、`Caused by:` 等）跟随上一行的
    级别 —— 堆栈行本身不带级别标记，但几乎总跟在 ERROR 后面。
"""

from __future__ import annotations

import re
from collections import deque
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.diagnose import diagnose_line

from ..theme import MONO_FAMILY, PALETTE

# 崩溃前兆特征：命中任意一条就点亮预警横幅。
# 按严重度排序，第一条命中的决定横幅文案。
_CRASH_PATTERNS: tuple[tuple[str, str], ...] = (
    ("Crash report saved to", "游戏已生成崩溃报告"),
    ("The game crashed", "游戏崩溃了"),
    ("Failed to start", "启动失败"),
    ("java.lang.OutOfMemoryError", "内存不足（考虑调大最大内存）"),
    ("Exception in thread", "线程抛出了未捕获异常"),
)

# 这些行虽不含级别标记，但属于错误上下文（堆栈等）
_ERROR_CONTEXT_RE = re.compile(r"^\s*(at [\w$.]+|Caused by:|\.\.\. \d+ more)")


def _parse_level(line: str) -> tuple[str, str | None]:
    """返回 (级别, 崩溃报告路径或 None)。

    级别为 "ERROR" / "WARN" / "INFO" / "STACK"（堆栈行）之一。
    """
    if line.startswith("[启动器]"):
        return "INFO", None

    # [时间] [线程/级别]…：log4j 控制台格式
    match = re.match(r"^\[[^\]]*\]\s*\[[^\]/]+/(\w+)", line)
    if match:
        token = match.group(1).upper()
        if "ERROR" in token or "FATAL" in token:
            return "ERROR", None
        if "WARN" in token:
            return "WARN", None
        return "INFO", None

    if _ERROR_CONTEXT_RE.match(line):
        return "STACK", None

    return "INFO", None


def _find_crash_report(line: str) -> str | None:
    """从日志行里抠出崩溃报告路径（如果有）。"""
    if "crash report saved to" not in line.lower():
        return None
    # 常见形态：Crash report saved to: C:\path\to\crash-2026....txt
    after = line.split(":", 1)[-1].strip() if ":" in line else ""
    return after or None


_LEVEL_COLORS = {
    "ERROR": "#FF6B6B",
    "WARN": "#FFC447",
    "INFO": "#9AA6AE",
    "STACK": "#C98A8A",
}


class LogPanel(QWidget):
    """展示游戏标准输出与启动器自身日志。"""

    MAX_LINES = 6000
    open_path_requested = Signal(str)  # 请求用资源管理器打开某个目录/文件

    def __init__(self, title: str = "运行日志", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # (纯文本, 级别) —— 供过滤切换后重建视图
        self._entries: deque[tuple[str, str]] = deque(maxlen=self.MAX_LINES)
        self._error_count = 0
        self._first_error_block: int | None = None
        self._crash_report_path: str | None = None
        # 崩溃诊断：(结论, 建议)，命中第一条后不再覆盖
        self._diagnosis: tuple[str, str] | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # ---- 崩溃预警横幅（默认隐藏）--------------------------------
        self.crash_banner = QLabel()
        self.crash_banner.setVisible(False)
        self.crash_banner.setWordWrap(True)
        self.crash_banner.setStyleSheet(
            "background: #2A1A1A; border: 1px solid #5A2E2E; border-radius: 8px;"
            "padding: 10px 12px; color: #FF8A8A; font-weight: 600;"
        )
        layout.addWidget(self.crash_banner)

        # ---- 标题行 ---------------------------------------------------
        head = QHBoxLayout()
        head.setSpacing(8)
        label = QLabel(title)
        label.setObjectName("SectionTitle")
        head.addWidget(label)
        head.addStretch(1)

        self.filter_combo = QComboBox()
        self.filter_combo.addItems(["全部", "仅警告与错误"])
        self.filter_combo.setToolTip("只看警告与错误，快速定位问题")
        head.addWidget(self.filter_combo)

        self.open_logs_button = QPushButton("日志目录")
        self.open_logs_button.setObjectName("Link")
        self.open_logs_button.setToolTip("打开游戏日志所在目录（latest.log 在这里）")
        self.open_logs_button.clicked.connect(self._open_logs_dir)
        head.addWidget(self.open_logs_button)

        self.locate_button = QPushButton("定位首个错误")
        self.locate_button.setObjectName("Link")
        self.locate_button.setToolTip("跳到日志里第一条错误行")
        self.locate_button.setVisible(False)
        self.locate_button.clicked.connect(self._locate_first_error)
        head.addWidget(self.locate_button)

        self.clear_button = QPushButton("清空")
        self.clear_button.setObjectName("Link")
        self.clear_button.clicked.connect(self.clear)
        head.addWidget(self.clear_button)
        layout.addLayout(head)

        # ---- 日志视图 ---------------------------------------------------
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(self.MAX_LINES)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFont(MONO_FAMILY)
        font.setPointSizeF(9.0)
        self.view.setFont(font)
        self.view.setStyleSheet(
            f"background: {PALETTE['disabled_bg']}; border: 1px solid {PALETTE['border']};"
            f"border-radius: 8px; padding: 8px; color: {PALETTE['text']};"
        )
        layout.addWidget(self.view, 1)

        self.auto_scroll = True
        # 用户往上翻时暂停自动滚动，翻回底部再恢复 —— 否则根本没法看历史
        bar = self.view.verticalScrollBar()
        bar.valueChanged.connect(
            lambda v: setattr(self, "auto_scroll", v >= bar.maximum() - 4)
        )
        self.filter_combo.currentIndexChanged.connect(lambda _: self._rebuild())

    # ------------------------------------------------------------------
    # 追加日志
    # ------------------------------------------------------------------
    def append(self, text: str) -> None:
        for line in text.splitlines() or [text]:
            self._append_line(line)

    def append_lines(self, lines: list[str]) -> None:
        for line in lines:
            self._append_line(line)

    def _append_line(self, line: str) -> None:
        level, _ = _parse_level(line)
        if level == "INFO" and _ERROR_CONTEXT_RE.match(line):
            level = "STACK"

        self._entries.append((line, level))

        if level == "ERROR":
            self._error_count += 1
            if self._first_error_block is None:
                self._first_error_block = self.view.blockCount()
            self.locate_button.setVisible(True)
            self._update_banner()

        crash_path = _find_crash_report(line)
        if crash_path:
            self._crash_report_path = crash_path
            self._update_banner()

        if self._diagnosis is None:
            found = diagnose_line(line)
            if found is not None:
                self._diagnosis = found
                self._update_banner()

        if self._passes_filter(level):
            self._render_line(line, level)
            if self.auto_scroll:
                bar = self.view.verticalScrollBar()
                bar.setValue(bar.maximum())

    def _passes_filter(self, level: str) -> bool:
        if self.filter_combo.currentIndex() == 0:
            return True
        return level in ("ERROR", "WARN", "STACK")

    def _render_line(self, line: str, level: str) -> None:
        color = _LEVEL_COLORS.get(level, "#2A2F35")
        weight = "bold" if level == "ERROR" else "normal"
        escaped = (
            line.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        self.view.appendHtml(
            f'<span style="color:{color}; font-weight:{weight};">{escaped}</span>'
        )

    def _rebuild(self) -> None:
        """切换过滤器后按条件重建整个视图。"""
        self.view.clear()
        for line, level in self._entries:
            if self._passes_filter(level):
                self._render_line(line, level)
        if self.auto_scroll:
            bar = self.view.verticalScrollBar()
            bar.setValue(bar.maximum())

    # ------------------------------------------------------------------
    # 崩溃预警
    # ------------------------------------------------------------------
    def _update_banner(self) -> None:
        if self._crash_report_path:
            text = f"崩溃预警：游戏已生成崩溃报告 —— {self._crash_report_path}"
            action = (
                '　<a href="#open_crash" style="color:#FF8A8A;">打开所在目录</a>'
            )
        elif self._error_count:
            text = f"警告：检测到 {self._error_count} 条错误输出 —— 可能是崩溃前兆"
            action = ""
        else:
            return
        if self._diagnosis:
            conclusion, advice = self._diagnosis
            text += (
                '<br><span style="font-weight:normal; color:#FFC4C4;">'
                f"诊断：{conclusion} —— {advice}</span>"
            )
        self.crash_banner.setTextFormat(Qt.TextFormat.RichText)
        self.crash_banner.setText(text + action)
        self.crash_banner.setVisible(True)

    def _open_logs_dir(self) -> None:
        if self._crash_report_path:
            self.open_path_requested.emit(str(Path(self._crash_report_path).parent))
            return
        self.open_path_requested.emit("")

    def _locate_first_error(self) -> None:
        """跳到第一条错误行。

        实现说明：错误行在 entries 里的序号就是「过滤=全部」时的块号；
        因此先切回「全部」再定位，避免过滤状态下块号错位。
        """
        if self._first_error_block is None:
            return
        if self.filter_combo.currentIndex() != 0:
            self.filter_combo.blockSignals(True)
            self.filter_combo.setCurrentIndex(0)
            self.filter_combo.blockSignals(False)
            self._rebuild()
        block = self.view.document().findBlockByNumber(self._first_error_block)
        if block.isValid():
            cursor = self.view.textCursor()
            cursor.setPosition(block.position())
            self.view.setTextCursor(cursor)
            self.view.centerCursor()

    # ------------------------------------------------------------------
    def clear(self) -> None:
        self._entries.clear()
        self._error_count = 0
        self._first_error_block = None
        self._crash_report_path = None
        self._diagnosis = None
        self.crash_banner.setVisible(False)
        self.locate_button.setVisible(False)
        self.view.clear()
