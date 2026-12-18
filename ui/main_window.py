"""主窗口：左侧导航 + 页面堆栈 + 底部状态栏。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from core import ConfigStore, describe_free_space

from .appicon import build_app_icon
from .context import AppContext
from .icons import navigation_icons
from .pages import (
    AccountsPage,
    DownloadsPage,
    HomePage,
    SettingsPage,
    VersionsPage,
    WorldsPage,
)
from .theme import PALETTE
from .widgets import TipTicker

NAV_ITEMS = [
    "首页",
    "版本管理",
    "存档管理",
    "下载中心",
    "账户管理",
    "设置",
]

# 侧栏分组：游戏 / 账户 / 其他
NAV_SECTIONS = (
    ("游戏", ("首页", "版本管理", "存档管理", "下载中心")),
    ("账户", ("账户管理",)),
    ("其他", ("设置",)),
)


class MainWindow(QMainWindow):
    def __init__(self, store: ConfigStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = AppContext(store)

        self.setWindowTitle("MC 启动器")
        self.resize(1200, 780)
        self.setMinimumSize(980, 640)

        self._tray: QSystemTrayIcon | None = None
        self._quitting = False
        self._tray_notice_shown = False

        self._build_ui()
        self._connect_signals()
        self._setup_tray()

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_sidebar())

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        self.stack = QStackedWidget()
        self.home_page = HomePage(self.ctx)
        self.versions_page = VersionsPage(self.ctx)
        self.worlds_page = WorldsPage(self.ctx)
        self.downloads_page = DownloadsPage(self.ctx)
        self.accounts_page = AccountsPage(self.ctx)
        self.settings_page = SettingsPage(self.ctx)
        for page in (
            self.home_page,
            self.versions_page,
            self.worlds_page,
            self.downloads_page,
            self.accounts_page,
            self.settings_page,
        ):
            self.stack.addWidget(page)

        right_layout.addWidget(self.stack, 1)
        right_layout.addWidget(self._build_status_bar())

        root.addWidget(right, 1)
        self.setCentralWidget(central)

    def _build_sidebar(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("Sidebar")
        panel.setFixedWidth(200)

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 20, 14, 16)
        layout.setSpacing(5)

        title = QLabel("MC 启动器")
        title.setObjectName("AppTitle")
        layout.addWidget(title)

        subtitle = QLabel("Minecraft Launcher")
        subtitle.setObjectName("AppSubtitle")
        layout.addWidget(subtitle)

        layout.addSpacing(14)

        # 当前账户卡片（点击进入账户管理）
        self.account_chip = QPushButton("未添加账户")
        self.account_chip.setObjectName("AccountChip")
        self.account_chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.account_chip.setToolTip("当前账户，点击管理账户")
        self.account_chip.clicked.connect(
            lambda: self._switch_page(NAV_ITEMS.index("账户管理"))
        )
        layout.addWidget(self.account_chip)
        self._update_account_chip()

        layout.addSpacing(4)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)

        nav_icons = navigation_icons()
        for section_title, names in NAV_SECTIONS:
            section = QLabel(section_title)
            section.setObjectName("NavSection")
            layout.addWidget(section)
            for name in names:
                index = NAV_ITEMS.index(name)
                button = QPushButton(f"  {name}")
                button.setIcon(nav_icons[index])
                button.setObjectName("NavButton")
                button.setCheckable(True)
                button.setCursor(Qt.CursorShape.PointingHandCursor)
                button.setChecked(index == 0)
                button.clicked.connect(lambda _checked, i=index: self._switch_page(i))
                self.nav_group.addButton(button, index)
                layout.addWidget(button)

        layout.addStretch(1)

        hint = QLabel("下载源与 Java 可在设置中调整")
        hint.setObjectName("AppSubtitle")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        return panel

    def _build_status_bar(self) -> QWidget:
        bar = QWidget()
        bar.setFixedHeight(46)
        bar.setStyleSheet(
            f"background: {PALETTE['panel']}; border-top: 1px solid {PALETTE['border']};"
        )

        layout = QHBoxLayout(bar)
        layout.setContentsMargins(18, 0, 18, 0)
        layout.setSpacing(12)

        # 左下角轮播小贴士（模仿 MC 启动器底部提示），可点击切换
        self.tip_ticker = TipTicker()
        layout.addWidget(self.tip_ticker, 1)

        self.status_label = QLabel("就绪")
        self.status_label.setStyleSheet(f"color: {PALETTE['text_dim']};")
        layout.addWidget(self.status_label)

        self.status_progress = QProgressBar()
        self.status_progress.setFixedWidth(220)
        self.status_progress.setRange(0, 100)
        self.status_progress.setTextVisible(False)
        self.status_progress.setVisible(False)
        layout.addWidget(self.status_progress)

        return bar

    # ------------------------------------------------------------------
    def _connect_signals(self) -> None:
        self.ctx.task_started.connect(self._on_task_started)
        self.ctx.task_finished.connect(self._on_task_finished)
        self.ctx.task_progress.connect(self._on_task_progress)
        self.ctx.busy_changed.connect(self._on_busy_changed)
        self.ctx.accounts_changed.connect(self._update_account_chip)
        self.ctx.config_changed.connect(self._update_account_chip)
        self.home_page.launch_requested.connect(self._launch_from_home)
        self.home_page.navigate_requested.connect(
            lambda name: self._switch_page(NAV_ITEMS.index(name))
        )
        self.versions_page.running_changed.connect(self.home_page.set_running)

    def _update_account_chip(self) -> None:
        from core.accounts import account_display_name

        records = self.ctx.config.accounts
        index = self.ctx.config.current_account
        if records and 0 <= index < len(records):
            text = f"当前账户\n{account_display_name(records[index])}"
        else:
            text = "当前账户\n未添加"
        self.account_chip.setText(text)

    def _launch_from_home(self, version_id: str) -> None:
        self._switch_page(NAV_ITEMS.index("版本管理"))
        self.versions_page.launch_version(version_id)

    # ------------------------------------------------------------------
    # 首次运行：游戏目录
    # ------------------------------------------------------------------
    def maybe_ask_game_dir(self) -> None:
        """首次运行时告知用户目录会被装到哪里。

        为什么必须问一次，而不是默默用默认值：

        游戏本体、资源文件与 Java 运行时加起来动辄数 GB。如果默认落在
        系统盘，用户往往要等到 C 盘快满了才发现 —— 那时候迁移就很麻烦。
        所以第一次启动就把位置摆到台面上，让用户当场决定。

        只问一次：用户一旦表态（无论选了哪个盘，包括执意用 C 盘），
        打上 game_dir_confirmed 就再也不打扰。
        """
        if self.ctx.config.game_dir_confirmed:
            return
        if not self.ctx.auto_picked_game_dir:
            # 配置里已经有明确目录，说明不是新用户
            return

        target = self.ctx.paths.root
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("选择游戏目录")
        box.setText("启动器打算把游戏装在这里：")
        box.setInformativeText(
            f"{target}\n\n"
            f"{describe_free_space(target)}\n\n"
            "游戏本体、资源文件和 Java 运行时加起来通常要 3~5 GB。"
            "放在系统盘容易把 C 盘占满，建议放在空间充裕的其他盘。"
        )
        change_btn = box.addButton("换个位置", QMessageBox.ButtonRole.AcceptRole)
        keep_btn = box.addButton("就用这里", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep_btn)
        box.exec()

        clicked = box.clickedButton()

        # 直接关掉对话框（点 X / Esc）不能算作同意 —— 用户没有表态，
        # 此时既不该把目录写死进配置，也不该打上「已确认」的标记。
        # 否则下次启动就不再询问，用户再也没机会换个盘。
        if clicked is None:
            self.ctx.log_line.emit(
                f"[设置] 游戏目录保持自动选择：{target}（可在设置页随时更改）"
            )
            return

        if clicked is change_btn:
            # 交给设置页处理：它自带「目录不存在则创建」的完整校验
            self._switch_page(NAV_ITEMS.index("设置"))
            self.settings_page.prompt_game_dir()
            return

        # 用户认可当前目录，记下来别再问
        self.ctx.confirm_game_dir(str(target))

    def _switch_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        button = self.nav_group.button(index)
        if button is not None:
            button.setChecked(True)

    # ------------------------------------------------------------------
    def _on_task_started(self, title: str) -> None:
        self.status_label.setText(f"{title} …")
        self.status_progress.setVisible(True)

    def _on_task_finished(self, title: str) -> None:
        self.status_label.setText(f"{title} 已完成")
        self.status_progress.setVisible(False)
        self.status_progress.setValue(0)

    def _on_task_progress(
        self,
        done_files: int,
        total_files: int,
        done_bytes: int,
        total_bytes: int,
        message: str,
    ) -> None:
        if total_bytes > 0:
            percent = int(done_bytes * 100 / total_bytes)
        elif total_files > 0:
            percent = int(done_files * 100 / total_files)
        else:
            percent = 0
        self.status_progress.setValue(min(100, max(0, percent)))
        label = message or "下载中"
        self.status_label.setText(f"{label}    {done_files}/{total_files} 个文件")

    def _on_busy_changed(self, busy: bool) -> None:
        self.status_progress.setVisible(busy)

    # ------------------------------------------------------------------
    # 系统托盘：关闭 / 最小化时缩进去常驻，点图标或菜单回来
    # ------------------------------------------------------------------
    def _setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(build_app_icon(), self)
        tray.setToolTip("MC 启动器")

        menu = QMenu(self)
        show_action = menu.addAction("打开主界面")
        font = show_action.font()
        font.setBold(True)
        show_action.setFont(font)
        menu.setDefaultAction(show_action)
        show_action.triggered.connect(self._restore_from_tray)
        menu.addSeparator()
        quit_action = menu.addAction("退出")
        quit_action.triggered.connect(self._quit_from_tray)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        self._tray = tray

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._restore_from_tray()

    def _restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _quit_from_tray(self) -> None:
        self._quitting = True
        self.close()
        QApplication.quit()

    def _hide_to_tray(self) -> None:
        self.hide()
        tray = self._tray
        if tray is not None and not self._tray_notice_shown:
            self._tray_notice_shown = True
            tray.showMessage(
                "MC 启动器",
                "已缩到系统托盘，点击托盘图标随时回来。",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt 接口
        """最小化时缩进托盘，而不是留在任务栏上。"""
        if (
            event.type() == QEvent.Type.WindowStateChange
            and self.isMinimized()
            and self._tray is not None
            and not self._quitting
        ):
            super().changeEvent(event)
            self._hide_to_tray()
            return
        super().changeEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt 接口
        """关闭前保存配置；有托盘时关闭 = 缩进托盘，不退出。"""
        try:
            self.ctx.save_config()
        except OSError:
            pass
        if self._tray is not None and not self._quitting:
            event.ignore()
            self._hide_to_tray()
            return
        if self._tray is not None:
            self._tray.hide()
        super().closeEvent(event)
