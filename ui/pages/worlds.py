"""存档管理页面：世界列表 + 档案详情。

数据来自 core.saves，同时兼容旧版（≤1.21.x）与新版（26.x）两种布局，
并能发现版本隔离（versions/<版本>/saves）与官方启动器目录下的存档。
"""

from __future__ import annotations

import subprocess
import sys

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QIcon, QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QSizePolicy,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.saves import SaveInfo, candidate_saves_roots, item_label, scan_saves

from ..context import AppContext
from ..theme import PALETTE
from ..widgets import Card, PageHeader, StatusPill
from ..widgets.common import divider


def _fmt_mb(n: int) -> str:
    return f"{n / 1024**2:.1f} MB"


def _section_title(text: str) -> QLabel:
    """卡片内的小节标题。"""
    lbl = QLabel(text)
    lbl.setStyleSheet(
        f"font-size: 12px; font-weight: 700; color: {PALETTE['text_dim']};"
        "letter-spacing: 0.5px;"
    )
    return lbl


def _stat_cell(label: str, value: str, color: str | None = None) -> QFrame:
    """一个小信息格：上面灰色小字标签，下面加粗数值。"""
    cell = QFrame()
    cell.setStyleSheet(
        f"background: {PALETTE['bg']}; border-radius: 8px;"
    )
    lay = QVBoxLayout(cell)
    lay.setContentsMargins(12, 9, 12, 9)
    lay.setSpacing(2)
    lbl = QLabel(label)
    lbl.setStyleSheet(f"color: {PALETTE['text_faint']}; font-size: 11px; border: none;")
    val = QLabel(value)
    val.setStyleSheet(
        f"font-size: 13px; font-weight: 600; border: none;"
        f"color: {color or PALETTE['text']};"
    )
    val.setWordWrap(True)
    # 关键：让数值不参与"最小宽度"竞争，否则长种子/长装备名会把卡片撑破
    val.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    lay.addWidget(lbl)
    lay.addWidget(val)
    return cell


