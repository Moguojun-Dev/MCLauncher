"""首页：当前版本 + 一键启动 + 概览卡片。

对标 HMCL / PCL 的「启动台」首页：打开启动器第一眼就知道
要启动什么、用哪个账户、最近玩的是哪个世界。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core import describe_free_space, load_version
from core.accounts import account_display_name
from core.saves import candidate_saves_roots, scan_saves

from ..context import AppContext
from ..widgets import Card, PageHeader
from ..widgets.common import divider


class HomePage(QWidget):
    """启动台首页。"""

    launch_requested = Signal(str)    # version_id
    navigate_requested = Signal(str)  # 页面名称

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._running = False
        self._build_ui()
        self._connect_signals()
        self.refresh()

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 16)
        root.setSpacing(14)

        root.addWidget(PageHeader("首页", "选好版本，点一下就能出发。"))

        # ---- 主卡片：当前版本 + 启动 --------------------------------
        hero = Card(padding=22)
        row = QHBoxLayout()
        row.setSpacing(24)

        left = QVBoxLayout()
        left.setSpacing(4)
        caption = QLabel("当前版本")
        caption.setObjectName("Hint")
        self.hero_version = QLabel("—")
        self.hero_version.setObjectName("HeroValue")
        self.hero_meta = QLabel("—")
        self.hero_meta.setObjectName("HeroMeta")
        self.hero_meta.setWordWrap(True)
        self.hero_account = QLabel("—")
        self.hero_account.setObjectName("HeroMeta")
        self.hero_account.setWordWrap(True)

        left.addWidget(caption)
        left.addWidget(self.hero_version)
        left.addWidget(self.hero_meta)
        left.addSpacing(6)
        left.addWidget(self.hero_account)
        left.addStretch(1)
        row.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(10)
        right.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        pick = QLabel("要启动的版本")
        pick.setObjectName("Hint")
        self.version_combo = QComboBox()
        self.version_combo.setMinimumWidth(240)
        self.launch_button = QPushButton("启动游戏")
        self.launch_button.setObjectName("BigLaunch")
        self.launch_button.setMinimumHeight(58)
        self.launch_button.setMinimumWidth(240)
        self.launch_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.launch_button.setEnabled(False)
        right.addWidget(pick)
        right.addWidget(self.version_combo)
        right.addSpacing(4)
        right.addWidget(self.launch_button)
        row.addLayout(right)

        hero.body().addLayout(row)
        root.addWidget(hero)

        # ---- 概览三卡 ------------------------------------------------
        stats = QHBoxLayout()
        stats.setSpacing(14)
        self._versions_card, self.versions_value, self.versions_hint = self._stat_card("已安装版本")
        self._saves_card, self.saves_value, self.saves_hint = self._stat_card("存档")
        self._dir_card, self.dir_value, self.dir_hint = self._stat_card("游戏目录")
        for card in (self._versions_card, self._saves_card, self._dir_card):
            stats.addWidget(card, 1)
        root.addLayout(stats)

        # ---- 快捷入口 ------------------------------------------------
        quick = QHBoxLayout()
        quick.setSpacing(10)
        for text, page in (
            ("管理版本", "版本管理"),
            ("查看存档", "存档管理"),
            ("下载新版本", "下载中心"),
        ):
            button = QPushButton(text)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda _=False, name=page: self.navigate_requested.emit(name))
            quick.addWidget(button)
        quick.addStretch(1)
        root.addLayout(quick)

        root.addWidget(divider())
        root.addStretch(1)

    def _stat_card(self, label: str) -> tuple[Card, QLabel, QLabel]:
        card = Card(padding=16)
        body = card.body()
        body.setSpacing(4)
        caption = QLabel(label)
        caption.setObjectName("StatLabel")
        value = QLabel("—")
        value.setObjectName("StatValue")
        hint = QLabel("")
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        body.addWidget(caption)
        body.addWidget(value)
        body.addWidget(hint)
        body.addStretch(1)
        return card, value, hint

    # ------------------------------------------------------------------
    def _connect_signals(self) -> None:
        self.launch_button.clicked.connect(self._on_launch_clicked)
        self.version_combo.currentIndexChanged.connect(self._update_hero)
        self.ctx.versions_changed.connect(self.refresh)
        self.ctx.accounts_changed.connect(self.refresh)
        self.ctx.config_changed.connect(self.refresh)

    def _on_launch_clicked(self) -> None:
        version_id = self.version_combo.currentData()
        if version_id:
            self.launch_requested.emit(str(version_id))

    # ------------------------------------------------------------------
    def refresh(self) -> None:
        versions = list(self.ctx.paths.installed_versions())
        previous = self.version_combo.currentData()
        target = previous or self.ctx.config.last_version

        self.version_combo.blockSignals(True)
        self.version_combo.clear()
        for version_id in versions:
            self.version_combo.addItem(version_id, version_id)
        if target in versions:
            self.version_combo.setCurrentIndex(versions.index(target))
        elif versions:
            self.version_combo.setCurrentIndex(0)
        self.version_combo.blockSignals(False)

        self._update_hero()

        # 版本数
        self.versions_value.setText(str(len(versions)))
        last = self.ctx.config.last_version
        self.versions_hint.setText(f"上次启动：{last}" if last else "还没有启动记录")

        # 存档数（最近玩过的排前面）
        saves = []
        try:
            for _label, saves_dir in candidate_saves_roots(self.ctx.paths.root):
                saves.extend(scan_saves(saves_dir))
        except Exception:  # noqa: BLE001 - 读存档失败不该拖垮首页
            saves = []
        saves.sort(
            key=lambda s: s.last_played.timestamp() if s.last_played else 0.0,
            reverse=True,
        )
        self.saves_value.setText(str(len(saves)))
        if saves:
            latest = saves[0]
            when = latest.last_played.strftime("%m-%d %H:%M") if latest.last_played else "未知"
            self.saves_hint.setText(f"最近：{latest.name}（{when}）")
        else:
            self.saves_hint.setText("还没有存档")

        # 游戏目录
        root_dir = str(self.ctx.paths.root)
        drive = Path(root_dir).drive or root_dir
        self.dir_value.setText(drive)
        try:
            free = describe_free_space(root_dir)
        except Exception:  # noqa: BLE001
            free = ""
        self.dir_hint.setText(f"{root_dir}\n{free}".strip())

    def _update_hero(self, *_args) -> None:
        version_id = self.version_combo.currentData()
        if not version_id:
            self.hero_version.setText("尚未安装版本")
            self.hero_meta.setText("到「下载中心」安装一个版本后，这里就能一键启动。")
            self.launch_button.setEnabled(False)
        else:
            self.hero_version.setText(str(version_id))
            kind = ""
            try:
                version = load_version(self.ctx.paths, version_id)
                kind = getattr(version, "type", "") or ""
            except Exception:  # noqa: BLE001
                kind = ""
            meta = f"版本类型：{kind or '未知'}"
            self.hero_meta.setText(meta)
            self.launch_button.setEnabled(not self._running)

        records = self.ctx.config.accounts
        index = self.ctx.config.current_account
        if records and 0 <= index < len(records):
            self.hero_account.setText(f"当前账户：{account_display_name(records[index])}")
        else:
            self.hero_account.setText("当前账户：尚未添加（到「账户管理」添加）")

    # ------------------------------------------------------------------
    def set_running(self, running: bool) -> None:
        self._running = running
        self.launch_button.setText("游戏运行中…" if running else "启动游戏")
        self.launch_button.setEnabled(
            not running and bool(self.version_combo.currentData())
        )
