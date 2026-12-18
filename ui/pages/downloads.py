"""下载中心：安装原版游戏与 Mod 加载器。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core import (
    ModpackInfo,
    VersionInstaller,
    install_modpack,
    parse_mrpack,
    probe_java,
    required_java_major,
    select_java,
)
from core.loaders import PROVIDER_LABELS, get_provider

from ..context import AppContext
from ..theme import PALETTE
from ..widgets import Card, PageHeader, StatusPill
from ..widgets.common import divider

TYPE_FILTERS = [
    ("全部版本", None),
    ("正式版", "release"),
    ("快照", "snapshot"),
    ("远古版本", "old"),
]


class DownloadsPage(QWidget):
    """远程版本与加载器安装入口。"""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._manifest: list = []
        self._loader_request = 0
        self._selected_modpack: ModpackInfo | None = None
        # 清单加载状态：空列表 ≠ 没有版本，必须让用户看出「在加载」还是「挂了」，
        # 否则就是一个沉默的白板 —— 用户只会以为软件坏了
        self._loading = False
        self._error = ""

        # 输入搜索词时防抖，避免每敲一个字符就重建上千条列表
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(200)
        self._filter_timer.timeout.connect(self._render_versions)

        self._build_ui()
        self._connect_signals()
        # 首次加载版本清单 —— 这里曾断过：load_manifest 只有「点刷新按钮」
        # 和「配置变更」两个触发点，启动时没人调它，列表出生就是白板
        self.load_manifest()

    # ------------------------------------------------------------------
    # 界面
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)

        header = PageHeader("下载中心", "安装 Minecraft 原版游戏，或为指定版本添加 Mod 加载器。")
        self.reload_button = QPushButton("刷新版本清单")
        header.add_action(self.reload_button)
        root.addWidget(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_vanilla_tab(), "原版游戏")
        self.tabs.addTab(self._build_loader_tab(), "Mod 加载器")
        self.tabs.addTab(self._build_modpack_tab(), "整合包")
        root.addWidget(self.tabs, 1)

        # 全局进度
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        self.status_label = QLabel("")
        self.status_label.setObjectName("Hint")
        root.addWidget(self.status_label)
        root.addWidget(self.progress)

    def _build_vanilla_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(12)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        filter_row.addWidget(QLabel("类型"))
        self.type_combo = QComboBox()
        for label, value in TYPE_FILTERS:
            self.type_combo.addItem(label, value)
        self.type_combo.setMinimumWidth(110)
        filter_row.addWidget(self.type_combo)

        self.search_box = QLineEdit()
        self.search_box.setPlaceholderText("搜索版本号，例如 1.20.1")
        filter_row.addWidget(self.search_box, 1)
        layout.addLayout(filter_row)

        self.version_list = QListWidget()
        layout.addWidget(self.version_list, 1)

        action_row = QHBoxLayout()
        action_row.addStretch(1)
        self.install_vanilla_button = QPushButton("安装选中版本")
        self.install_vanilla_button.setObjectName("Primary")
        self.install_vanilla_button.setEnabled(False)
        action_row.addWidget(self.install_vanilla_button)
        layout.addLayout(action_row)

        return page

    def _build_loader_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        card = Card()
        body = card.body()

        info = QLabel(
            "选择游戏版本与加载器类型，启动器会自动安装加载器并补齐原版依赖。\n"
            "Fabric 安装速度很快；Forge / NeoForge 需要调用官方安装器，耗时较长。"
        )
        info.setObjectName("Hint")
        info.setWordWrap(True)
        body.addWidget(info)
        body.addWidget(divider())

        self.mc_combo = self._make_combo_row(body, "mc_combo", "游戏版本")
        self.loader_combo = self._make_combo_row(body, "loader_combo", "加载器类型")
        self.loader_version_combo = self._make_combo_row(
            body, "loader_version_combo", "加载器版本"
        )

        for key, label in PROVIDER_LABELS.items():
            self.loader_combo.addItem(label, key)

        body.addWidget(divider())
        btn_row = QHBoxLayout()
        self.loader_hint = QLabel("")
        self.loader_hint.setObjectName("Hint")
        btn_row.addWidget(self.loader_hint, 1)
        self.install_loader_button = QPushButton("安装加载器")
        self.install_loader_button.setObjectName("Primary")
        btn_row.addWidget(self.install_loader_button)
        body.addLayout(btn_row)

        layout.addWidget(card)
        layout.addStretch(1)
        return page

    def _build_modpack_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(14)

        card = Card()
        body = card.body()

        info = QLabel(
            "导入 Modrinth 的 .mrpack 整合包，一键装好游戏、加载器和全部 Mod。\n"
            "整合包会以独立实例安装，不会污染其他版本的 Mod 与配置。"
        )
        info.setObjectName("Hint")
        info.setWordWrap(True)
        body.addWidget(info)
        body.addWidget(divider())

        # 文件选择行
        pick_row = QHBoxLayout()
        pick_row.setSpacing(8)
        self.modpack_path_label = QLabel("尚未选择整合包")
        self.modpack_path_label.setObjectName("Mono")
        self.modpack_path_label.setWordWrap(True)
        pick_row.addWidget(self.modpack_path_label, 1)
        self.pick_modpack_button = QPushButton("选择 .mrpack 文件")
        self.pick_modpack_button.setCursor(Qt.CursorShape.PointingHandCursor)
        pick_row.addWidget(self.pick_modpack_button)
        body.addLayout(pick_row)

        # 解析预览
        self.modpack_preview = QLabel("选择一个 .mrpack 文件后，这里会显示整合包信息。")
        self.modpack_preview.setObjectName("Hint")
        self.modpack_preview.setWordWrap(True)
        body.addWidget(self.modpack_preview)

        body.addWidget(divider())
        btn_row = QHBoxLayout()
        self.modpack_hint = QLabel("")
        self.modpack_hint.setObjectName("Hint")
        self.modpack_hint.setWordWrap(True)
        btn_row.addWidget(self.modpack_hint, 1)
        self.install_modpack_button = QPushButton("一键安装整合包")
        self.install_modpack_button.setObjectName("Primary")
        self.install_modpack_button.setEnabled(False)
        self.install_modpack_button.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_row.addWidget(self.install_modpack_button)
        body.addLayout(btn_row)

        layout.addWidget(card)
        layout.addStretch(1)
        return page

    def _make_combo_row(self, parent_layout, attr_name: str, label_text: str) -> QComboBox:
        row = QHBoxLayout()
        label = QLabel(label_text)
        label.setMinimumWidth(84)
        combo = QComboBox()
        combo.setMinimumWidth(260)
        row.addWidget(label)
        row.addWidget(combo, 1)
        parent_layout.addLayout(row)
        setattr(self, attr_name, combo)
        return combo

    # ------------------------------------------------------------------
    # 信号
    # ------------------------------------------------------------------
    def _connect_signals(self) -> None:
        self.reload_button.clicked.connect(lambda: self.load_manifest(force=True))
        self.type_combo.currentIndexChanged.connect(self._render_versions)
        self.search_box.textChanged.connect(lambda _text: self._filter_timer.start())
        self.version_list.currentItemChanged.connect(self._on_version_highlighted)
        self.install_vanilla_button.clicked.connect(self.install_vanilla)
        self.loader_combo.currentIndexChanged.connect(self.load_loader_versions)
        self.mc_combo.currentIndexChanged.connect(self.load_loader_versions)
        self.install_loader_button.clicked.connect(self.install_loader)
        self.pick_modpack_button.clicked.connect(self.pick_modpack)
        self.install_modpack_button.clicked.connect(self.install_modpack)

        self.ctx.config_changed.connect(lambda: self.load_manifest(force=True))

    # ------------------------------------------------------------------
    # 原版版本
    # ------------------------------------------------------------------
    def load_manifest(self, force: bool = False) -> None:
        if self._manifest and not force:
            self._render_versions()
            return

        self._loading = True
        self._error = ""
        self._render_versions()

        def task(worker):
            return self.ctx.api.fetch_manifest(use_cache=not force)

        self.ctx.run_task(
            "获取版本清单",
            task,
            on_success=self._on_manifest,
            on_error=self._on_manifest_error,
            quiet=True,
        )

    def _on_manifest(self, manifest) -> None:
        self._loading = False
        self._error = ""
        self._manifest = list(manifest or [])
        self._render_versions()
        self._fill_mc_combo()
        self.ctx.log_line.emit(f"[下载] 已获取 {len(self._manifest)} 个可用版本")

    def _on_manifest_error(self, message: str) -> None:
        self._loading = False
        self._error = message
        self._render_versions()
        self.ctx.log_line.emit(f"[下载] 版本清单获取失败：{message}")

    def _render_versions(self) -> None:
        type_filter = self.type_combo.currentData()
        keyword = (self.search_box.text() or "").strip().lower()

        self.version_list.setUpdatesEnabled(False)
        self.version_list.clear()
        shown = 0

        # 空列表时的三种人间真实：在加载 / 加载失败 / 真的没有。
        # 都渲染成不可选中的占位项，让白板开口说话。
        if not self._manifest:
            if self._loading:
                hint = QListWidgetItem("正在获取版本清单…（首次需要联网）")
            elif self._error:
                hint = QListWidgetItem(
                    f"清单获取失败：{self._error} ｜ 点右上角「刷新版本清单」重试，"
                    f"或在设置 → 下载源里换一个源"
                )
                hint.setForeground(Qt.GlobalColor.red)
            else:
                hint = QListWidgetItem("暂无可安装的版本")
            hint.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.version_list.addItem(hint)
            self.version_list.setUpdatesEnabled(True)
            self.install_vanilla_button.setEnabled(False)
            return

        for summary in self._manifest:
            if type_filter == "old":
                if summary.type not in ("old_beta", "old_alpha"):
                    continue
            elif type_filter and summary.type != type_filter:
                continue
            if keyword and keyword not in summary.id.lower():
                continue

            text = f"{summary.id}    ·    {summary.type_label}"
            if summary.release_time:
                text += f"    ·    {summary.release_time[:10]}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, summary.id)
            self.version_list.addItem(item)
            shown += 1

        self.version_list.setUpdatesEnabled(True)
        self.install_vanilla_button.setEnabled(shown > 0)

    def _on_version_highlighted(self, current: QListWidgetItem | None, _prev=None) -> None:
        self.install_vanilla_button.setEnabled(current is not None)

    def install_vanilla(self) -> None:
        item = self.version_list.currentItem()
        if item is None:
            return
        version_id = item.data(Qt.ItemDataRole.UserRole)
        if not version_id:
            return

        self._run_install(version_id, label=f"安装 Minecraft {version_id}")

    # ------------------------------------------------------------------
    # 加载器
    # ------------------------------------------------------------------
    def _fill_mc_combo(self) -> None:
        current = self.mc_combo.currentText()
        self.mc_combo.blockSignals(True)
        self.mc_combo.clear()

        installed = set(self.ctx.paths.installed_versions())
        releases = [v for v in self._manifest if v.type == "release"]

        for summary in releases:
            mark = "（已安装）" if summary.id in installed else ""
            self.mc_combo.addItem(f"{summary.id}{mark}", summary.id)

        if current:
            index = self.mc_combo.findData(current)
            if index >= 0:
                self.mc_combo.setCurrentIndex(index)
        self.mc_combo.blockSignals(False)
        self.load_loader_versions()

    def load_loader_versions(self) -> None:
        game_version = self.mc_combo.currentData()
        loader_key = self.loader_combo.currentData()
        if not game_version or not loader_key:
            return

        self._loader_request += 1
        request_id = self._loader_request
        self.loader_version_combo.clear()
        self.loader_version_combo.addItem("正在获取…", None)
        self.install_loader_button.setEnabled(False)

        def task(worker):
            provider = get_provider(loader_key)
            return provider.list_versions(game_version)

        def on_success(versions) -> None:
            if request_id != self._loader_request:
                return
            self.loader_version_combo.clear()
            if not versions:
                self.loader_version_combo.addItem("该组合没有可用版本", None)
                self.loader_hint.setText("换个游戏版本或加载器试试")
                self.install_loader_button.setEnabled(False)
                return
            for version in versions:
                self.loader_version_combo.addItem(version.label, version.id)
            self.loader_hint.setText(f"共 {len(versions)} 个可用版本")
            self.install_loader_button.setEnabled(True)

        def on_error(message: str) -> None:
            if request_id != self._loader_request:
                return
            self.loader_version_combo.clear()
            self.loader_version_combo.addItem("获取失败", None)
            self.loader_hint.setText(message[:80])
            self.install_loader_button.setEnabled(False)

        self.ctx.run_task(
            f"获取 {PROVIDER_LABELS.get(loader_key, loader_key)} 版本",
            task,
            on_success=on_success,
            on_error=on_error,
            quiet=True,
        )

    def install_loader(self) -> None:
        game_version = self.mc_combo.currentData()
        loader_key = self.loader_combo.currentData()
        loader_version = self.loader_version_combo.currentData()
        if not (game_version and loader_key and loader_version):
            return

        label = PROVIDER_LABELS.get(loader_key, loader_key)
        self._run_install(
            game_version,
            label=f"安装 {label} {loader_version}",
            loader=(loader_key, loader_version),
        )

    # ------------------------------------------------------------------
    # 整合包
    # ------------------------------------------------------------------
    def pick_modpack(self) -> None:
        """选择 .mrpack 文件并解析预览（解析放后台线程，不卡 UI）。"""
        path, _filter = QFileDialog.getOpenFileName(
            self,
            "选择整合包",
            "",
            "Modrinth 整合包 (*.mrpack);;所有文件 (*.*)",
        )
        if not path:
            return

        self._selected_modpack = None
        self.install_modpack_button.setEnabled(False)
        self.modpack_path_label.setText(path)
        self.modpack_preview.setText("正在解析整合包…")
        self.modpack_hint.setText("")

        def task(worker):
            return parse_mrpack(path)

        self.ctx.run_task(
            "解析整合包",
            task,
            on_success=self._on_modpack_parsed,
            on_error=self._on_modpack_error,
            quiet=True,
        )

    def _on_modpack_parsed(self, info: ModpackInfo) -> None:
        self._selected_modpack = info
        self.modpack_preview.setText(info.summary)
        self.install_modpack_button.setEnabled(True)
        self.modpack_hint.setText(
            f"游戏版本 {info.game_version} · 加载器 {info.loader_label} · "
            f"{len(info.files)} 个文件，点击右侧开始安装"
        )
        self.ctx.log_line.emit(f"[整合包] 已解析：{info.summary}")

    def _on_modpack_error(self, message: str) -> None:
        self._selected_modpack = None
        self.install_modpack_button.setEnabled(False)
        self.modpack_preview.setText(f"解析失败：{self._humanize_error(message)}")
        self.modpack_hint.setText("请换一个有效的 .mrpack 文件重试")

    def install_modpack(self) -> None:
        info = self._selected_modpack
        if info is None:
            return

        label = f"安装整合包 {info.name}"
        isolation = bool(getattr(self.ctx.config, "version_isolation", False))

        def task(worker):
            # Forge / NeoForge 的 installer 是 Java 程序，得先备好 Java
            java_path = None
            if info.loader_key in ("forge", "neoforge"):
                java_path = self._pick_java_path(info.game_version, worker)
                if not java_path:
                    raise RuntimeError(
                        f"安装 {info.loader_label} 需要 Java 运行时，"
                        "请到设置页确认 Java 路径或开启自动下载"
                    )
            report = install_modpack(
                self.ctx.paths,
                self.ctx.api,
                info,
                java_path=java_path,
                isolation=isolation,
                workers=self.ctx.config.download_workers,
                on_phase=worker.report_phase,
                on_progress=worker.report_progress,
                on_line=worker.notify,
            )
            if not report.ok:
                if report.failed:
                    name, detail = report.failed[0]
                    raise RuntimeError(f"{name.display_name}：{detail}")
                if report.game_report is not None and report.game_report.failed:
                    _task, detail = report.game_report.failed[0]
                    raise RuntimeError(detail)
                raise RuntimeError("整合包安装失败，请查看日志")
            return report

        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.status_label.setText(f"{label} …")
        self.install_modpack_button.setEnabled(False)

        worker = self.ctx.run_task(
            label,
            task,
            on_success=lambda report: self._on_modpack_installed(label, report),
            on_error=self._on_install_error,
        )
        worker.progress.connect(self._on_progress)

    def _on_modpack_installed(self, label: str, report) -> None:
        self.progress.setValue(100)
        self.progress.setVisible(False)
        self.status_label.setText(f"{label} 完成")
        self.install_modpack_button.setEnabled(True)
        version_id = report.version_id
        self.ctx.log_line.emit(
            f"[整合包] {label} 完成：版本 {version_id}，{report.summary()}"
        )
        self.ctx.versions_changed.emit()
        self._fill_mc_combo()
        QMessageBox.information(
            self,
            "安装完成",
            f"{label} 已安装完成。\n\n"
            f"版本 ID：{version_id}\n"
            f"{report.summary()}\n\n"
            "在「版本管理」或首页选中该版本即可启动。",
        )

    # ------------------------------------------------------------------
    # 安装执行
    # ------------------------------------------------------------------
    def _declared_java_major(self, version_id: str) -> int | None:
        """拿到版本 JSON 里声明的 Java 需求（唯一权威来源）。"""
        # 本地已安装则直接读
        try:
            version = load_version(self.ctx.paths, version_id)
            if version.java_major:
                return version.java_major
        except Exception:  # noqa: BLE001 - 未安装属正常情况
            pass

        # 未安装则向元数据 API 查询
        try:
            summary = self.ctx.api.find_version(version_id)
            if summary is not None:
                data = self.ctx.api.fetch_version_json(summary)
                declared = (data.get("javaVersion") or {}).get("majorVersion")
                if declared:
                    return int(declared)
        except Exception:  # noqa: BLE001
            pass
        return None

    def _pick_java_path(self, game_version: str, worker=None) -> str | None:
        """为「运行安装器」准备 Java，缺则自动下载。

        Forge / NeoForge 安装器本身是用 Java 写的，必须先有 Java 才能跑。
        """
        from core.java_runtime import JavaRuntimeManager, prepare_java

        manual = (self.ctx.config.java_path or "").strip()
        if manual and Path(manual).is_file():
            return manual

        declared = self._declared_java_major(game_version)
        required = required_java_major(game_version, declared)
        component = None
        try:
            component = load_version(self.ctx.paths, game_version).java_component
        except Exception:  # noqa: BLE001
            pass

        manager = JavaRuntimeManager(self.ctx.paths.runtime_dir)
        plan = prepare_java(
            manager,
            required_major=required,
            component_name=component,
            allow_download=bool(getattr(self.ctx.config, "auto_download_java", True)),
            log=(worker.notify if worker is not None else None),
        )
        return str(plan.runtime.path) if plan.runtime else None

    def _run_install(self, version_id: str, label: str, loader: tuple[str, str] | None = None) -> None:
        ctx = self.ctx

        def task(worker):
            target_version = version_id

            if loader is not None:
                loader_key, loader_version = loader
                provider = get_provider(loader_key)
                java_path = self._pick_java_path(version_id, worker)
                target_version = provider.install(
                    ctx.paths,
                    version_id,
                    loader_version,
                    java_path=java_path,
                    on_phase=worker.report_phase,
                    on_line=worker.notify,
                )

            worker.report_phase("下载游戏文件")
            installer = VersionInstaller(
                ctx.paths,
                ctx.api,
                workers=ctx.config.download_workers,
                on_phase=worker.report_phase,
                on_progress=worker.report_progress,
            )
            report = installer.install(target_version)
            if not report.ok:
                detail = report.failed[0][1] if report.failed else "未知错误"
                raise RuntimeError(detail)
            return target_version, report

        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.status_label.setText(f"{label} …")

        worker = ctx.run_task(
            label,
            task,
            on_success=lambda result: self._on_install_done(label, result),
            on_error=self._on_install_error,
        )
        worker.progress.connect(self._on_progress)

    def _on_progress(self, done_files: int, total_files: int, done_bytes: int, total_bytes: int, msg: str) -> None:
        if total_bytes > 0:
            percent = int(done_bytes * 100 / total_bytes)
        elif total_files > 0:
            percent = int(done_files * 100 / total_files)
        else:
            percent = 0
        self.progress.setValue(min(100, max(0, percent)))
        self.status_label.setText(f"{msg}   {done_files}/{total_files} 个文件")

    def _on_install_done(self, label: str, result) -> None:
        self.progress.setValue(100)
        self.progress.setVisible(False)
        version_id = result[0] if isinstance(result, tuple) else result
        self.status_label.setText(f"{label} 完成")
        self.ctx.log_line.emit(f"[下载] {label} 完成，版本 ID：{version_id}")
        self.ctx.versions_changed.emit()
        self._fill_mc_combo()
        QMessageBox.information(self, "安装完成", f"{label} 已安装完成。\n版本 ID：{version_id}")

    def _on_install_error(self, message: str) -> None:
        self.progress.setVisible(False)
        self.status_label.setText("安装失败")
        QMessageBox.critical(self, "安装失败", self._humanize_error(message))

    @staticmethod
    def _humanize_error(message: str) -> str:
        """把底层异常翻译成用户能看懂、知道怎么办的提示。

        直接把 `ConnectionResetError(10054, ...)` 这样的原始堆栈怼给用户，
        等于告诉小白「这软件坏了，卸载吧」。绝大多数安装失败都是网络问题，
        且换个源或稍后再试就能解决 —— 必须把「下一步做什么」写出来。
        """
        text = message or ""

        if "10054" in text or "Connection aborted" in text or "ConnectionReset" in text:
            return (
                "网络连接被中断了。\n\n"
                "这通常是镜像节点临时抖动，再试一次往往就能成功。\n"
                "如果反复出现，可到「设置 → 下载源」切换源后重试。"
            )
        if "429" in text or "Too Many Requests" in text:
            return (
                "下载源暂时限流了（请求太频繁）。\n\n"
                "等一分钟左右再试即可；也可以切换下载源后立即重试。"
            )
        if "403" in text or "Forbidden" in text:
            return (
                "下载源拒绝了本次请求。\n\n"
                "可到「设置 → 下载源」切换源后重试。"
            )
        if "timed out" in text or "Timeout" in text or "超时" in text:
            return (
                "网络请求超时了。\n\n"
                "请检查网络连接后重试；也可以切换下载源。"
            )
        if "不在 Mojang 版本清单中" in text:
            return (
                f"找不到版本 {text.split('版本 ')[-1].split(' ')[0]}。\n\n"
                "它可能已下架或名称有误，请在「下载中心」重新选择。"
            )
        return message
