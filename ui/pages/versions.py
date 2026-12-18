"""版本管理页面：查看本地版本、配置启动参数、启动游戏。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl, Qt, QTimer, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSlider,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core import (
    GameLauncher,
    LaunchOptions,
    VersionInstaller,
    build_memory_args,
    is_legacy,
    load_version,
    optimize_options,
    probe_java,
    required_java_major,
    resolve_game_dir,
    scan_bundled_runtimes,
    scan_java_runtimes,
    select_java,
)
from core.accounts import account_display_name, create_session
from core.auth.offline import is_valid_username, offline_session
from core.version import client_jar_candidates

from ..context import AppContext
from ..theme import PALETTE
from ..widgets import Card, LogPanel, PageHeader, StatusPill
from ..widgets.common import divider


class VersionsPage(QWidget):
    """本地版本列表 + 启动控制台。"""

    running_changed = Signal(bool)

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.runtimes: list = []
        self._current_version: str = ""
        self._running = None
        self._game_log: list[str] = []

        self._watch_timer = QTimer(self)
        self._watch_timer.setInterval(1500)
        self._watch_timer.timeout.connect(self._poll_process)

        self._build_ui()
        self._connect_signals()
        self.reload_versions()
        QTimer.singleShot(200, self.scan_java)

    # ------------------------------------------------------------------
    # 界面搭建
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 16)
        root.setSpacing(14)

        header = PageHeader("版本管理", "选择已安装的版本并启动游戏，缺少的文件会在启动前自动补齐。")
        self.refresh_button = QPushButton("刷新列表")
        self.open_dir_button = QPushButton("打开游戏目录")
        header.add_action(self.refresh_button)
        header.add_action(self.open_dir_button)
        root.addWidget(header)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)

        upper = QWidget()
        upper_layout = QHBoxLayout(upper)
        upper_layout.setContentsMargins(0, 0, 0, 0)
        upper_layout.setSpacing(14)
        upper_layout.addWidget(self._build_version_list(), 5)
        upper_layout.addWidget(self._build_launch_panel(), 6)
        splitter.addWidget(upper)

        self.log_panel = LogPanel("运行日志")
        splitter.addWidget(self.log_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        root.addWidget(splitter, 1)

    def _build_version_list(self) -> QWidget:
        card = Card()
        body = card.body()

        title = QLabel("已安装版本")
        title.setObjectName("SectionTitle")
        body.addWidget(title)

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("搜索版本…")
        body.addWidget(self.search_box)

        self.version_list = QListWidget()
        self.version_list.setAlternatingRowColors(False)
        body.addWidget(self.version_list, 1)

        row = QHBoxLayout()
        self.delete_button = QPushButton("删除选中版本")
        self.delete_button.setObjectName("Danger")
        row.addWidget(self.delete_button)
        row.addStretch(1)
        body.addLayout(row)

        return card

    def _build_launch_panel(self) -> QWidget:
        card = Card()
        body = card.body()

        head = QHBoxLayout()
        title = QLabel("版本详情")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        head.addStretch(1)
        self.status_pill = StatusPill("未选择", "neutral")
        head.addWidget(self.status_pill)
        body.addLayout(head)

        self.detail_id = self._info_row(body, "版本 ID")
        self.detail_type = self._info_row(body, "版本类型")
        self.detail_java = self._info_row(body, "所需 Java")
        self.detail_libs = self._info_row(body, "依赖库数量")
        self.detail_jar = self._info_row(body, "客户端核心")

        body.addWidget(divider())

        config_title = QLabel("启动配置")
        config_title.setObjectName("SectionTitle")
        body.addWidget(config_title)

        self.account_combo = QComboBox()
        body.addLayout(self._labeled("账户", self.account_combo))

        self.java_combo = QComboBox()
        body.addLayout(self._labeled("Java 运行时", self.java_combo))

        memory_row = QHBoxLayout()
        self.memory_slider = QSlider(Qt.Orientation.Horizontal)
        self.memory_slider.setMinimum(512)
        self.memory_slider.setMaximum(32768)
        self.memory_slider.setSingleStep(512)
        self.memory_slider.setPageStep(1024)
        from .settings import SettingsPage

        self.memory_slider.setValue(int(self.ctx.config.max_memory_mb))
        self.memory_label = QLabel(SettingsPage._format_memory(int(self.ctx.config.max_memory_mb)))
        self.memory_label.setMinimumWidth(110)
        self.memory_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        memory_row.addWidget(self.memory_slider, 1)
        memory_row.addWidget(self.memory_label)
        body.addLayout(self._labeled("最大内存", memory_row))

        options_row = QHBoxLayout()
        self.auto_install_check = QCheckBox("启动前自动补齐文件")
        self.auto_install_check.setChecked(True)
        self.isolation_check = QCheckBox("版本隔离")
        self.isolation_check.setChecked(bool(self.ctx.config.version_isolation))
        options_row.addWidget(self.auto_install_check)
        options_row.addWidget(self.isolation_check)
        options_row.addStretch(1)
        body.addLayout(options_row)

        body.addWidget(divider())

        self.start_button = QPushButton("启动游戏")
        self.start_button.setObjectName("Primary")
        self.start_button.setMinimumHeight(42)
        self.start_button.setEnabled(False)
        body.addWidget(self.start_button)

        body.addStretch(1)
        return card

    def _labeled(self, text: str, widget) -> QHBoxLayout:
        row = QHBoxLayout()
        label = QLabel(text)
        label.setMinimumWidth(88)
        row.addWidget(label)
        if isinstance(widget, QHBoxLayout):
            row.addLayout(widget, 1)
        else:
            row.addWidget(widget, 1)
        return row

    def _info_row(self, parent_layout, key: str) -> QLabel:
        row = QHBoxLayout()
        label = QLabel(key)
        label.setObjectName("Hint")
        label.setMinimumWidth(88)
        value = QLabel("—")
        value.setObjectName("Mono")
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(label)
        row.addStretch(1)
        row.addWidget(value)
        parent_layout.addLayout(row)
        return value

    # ------------------------------------------------------------------
    # 信号
    # ------------------------------------------------------------------
    def _connect_signals(self) -> None:
        self.refresh_button.clicked.connect(self.reload_versions)
        self.open_dir_button.clicked.connect(self._open_game_dir)
        self.search_box.textChanged.connect(self._apply_filter)
        self.version_list.currentItemChanged.connect(self._on_version_selected)
        self.start_button.clicked.connect(self.start_game)
        self.delete_button.clicked.connect(self.delete_version)
        self.memory_slider.valueChanged.connect(self._on_memory_changed)
        self.isolation_check.toggled.connect(self._on_isolation_toggled)
        self.java_combo.currentIndexChanged.connect(self._on_java_changed)

        self.ctx.accounts_changed.connect(self.reload_accounts)
        self.ctx.versions_changed.connect(self.reload_versions)
        self.ctx.log_line.connect(self.log_panel.append)
        self.log_panel.open_path_requested.connect(self._open_in_explorer)

    def _open_in_explorer(self, path: str) -> None:
        """用系统文件管理器打开日志/崩溃报告所在目录。"""
        target = path or str(self.ctx.paths.logs_dir)
        if not Path(target).exists():
            Path(target).mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(target))

    # ------------------------------------------------------------------
    # 数据刷新
    # ------------------------------------------------------------------
    def reload_versions(self) -> None:
        self.version_list.clear()
        versions = self.ctx.paths.installed_versions()
        for version_id in versions:
            item = QListWidgetItem(version_id)
            item.setData(Qt.ItemDataRole.UserRole, version_id)
            self.version_list.addItem(item)

        if not versions:
            placeholder = QListWidgetItem("尚未安装任何版本，请到「下载中心」安装")
            placeholder.setFlags(Qt.ItemFlag.NoItemFlags)
            self.version_list.addItem(placeholder)

        self._apply_filter(self.search_box.text())
        self.reload_accounts()
        self._restore_selection()

    def _restore_selection(self) -> None:
        target = self.ctx.config.last_version or self._current_version
        for row in range(self.version_list.count()):
            item = self.version_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == target:
                self.version_list.setCurrentItem(item)
                return
        if self.version_list.count() and self.version_list.item(0).data(Qt.ItemDataRole.UserRole):
            self.version_list.setCurrentRow(0)

    def _apply_filter(self, text: str) -> None:
        keyword = (text or "").strip().lower()
        for row in range(self.version_list.count()):
            item = self.version_list.item(row)
            version_id = item.data(Qt.ItemDataRole.UserRole)
            if not version_id:
                item.setHidden(False)
                continue
            item.setHidden(bool(keyword) and keyword not in version_id.lower())

    def reload_accounts(self) -> None:
        self.account_combo.clear()
        records = self.ctx.config.accounts
        if not records:
            self.account_combo.addItem("未添加账户（启动时会提示创建）", None)
            self.account_combo.setEnabled(False)
        else:
            self.account_combo.setEnabled(True)
            for index, record in enumerate(records):
                self.account_combo.addItem(account_display_name(record), index)
            if 0 <= self.ctx.config.current_account < len(records):
                self.account_combo.setCurrentIndex(self.ctx.config.current_account)
        self._update_start_enabled()

    # ------------------------------------------------------------------
    # 版本详情
    # ------------------------------------------------------------------
    def _on_version_selected(self, current: QListWidgetItem | None, _previous=None) -> None:
        if current is None:
            return
        version_id = current.data(Qt.ItemDataRole.UserRole)
        if not version_id:
            self._current_version = ""
            self.start_button.setEnabled(False)
            return

        self._current_version = version_id
        self.ctx.config.last_version = version_id
        self.ctx.save_config()

        try:
            version = load_version(self.ctx.paths, version_id)
        except Exception as exc:  # noqa: BLE001
            self.detail_id.setText(version_id)
            self.detail_type.setText("解析失败")
            self.detail_java.setText("—")
            self.detail_libs.setText("—")
            self.detail_jar.setText(str(exc)[:48])
            self.status_pill.setText("异常")
            self.status_pill.set_tone("danger")
            self._update_start_enabled()
            return

        need_java = required_java_major(version_id, version.java_major)
        matched = select_java(self.runtimes, need_java)

        self.detail_id.setText(version_id)
        self.detail_type.setText(
            f"{version.type}" + ("（继承自 " + version.inherits_from + "）" if version.inherits_from else "")
        )
        if matched:
            self.detail_java.setText(f"Java {need_java} · 已就绪（{matched.version}）")
        elif self.runtimes:
            self.detail_java.setText(f"Java {need_java} · 启动时自动下载")
        else:
            self.detail_java.setText(f"Java {need_java} · 启动时自动下载")

        self.detail_libs.setText(f"{len(version.libraries)} 个")

        jar = next((p for p in client_jar_candidates(self.ctx.paths, version) if p.is_file()), None)
        if jar:
            self.detail_jar.setText(jar.name)
            self.status_pill.setText("已安装")
            self.status_pill.set_tone("success")
        else:
            self.detail_jar.setText("缺失，启动前将自动下载")
            self.status_pill.setText("待补全")
            self.status_pill.set_tone("warn")

        self._update_start_enabled()

    def _update_start_enabled(self) -> None:
        running = self._running is not None and self._running.is_running()
        has_version = bool(self._current_version)
        self.start_button.setEnabled(has_version and not running)

    # ------------------------------------------------------------------
    # Java
    # ------------------------------------------------------------------
    def scan_java(self) -> None:
        def task(worker):
            merged = []
            seen = set()
            for runtime in scan_bundled_runtimes(self.ctx.paths.runtime_dir) + scan_java_runtimes():
                key = str(runtime.path).lower()
                if key in seen:
                    continue
                seen.add(key)
                merged.append(runtime)
            merged.sort(key=lambda r: (r.major, r.version), reverse=True)
            return merged

        self.ctx.run_task(
            "扫描 Java 环境",
            task,
            on_success=self._on_runtimes_loaded,
            show_progress=False,
            quiet=True,
        )

    def _on_runtimes_loaded(self, runtimes) -> None:
        self.runtimes = list(runtimes or [])
        current_data = self.java_combo.currentData()
        self.java_combo.blockSignals(True)
        self.java_combo.clear()
        self.java_combo.addItem("自动匹配（推荐）", None)
        for runtime in self.runtimes:
            self.java_combo.addItem(f"Java {runtime.major} · {runtime.version}", str(runtime.path))
        if current_data:
            for index in range(self.java_combo.count()):
                if self.java_combo.itemData(index) == current_data:
                    self.java_combo.setCurrentIndex(index)
                    break
        self.java_combo.blockSignals(False)

        if not self.runtimes:
            self.ctx.log_line.emit(
                "[提示] 未检测到本机 Java；启动器会在需要时自动下载官方运行时，无需手动安装"
            )
        if self._current_version:
            self._on_version_selected(self.version_list.currentItem())

    def _on_java_changed(self, _index: int) -> None:
        data = self.java_combo.currentData()
        self.ctx.config.java_path = data or ""
        self.ctx.save_config()

    # ------------------------------------------------------------------
    # 其他交互
    # ------------------------------------------------------------------
    def _on_memory_changed(self, value: int) -> None:
        from .settings import SettingsPage

        rounded = max(512, int(round(value / 512.0) * 512))
        self.memory_label.setText(SettingsPage._format_memory(rounded))
        self.ctx.config.max_memory_mb = rounded
        # 与设置页同一条互锁规则：最大内存调小后，初始内存跟着降，
        # 否则 -Xms > -Xmx，JVM 拒绝启动
        if self.ctx.config.min_memory_mb > rounded:
            self.ctx.config.min_memory_mb = rounded
        self.ctx.save_config()

    def _on_isolation_toggled(self, checked: bool) -> None:
        self.ctx.config.version_isolation = bool(checked)
        self.ctx.save_config()

    def _open_game_dir(self) -> None:
        import os
        import subprocess
        import sys

        path = self.ctx.paths.root
        path.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform == "win32":
                os.startfile(str(path))  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])
            else:
                subprocess.Popen(["xdg-open", str(path)])
        except OSError as exc:
            QMessageBox.warning(self, "无法打开目录", str(exc))

    def delete_version(self) -> None:
        item = self.version_list.currentItem()
        if item is None:
            return
        version_id = item.data(Qt.ItemDataRole.UserRole)
        if not version_id:
            return

        confirm = QMessageBox.question(
            self,
            "确认删除",
            f"确定要删除版本「{version_id}」吗？\n"
            "该版本目录下的存档与配置也会一并删除，此操作不可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if confirm != QMessageBox.StandardButton.Yes:
            return

        import shutil

        target = self.ctx.paths.version_dir(version_id)
        try:
            shutil.rmtree(target)
        except OSError as exc:
            QMessageBox.warning(self, "删除失败", str(exc))
            return

        self.ctx.log_line.emit(f"[启动器] 已删除版本 {version_id}")
        if self.ctx.config.last_version == version_id:
            self.ctx.config.last_version = ""
            self.ctx.save_config()
        self.reload_versions()

    # ------------------------------------------------------------------
    # 启动流程
    # ------------------------------------------------------------------
    def _resolve_record(self) -> dict | None:
        records = self.ctx.config.accounts
        if not records:
            name, ok = QInputDialog.getText(
                self, "创建离线账户", "还没有账户，先创建一个离线账户。\n请输入玩家名：", text="Steve"
            )
            if not ok:
                return None
            name = (name or "").strip()
            if not is_valid_username(name):
                QMessageBox.warning(self, "玩家名无效", "只能包含字母、数字和下划线，长度 1-16 位。")
                return None
            from core import new_account_record

            record = new_account_record("offline", name)
            self.ctx.config.accounts.append(record)
            self.ctx.config.current_account = len(self.ctx.config.accounts) - 1
            self.ctx.save_config()
            self.ctx.accounts_changed.emit()
            return record

        index = self.account_combo.currentIndex()
        if index < 0 or index >= len(records):
            index = 0
        self.ctx.config.current_account = index
        self.ctx.save_config()
        return records[index]

    def _pick_java(self, version, version_id: str, worker=None):
        """挑选可用的 Java，本地找不到就自动下载。

        返回 (JavaRuntime, JavaPlan)。runtime 为 None 表示彻底找不到。
        """
        from core.java_runtime import JavaRuntimeManager, prepare_java

        # 用户在选择框里手动指定了路径 → 直接用它，不覆盖用户意图
        manual = (self.ctx.config.java_path or "").strip()
        if manual and Path(manual).is_file():
            runtime = probe_java(manual)
            if runtime:
                return runtime, None

        need = required_java_major(version_id, version.java_major)
        manager = JavaRuntimeManager(self.ctx.paths.runtime_dir)

        def log(text: str) -> None:
            if worker is not None:
                worker.notify(f"[启动器] {text}")

        def progress(text: str) -> None:
            if worker is not None:
                worker.report_progress(0, 0, 0, 0, text)

        plan = prepare_java(
            manager,
            required_major=need,
            component_name=version.java_component,
            allow_download=bool(getattr(self.ctx.config, "auto_download_java", True)),
            progress=progress,
            log=log,
        )
        return plan.runtime, plan

    def launch_version(self, version_id: str) -> None:
        """供首页调用：选中指定版本并启动。"""
        for row in range(self.version_list.count()):
            item = self.version_list.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == version_id:
                self.version_list.setCurrentItem(item)
                break
        self._current_version = version_id
        self.start_game()

    def start_game(self) -> None:
        version_id = self._current_version
        if not version_id:
            QMessageBox.information(self, "提示", "请先在左侧选择一个版本。")
            return
        if self._running is not None and self._running.is_running():
            QMessageBox.information(self, "提示", "游戏已经在运行中。")
            return

        record = self._resolve_record()
        if record is None:
            return

        ctx = self.ctx
        auto_install = self.auto_install_check.isChecked()

        def task(worker):
            worker.report_phase("准备登录")
            try:
                session, updated_record = create_session(record, ctx.config.ms_client_id)
            except Exception as exc:  # noqa: BLE001
                raise RuntimeError(f"登录失败：{exc}") from exc

            if updated_record != record:
                try:
                    index = ctx.config.accounts.index(record)
                    ctx.config.accounts[index] = updated_record
                    ctx.save_config()
                except ValueError:
                    pass

            worker.notify(f"[启动器] 以 {session.username} 身份启动（{session.user_type}）")

            version = load_version(ctx.paths, version_id)

            if auto_install:
                worker.report_phase("检查游戏文件")
                installer = VersionInstaller(
                    ctx.paths,
                    ctx.api,
                    workers=ctx.config.download_workers,
                    on_phase=worker.report_phase,
                    on_progress=worker.report_progress,
                )
                report = installer.install(version_id)
                if not report.ok:
                    detail = report.failed[0][1] if report.failed else "未知错误"
                    raise RuntimeError(f"游戏文件下载失败：{detail}")
                worker.notify(f"[启动器] 文件校验完成：{report.summary()}")
                version = load_version(ctx.paths, version_id)

            runtime, plan = self._pick_java(version, version_id, worker)
            if runtime is None:
                need = required_java_major(version_id, version.java_major)
                detail = plan.message if plan else ""
                hint = (
                    f"\n\n{detail}" if detail else ""
                ) + (
                    "\n\n请检查网络连接，或在「设置」中手动指定 java.exe 路径。"
                )
                raise RuntimeError(
                    f"无法为这个版本准备 Java {need}。{hint}"
                )
            if plan is not None and plan.downloaded:
                worker.notify(f"[启动器] 已自动下载 Java 运行时（{plan.component}）")

            worker.report_phase("正在启动游戏")
            worker.notify(f"[启动器] 使用 {runtime}")

            options = LaunchOptions(
                version_id=version_id,
                session=session,
                java=runtime,
                game_dir=ctx.paths.root,
                max_memory_mb=ctx.config.max_memory_mb,
                min_memory_mb=ctx.config.min_memory_mb,
                version_isolation=ctx.config.version_isolation,
            )

            # 远古版本优化：内存/GC 说明 + options.txt 画质钳制。
            # build_command 内部会复用同一套决策，这里只负责把过程讲给用户听。
            _, memory_notes = build_memory_args(
                version_id, ctx.config.max_memory_mb, ctx.config.min_memory_mb
            )
            for note in memory_notes:
                worker.notify(f"[远古优化] {note}")
            if getattr(ctx.config, "legacy_optimize", True) and is_legacy(version_id):
                game_dir = resolve_game_dir(ctx.paths, options)
                for change in optimize_options(game_dir):
                    worker.notify(f"[远古优化] options.txt {change}")
                worker.notify(
                    "[远古优化] 建议关闭吃内存的后台程序（如浏览器），"
                    "并把渲染距离压到 6 区块以内"
                )

            launcher = GameLauncher(ctx.paths)
            return launcher.launch(
                version,
                options,
                on_line=ctx.log_line.emit,
                log_buffer=self._game_log,
            )

        ctx.run_task(
            "启动游戏",
            task,
            on_success=self._on_launched,
            on_error=self._on_launch_failed,
            quiet=True,
        )

    def _on_launched(self, running) -> None:
        self._running = running
        self.start_button.setText("游戏运行中…")
        self.start_button.setEnabled(False)
        self.status_pill.setText("运行中")
        self.status_pill.set_tone("success")
        self.ctx.log_line.emit(f"[启动器] 游戏进程已启动（PID {running.pid}）")
        self._watch_timer.start()
        self.running_changed.emit(True)

    def _on_launch_failed(self, message: str) -> None:
        self._running = None
        self.start_button.setText("启动游戏")
        self.start_button.setEnabled(bool(self._current_version))
        self.running_changed.emit(False)
        QMessageBox.critical(self, "启动失败", message)

    def _poll_process(self) -> None:
        if self._running is None:
            self._watch_timer.stop()
            return
        if self._running.is_running():
            return

        code = self._running.process.returncode
        self.ctx.log_line.emit(f"[启动器] 游戏已退出（返回码 {code}）")
        self._running = None
        self._watch_timer.stop()
        self.start_button.setText("启动游戏")
        self.start_button.setEnabled(bool(self._current_version))
        self.status_pill.setText("已安装")
        self.status_pill.set_tone("success")
        self.running_changed.emit(False)
