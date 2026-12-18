"""左下角轮播小贴士：模仿 Minecraft 启动器底部的滚动提示。

经典 MC 启动器底部有一条会定时更换的小提示（"Did you know? ..."），
既填充空白又顺手教玩家一个技巧。这里做成同样的东西：
    - 每 6 秒自动换一条
    - 点击可立即看下一一条
    - 内容既有游戏技巧，也有本启动器的功能提示（整合包、托盘等）
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLabel, QWidget

from ..theme import PALETTE

DEFAULT_TIPS = [
    "按住 Shift 点击物品，可在背包与箱子之间快速转移",
    "F3 显示调试信息，F3 + B 显示生物碰撞箱",
    "火把能阻止怪物在附近生成，下矿别忘了带",
    "村民用绿宝石兑换附魔书，试试和图书馆管理员交易",
    "整合包会作为独立实例安装，不会污染其他版本的 Mod",
    "开启版本隔离后，每个版本的存档与配置互不干扰",
    "关闭窗口会缩到托盘，点托盘图标随时回来",
    "下载中心可以一键导入 .mrpack 整合包",
    "内存分配过大反而会卡顿，设置里按物理内存合理调整",
    "游戏崩溃时，日志窗口会自动高亮报错并给出诊断建议",
]


class TipTicker(QLabel):
    """定时轮播、可点击切换的小贴士标签。"""

    def __init__(
        self,
        tips: list[str] | None = None,
        interval_ms: int = 6000,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._tips = list(tips) if tips else list(DEFAULT_TIPS)
        self._index = 0
        self.setObjectName("TipTicker")
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("点击看下一贴士")

        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.next_tip)
        if self._tips:
            self._timer.start()

        self._render()

    def _render(self) -> None:
        if not self._tips:
            self.setText("")
            return
        tip = self._tips[self._index % len(self._tips)]
        self.setText(
            f'&nbsp;&nbsp;<span style="color:{PALETTE["primary"]};font-weight:600;">小贴士</span>'
            f'&nbsp; {tip}'
        )

    def next_tip(self) -> None:
        if not self._tips:
            return
        self._index = (self._index + 1) % len(self._tips)
        self._render()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt 接口
        self.next_tip()
        super().mousePressEvent(event)