class WorldsPage(QWidget):
    """左侧世界列表 + 右侧档案详情。"""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.saves: list[SaveInfo] = []
        self._source_labels: list[str] = []

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(28, 24, 28, 20)
        root_layout.setSpacing(16)

        self.header = PageHeader(
            "存档管理",
            "查看每个世界的种子、时长、进度与玩家状态 —— 兼容旧版与 26.x 新布局",
        )
        refresh_btn = QPushButton("⟳  刷新")
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.clicked.connect(self.refresh)
        self.header.add_action(refresh_btn)
        open_btn = QPushButton("打开存档目录")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.clicked.connect(self._open_saves_dir)
        self.header.add_action(open_btn)
        root_layout.addWidget(self.header)

        body = QHBoxLayout()
        body.setSpacing(16)

        # ---- 左：世界列表 -------------------------------------------
        list_card = Card(padding=12)
        self.list_widget = QListWidget()
        self.list_widget.setIconSize(QSize(48, 48))
        self.list_widget.setFixedWidth(340)
        self.list_widget.setStyleSheet(
            "QListWidget { background: transparent; border: none; }"
            "QListWidget::item { border-radius: 8px; padding: 8px; margin: 2px; }"
            f"QListWidget::item:selected {{ background: {PALETTE['selected']}; }}"
        )
        self.list_widget.currentRowChanged.connect(self._on_select)
        list_card.add(self.list_widget)
        body.addWidget(list_card)

        # ---- 右：详情 ------------------------------------------------
        self.detail_scroll = QScrollArea()
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        # 内容只做纵向滚动；横向溢出说明布局出了问题，不该靠滚动条掩盖
        self.detail_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.detail_host = QWidget()
        self.detail_layout = QVBoxLayout(self.detail_host)
        self.detail_layout.setContentsMargins(0, 0, 8, 0)
        self.detail_layout.setSpacing(14)
        self.detail_scroll.setWidget(self.detail_host)
        body.addWidget(self.detail_scroll, 1)

        root_layout.addLayout(body, 1)

        # 游戏目录在设置页被改掉后，存档列表要自己跟上
        self.ctx.config_changed.connect(self.refresh)

        self.refresh()

    # ------------------------------------------------------------------
    def refresh(self) -> None:
        """重新扫描所有候选 saves 目录。"""
        pairs: list[tuple[SaveInfo, str]] = []
        for label, saves_dir in candidate_saves_roots(self.ctx.paths.root):
            for found in scan_saves(saves_dir):
                pairs.append((found, label))

        # 最近玩过的排在最前面 —— 玩家最想看的永远是"我上次那个世界"
        pairs.sort(
            key=lambda pair: pair[0].last_played.timestamp() if pair[0].last_played else 0.0,
            reverse=True,
        )
        self.saves = [p[0] for p in pairs]
        self._source_labels = [p[1] for p in pairs]

        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        self.list_widget.blockSignals(False)

        for index, save in enumerate(self.saves):
            item = QListWidgetItem()
            icon_path = f"{save.path}/icon.png"
            icon = QIcon(icon_path)
            if not icon.isNull():
                item.setIcon(icon)

            last = save.last_played.strftime("%m-%d %H:%M") if save.last_played else "未知"
            item.setText(
                f"{save.name}\n{save.version_name or '?'} · "
                f"{_fmt_mb(save.size_bytes)} · {last}"
            )
            # 双行文字 + 48px 图标，不给高度就会被压成一行
            item.setSizeHint(QSize(300, 62))
            item.setData(Qt.ItemDataRole.UserRole, index)
            self.list_widget.addItem(item)

        if self.saves:
            self.list_widget.setCurrentRow(0)
        else:
            self._show_empty()

    # ------------------------------------------------------------------
    def _show_empty(self) -> None:
        self._clear_detail()
        card = Card()
        card.add(QLabel("这个游戏目录下还没有找到存档。\n"
                        "进游戏创建一个世界，或点「刷新」重新扫描。"))
        self.detail_layout.addWidget(card)
        self.detail_layout.addStretch(1)

    def _clear_detail(self) -> None:
        while self.detail_layout.count():
            item = self.detail_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _on_select(self, row: int) -> None:
        if not (0 <= row < len(self.saves)):
            return
        self._render_detail(self.saves[row], row)

    # ------------------------------------------------------------------
    def _render_detail(self, s: SaveInfo, index: int | None = None) -> None:
        self._clear_detail()

        # ---- 标题卡 ---------------------------------------------------
        head = Card()
        head_lay = head.body()
        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        name = QLabel(s.name)
        name.setStyleSheet(f"font-size: 17px; font-weight: 600; color: {PALETTE['text']};")
        title_row.addWidget(name)
        title_row.addStretch(1)
        title_row.addWidget(StatusPill(s.game_type_label, "success" if not s.allow_commands else "warn"))
        head_lay.addLayout(title_row)

        sub = QLabel(
            f"{'新版 26.x' if s.layout == 'modern' else '旧版'}布局 · "
            f"版本 {s.version_name or '?'} (DataVersion {s.data_version}) · "
            f"体积 {_fmt_mb(s.size_bytes)}"
        )
        sub.setStyleSheet(f"color: {PALETTE['text_dim']};")
        sub.setWordWrap(True)
        head_lay.addWidget(sub)
        source = ""
        if index is not None and 0 <= index < len(self._source_labels):
            source = self._source_labels[index]
        if source:
            loc = QLabel(f"来源：{source}")
            loc.setStyleSheet(f"color: {PALETTE['text_faint']}; font-size: 11px;")
            head_lay.addWidget(loc)
        self.detail_layout.addWidget(head)

        # ---- 世界信息 -------------------------------------------------
        world_card = Card()
        world_card.body().addWidget(_section_title("世界信息"))
        world_card.body().addWidget(divider())
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)

        seed = str(s.seed) if s.seed is not None else "未知"
        last = s.last_played.strftime("%Y-%m-%d %H:%M") if s.last_played else "未知"
        pos = (f"{s.player_pos[0]}, {s.player_pos[1]}, {s.player_pos[2]}"
               if s.player_pos else "未知")

        cells = [
            _stat_cell("世界种子", seed, PALETTE["blue"] if "blue" in PALETTE else None),
            _stat_cell("最后游玩", last),
            _stat_cell("难度", s.difficulty or "未知"),
            _stat_cell("进度完成", f"{s.advancements_done} 项"),
            _stat_cell("世界内天数", f"第 {s.in_game_days:.1f} 天"),
            _stat_cell("出生点", f"{s.spawn[0]}, {s.spawn[1]}, {s.spawn[2]}" if s.spawn else "未知"),
        ]
        for i, cell in enumerate(cells):
            grid.addWidget(cell, i // 2, i % 2)
        world_card.body().addLayout(grid)
        self.detail_layout.addWidget(world_card)

        # ---- 玩家状态 -------------------------------------------------
        player_card = Card()
        player_card.body().addWidget(_section_title("玩家状态"))
        player_card.body().addWidget(divider())
        health_color = PALETTE["danger"] if (s.health is not None and s.health <= 10) else None
        pcells = [
            _stat_cell("游玩时长", f"{s.play_hours:.2f} 小时"),
            _stat_cell("行走距离", f"{s.walk_km} km"),
            _stat_cell("死亡次数", str(s.deaths)),
            _stat_cell("击杀总数", str(s.killed)),
            _stat_cell("破坏 / 放置", f"{s.mined} / {s.placed}"),
            _stat_cell("生命 / 饥饿",
                       f"{s.health:.1f}/20 · {s.food}/20" if s.health is not None else "未知",
                       health_color),
            _stat_cell("等级 / 分数",
                       f"{s.xp_level} 级 · {s.score} 分" if s.xp_level is not None else "未知"),
            _stat_cell("玩家坐标", pos),
        ]
        pgrid = QGridLayout()
        pgrid.setHorizontalSpacing(10)
        pgrid.setVerticalSpacing(10)
        for i, cell in enumerate(pcells):
            pgrid.addWidget(cell, i // 2, i % 2)
        player_card.body().addLayout(pgrid)

        if s.top_killed:
            killed = QLabel("击杀榜：" + " · ".join(f"{k}×{v}" for k, v in s.top_killed[:4]))
            killed.setStyleSheet(f"color: {PALETTE['text_dim']};")
            killed.setWordWrap(True)
            killed.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            player_card.body().addWidget(killed)
        if s.top_mined:
            mined = QLabel("挖掘榜：" + " · ".join(f"{k}×{v}" for k, v in s.top_mined[:4]))
            mined.setStyleSheet(f"color: {PALETTE['text_dim']};")
            mined.setWordWrap(True)
            mined.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            player_card.body().addWidget(mined)
        self.detail_layout.addWidget(player_card)

        # ---- 维度与背包 ------------------------------------------------
        extra_card = Card()
        extra_card.body().addWidget(_section_title("维度与背包"))
        extra_card.body().addWidget(divider())
        if s.dim_bytes:
            for key, size in sorted(s.dim_bytes.items(), key=lambda x: -x[1]):
                label = {"overworld": "主世界", "the_nether": "下界", "the_end": "末地"}.get(key, key)
                row = QLabel(f"· {label}：{_fmt_mb(size)}")
                row.setStyleSheet(f"color: {PALETTE['text_dim']};")
                extra_card.body().addWidget(row)

        if s.equipment:
            equip = QLabel("穿戴：" + " · ".join(
                f"{part} {item_label(item_id)}" for part, item_id in s.equipment
            ))
            equip.setStyleSheet(f"color: {PALETTE['text_dim']};")
            equip.setWordWrap(True)
            equip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            extra_card.body().addWidget(equip)

        if s.inventory:
            chip_grid = QGridLayout()
            chip_grid.setHorizontalSpacing(6)
            chip_grid.setVerticalSpacing(6)
            for i, (_slot, item_id, count) in enumerate(s.inventory[:24]):
                chip = QLabel(f"{item_label(item_id)}  ×{count}")
                chip.setStyleSheet(
                    f"background: {PALETTE['bg']}; border-radius: 6px;"
                    f"padding: 4px 8px; font-size: 12px; color: {PALETTE['text']};"
                )
                chip_grid.addWidget(chip, i // 4, i % 4)
            if len(s.inventory) > 24:
                more = QLabel(f"…另有 {len(s.inventory) - 24} 格未显示（共 {len(s.inventory)} 格）")
                more.setStyleSheet(f"color: {PALETTE['text_faint']}; font-size: 11px;")
                extra_card.body().addLayout(chip_grid)
                extra_card.body().addWidget(more)
            else:
                extra_card.body().addLayout(chip_grid)
        else:
            none = QLabel("（该存档没有玩家数据，可能是刚创建或纯服务端存档）")
            none.setStyleSheet(f"color: {PALETTE['text_faint']};")
            extra_card.body().addWidget(none)
        self.detail_layout.addWidget(extra_card)

        self.detail_layout.addStretch(1)

    # ------------------------------------------------------------------
    def _open_saves_dir(self) -> None:
        path = self.ctx.paths.saves_dir
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", str(path)])
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        except OSError as exc:
            QMessageBox.warning(self, "打开失败", f"无法打开目录：\n{path}\n\n{exc}")
