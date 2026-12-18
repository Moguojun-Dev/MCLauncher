"""设置页面：游戏目录、下载源、Java、内存与登录配置。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core import (
    default_game_dir,
    describe_free_space,
    probe_java,
    recommend_game_dir,
    scan_bundled_runtimes,
    scan_java_runtimes,
)
from core.mojang import SOURCES

from ..context import AppContext
from ..theme import PALETTE
from ..widgets import Card, PageHeader
from ..widgets.common import divider


class SettingsPage(QWidget):
    """启动器配置。"""

    def __init__(self, ctx: AppContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._build_ui()
        self._load_values()
        QTimer.singleShot(300, self.rescan_java)

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 20, 22, 16)
        outer.setSpacing(14)

        header = PageHeader("设置", "配置游戏目录、下载源、Java 运行时与启动参数。")
        outer.addWidget(header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(14)

        layout.addWidget(self._build_game_card())
        layout.addWidget(self._build_java_card())
        layout.addWidget(self._build_memory_card())
        layout.addWidget(self._build_auth_card())
        layout.addStretch(1)

        from core import __version__

        version_label = QLabel(f"MCLauncher v{__version__}")
        version_label.setObjectName("Hint")
        version_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        layout.addWidget(version_label)

        scroll.setWidget(container)
        outer.addWidget(scroll, 1)

    def _row(self, parent_layout, label_text: str, widget) -> None:
        row = QHBoxLayout()
        label = QLabel(label_text)
        label.setMinimumWidth(96)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(label)
        if isinstance(widget, QHBoxLayout):
            row.addLayout(widget, 1)
        else:
            row.addWidget(widget, 1)
        parent_layout.addLayout(row)

    # ---- 游戏目录 -----------------------------------------------------
    def _build_game_card(self) -> QWidget:
        card = Card()
        body = card.body()

        title = QLabel("游戏与下载")
        title.setObjectName("SectionTitle")
        body.addWidget(title)

        dir_row = QHBoxLayout()
        self.game_dir_edit = QLineEdit()
        self.game_dir_edit.setPlaceholderText(f"留空则自动使用：{default_game_dir()}")
        self.game_dir_browse = QPushButton("浏览…")
        self.game_dir_reset = QPushButton("自动选择")
        self.game_dir_reset.setToolTip(
            "交给启动器挑一个空间充裕的非系统盘。\n"
            "游戏本体、资源文件与 Java 运行时加起来动辄数 GB，"
            "放在系统盘容易把 C 盘吃满。"
        )
        dir_row.addWidget(self.game_dir_edit, 1)
        dir_row.addWidget(self.game_dir_browse)
        dir_row.addWidget(self.game_dir_reset)
        self._row(body, "游戏目录", dir_row)

        # 当前实际落盘位置 + 剩余空间，让用户一眼看清装在哪、够不够
        self.game_dir_info = QLabel()
        self.game_dir_info.setObjectName("Hint")
        self.game_dir_info.setWordWrap(True)
        body.addWidget(self.game_dir_info)

        source_row = QHBoxLayout()
        self.source_combo = QComboBox()
        # 「自动」放最前：BMCLAPI 现在会 302 到签名 CDN，各运营商差异很大，
        # 写死一个源总有人下不动，实测一下反而最稳。
        self.source_combo.addItem("自动选择（实测延迟，推荐）", "auto")
        for key, source in SOURCES.items():
            self.source_combo.addItem(source.label, key)
        self.source_combo.setMinimumWidth(240)
        source_row.addWidget(self.source_combo)
        source_row.addStretch(1)
        self._row(body, "下载源", source_row)

        workers_row = QHBoxLayout()
        self.workers_spin = QSpinBox()
        self.workers_spin.setRange(4, 32)
        self.workers_spin.setSuffix(" 个并发")
        self.workers_spin.setMinimumWidth(120)
        workers_row.addWidget(self.workers_spin)
        workers_row.addStretch(1)
        self._row(body, "下载并发", workers_row)

        opt_row = QHBoxLayout()
        self.isolation_check = QCheckBox("开启版本隔离（每个版本使用独立的存档与配置目录）")
        opt_row.addWidget(self.isolation_check)
        opt_row.addStretch(1)
        self._row(body, "", opt_row)

        legacy_row = QHBoxLayout()
        self.legacy_check = QCheckBox(
            "远古版本自动优化（1.12 及更早：自动收紧内存、切换单线程 GC、降低画质键）"
        )
        self.legacy_check.setToolTip(
            "针对 b1.x ~ 1.12 的老版本：\n"
            "· 堆内存自动压到 2048MB（老版本堆越大 GC 停顿越长）\n"
            "· GC 换成 SerialGC（单线程收集，停顿最短）\n"
            "· 启动前钳制 options.txt：渲染距离 ≤6、关平滑光照、开 VBO\n"
            "· 只往省资源的方向改，首次修改前会备份 options.txt.bak"
        )
        legacy_row.addWidget(self.legacy_check)
        legacy_row.addStretch(1)
        self._row(body, "", legacy_row)

        hint = QLabel(
            "「自动选择」会在启动时实测各源延迟并择优。\n"
            "下载遇到 403/429 会自动降温重试，连接断流会从断点续传，不必从头再来。"
        )
        hint.setObjectName("Hint")
        body.addWidget(hint)

        self.game_dir_browse.clicked.connect(self._browse_game_dir)
        self.game_dir_reset.clicked.connect(self._reset_game_dir)
        self.game_dir_edit.editingFinished.connect(self._apply_game_dir)
        self.source_combo.currentIndexChanged.connect(self._apply_source)
        self.workers_spin.valueChanged.connect(self._apply_workers)
        self.isolation_check.toggled.connect(self._apply_isolation)

        return card

    def _refresh_game_dir_info(self) -> None:
        """显示当前生效的目录及其所在卷剩余空间。"""
        root = self.ctx.paths.root
        self.game_dir_info.setText(f"当前实际使用：{root}\n{describe_free_space(root)}")

    # ---- Java ---------------------------------------------------------
    def _build_java_card(self) -> QWidget:
        card = Card()
        body = card.body()

        title = QLabel("Java 运行时")
        title.setObjectName("SectionTitle")
        body.addWidget(title)

        java_row = QHBoxLayout()
        self.java_edit = QLineEdit()
        self.java_edit.setPlaceholderText("留空则按版本需求自动匹配")
        self.java_browse = QPushButton("浏览…")
        self.java_rescan = QPushButton("重新扫描")
        java_row.addWidget(self.java_edit, 1)
        java_row.addWidget(self.java_browse)
        java_row.addWidget(self.java_rescan)
        self._row(body, "指定 Java", java_row)

        body.addWidget(divider())

        detected_label = QLabel("检测到的运行时")
        detected_label.setObjectName("Hint")
        body.addWidget(detected_label)

        self.java_info = QLabel("正在扫描…")
        self.java_info.setObjectName("Mono")
        self.java_info.setWordWrap(True)
        self.java_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        body.addWidget(self.java_info)

        hint = QLabel(
            "不同游戏版本需要不同的 Java：1.16 及以下需要 Java 8，"
            "1.17~1.20.4 需要 Java 17，1.20.5 及以上需要 Java 21，26.x 需要 Java 25。"
        )
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        body.addWidget(hint)

        body.addWidget(divider())

        self.auto_java_check = QCheckBox("本机缺少所需 Java 时，自动下载官方运行时到游戏目录")
        self.auto_java_check.setToolTip(
            "开启后无需手动安装 Java。运行时会下载到 .minecraft/runtime/，"
            "不修改系统环境，也不需要管理员权限。"
        )
        body.addWidget(self.auto_java_check)

        auto_hint = QLabel(
            "强烈建议保持开启。关闭后遇到缺失的 Java 只能手动指定，"
            "这是最常见的「启动器打不开游戏」的原因。"
        )
        auto_hint.setObjectName("Hint")
        auto_hint.setWordWrap(True)
        body.addWidget(auto_hint)

        self.java_browse.clicked.connect(self._browse_java)
        self.java_rescan.clicked.connect(self.rescan_java)
        self.java_edit.editingFinished.connect(self._apply_java)
        self.auto_java_check.toggled.connect(self._apply_auto_java)
        self.legacy_check.toggled.connect(self._apply_legacy_optimize)

        return card

    def _apply_auto_java(self, checked: bool) -> None:
        self.ctx.config.auto_download_java = bool(checked)
        self.ctx.save_config()

    def _apply_legacy_optimize(self, checked: bool) -> None:
        self.ctx.config.legacy_optimize = bool(checked)
        self.ctx.save_config()

    # ---- 内存 ---------------------------------------------------------
    @staticmethod
    def _format_memory(mb: int) -> str:
        """内存数值格式化：1024 及以上附注 GB，避免「5632 MB」这种读不出大小的数。"""
        if mb >= 1024:
            gb = mb / 1024
            text = f"{gb:g}".rstrip("0").rstrip(".") if gb != int(gb) else str(int(gb))
            return f"{mb} MB（{text} GB）"
        return f"{mb} MB"

    @staticmethod
    def _physical_memory_mb() -> int:
        """读取物理内存总量（读取失败时返回 0，界面隐藏建议行）。"""
        try:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
                return int(stat.ullTotalPhys // (1024 * 1024))
        except Exception:  # noqa: BLE001 - 非 Windows 或读取失败都不致命
            pass
        return 0

    def _build_memory_card(self) -> QWidget:
        card = Card()
        body = card.body()

        title = QLabel("内存与窗口")
        title.setObjectName("SectionTitle")
        body.addWidget(title)

        max_row = QHBoxLayout()
        self.max_mem_slider = QSlider(Qt.Orientation.Horizontal)
        self.max_mem_slider.setRange(512, 32768)
        self.max_mem_slider.setSingleStep(512)
        self.max_mem_slider.setPageStep(1024)
        self.max_mem_label = QLabel()
        self.max_mem_label.setMinimumWidth(120)
        self.max_mem_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        max_row.addWidget(self.max_mem_slider, 1)
        max_row.addWidget(self.max_mem_label)
        self._row(body, "最大内存", max_row)

        min_row = QHBoxLayout()
        self.min_mem_slider = QSlider(Qt.Orientation.Horizontal)
        self.min_mem_slider.setRange(256, 8192)
        self.min_mem_slider.setSingleStep(256)
        self.min_mem_label = QLabel()
        self.min_mem_label.setMinimumWidth(120)
        self.min_mem_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        min_row.addWidget(self.min_mem_slider, 1)
        min_row.addWidget(self.min_mem_label)
        self._row(body, "初始内存", min_row)

        # 物理内存建议：告诉用户机器有多大、给多少合适。
        # JVM 要求初始堆 ≤ 最大堆，两条滑块互锁在 _apply_* 里做。
        total_mb = self._physical_memory_mb()
        if total_mb:
            suggest = max(2048, min(8192, total_mb // 4))
            self.memory_hint = QLabel(
                f"物理内存 {self._format_memory(total_mb)}，"
                f"建议最大内存 {self._format_memory(suggest)}"
                f"（初始内存不能大于最大内存）"
            )
            self.memory_hint.setObjectName("Hint")
            body.addWidget(self.memory_hint)

        size_row = QHBoxLayout()
        self.width_spin = QSpinBox()
        self.width_spin.setRange(640, 7680)
        self.width_spin.setSingleStep(10)
        self.height_spin = QSpinBox()
        self.height_spin.setRange(480, 4320)
        self.height_spin.setSingleStep(10)
        size_row.addWidget(self.width_spin)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.height_spin)
        size_row.addStretch(1)
        self._row(body, "窗口尺寸", size_row)

        self.max_mem_slider.valueChanged.connect(self._apply_max_memory)
        self.min_mem_slider.valueChanged.connect(self._apply_min_memory)
        self.width_spin.valueChanged.connect(self._apply_window_size)
        self.height_spin.valueChanged.connect(self._apply_window_size)

        return card

    # ---- 登录 ---------------------------------------------------------
    def _build_auth_card(self) -> QWidget:
        card = Card()
        body = card.body()

        title = QLabel("微软登录")
        title.setObjectName("SectionTitle")
        body.addWidget(title)

        self.client_id_edit = QLineEdit()
        self.client_id_edit.setPlaceholderText("留空使用内置的公共客户端 ID")
        self._row(body, "客户端 ID", self.client_id_edit)

        hint = QLabel(
            "如果你在 Azure 上注册了自己的应用，可以把应用 ID 填在这里。\n"
            "留空则使用开源启动器通用的公共客户端 ID。"
        )
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        body.addWidget(hint)

        self.client_id_edit.editingFinished.connect(self._apply_client_id)
        return card

    # ------------------------------------------------------------------
    # 读取与写入
    # ------------------------------------------------------------------
    def _load_values(self) -> None:
        config = self.ctx.config

        self.game_dir_edit.setText(config.game_dir or "")
        self._refresh_game_dir_info()

        index = self.source_combo.findData(config.download_source)
        if index >= 0:
            self.source_combo.setCurrentIndex(index)

        self.workers_spin.setValue(config.download_workers)
        self.isolation_check.setChecked(bool(config.version_isolation))
        self.legacy_check.setChecked(bool(getattr(config, "legacy_optimize", True)))

        self.java_edit.setText(config.java_path or "")
        self.auto_java_check.setChecked(bool(getattr(config, "auto_download_java", True)))

        # 配置可能来自旧版本甚至手改过，加载时兜底做一次互锁
        max_mb = max(512, int(config.max_memory_mb))
        min_mb = min(max(256, int(config.min_memory_mb)), max_mb)
        config.max_memory_mb = max_mb
        config.min_memory_mb = min_mb
        self.max_mem_slider.blockSignals(True)
        self.max_mem_slider.setValue(max_mb)
        self.max_mem_label.setText(self._format_memory(max_mb))
        self.min_mem_slider.blockSignals(True)
        self.min_mem_slider.setValue(min_mb)
        self.min_mem_label.setText(self._format_memory(min_mb))
        self.max_mem_slider.blockSignals(False)
        self.min_mem_slider.blockSignals(False)

        self.width_spin.setValue(int(config.window_width))
        self.height_spin.setValue(int(config.window_height))

        from core.auth.microsoft import DEFAULT_CLIENT_ID

        self.client_id_edit.setText(
            "" if config.ms_client_id == DEFAULT_CLIENT_ID else config.ms_client_id
        )

    def _browse_game_dir(self) -> None:
        current = self.game_dir_edit.text().strip() or str(self.ctx.paths.root)
        chosen = QFileDialog.getExistingDirectory(self, "选择游戏目录", current)
        if chosen:
            self.game_dir_edit.setText(chosen)
            self._apply_game_dir()

    def prompt_game_dir(self) -> None:
        """从主窗口跳过来时调用：聚焦输入框并打开目录选择器。"""
        self.game_dir_edit.setFocus()
        self._browse_game_dir()

    def _reset_game_dir(self) -> None:
        """交给启动器重新挑一个目录（优先非系统盘）。"""
        recommended = recommend_game_dir()
        self.game_dir_edit.setText(str(recommended))
        self._apply_game_dir()

    def _apply_game_dir(self) -> None:
        text = self.game_dir_edit.text().strip()
        if text and not Path(text).exists():
            confirm = QMessageBox.question(
                self,
                "目录不存在",
                f"目录 {text} 不存在，是否创建？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if confirm != QMessageBox.StandardButton.Yes:
                self.game_dir_edit.setText(self.ctx.config.game_dir or "")
                return
            try:
                Path(text).mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                QMessageBox.warning(self, "无法创建目录", str(exc))
                return

        self.ctx.config.game_dir = text
        # 用户已经就目录做过决定，之后不再自动改道
        self.ctx.config.game_dir_confirmed = True
        self.ctx.apply_config()
        self._refresh_game_dir_info()
        self.ctx.log_line.emit(f"[设置] 游戏目录已切换为 {self.ctx.paths.root}")

    def _apply_source(self, _index: int) -> None:
        key = self.source_combo.currentData()
        if not key:
            return
        self.ctx.config.download_source = key
        self.ctx.apply_config()
        if key == "auto":
            self.ctx.log_line.emit("[设置] 下载源改为自动选择（每次启动实测一次延迟）")
            return
        self.ctx.log_line.emit(f"[设置] 下载源已切换为 {SOURCES[key].label}")

    def _apply_workers(self, value: int) -> None:
        self.ctx.config.download_workers = int(value)
        self.ctx.save_config()

    def _apply_isolation(self, checked: bool) -> None:
        self.ctx.config.version_isolation = bool(checked)
        self.ctx.save_config()

    def _apply_java(self) -> None:
        text = self.java_edit.text().strip()
        if text:
            runtime = probe_java(text)
            if runtime is None:
                QMessageBox.warning(
                    self, "无法使用", f"无法从 {text} 读取 Java 版本，请确认路径指向 java.exe。"
                )
                return
            self.ctx.log_line.emit(f"[设置] 已指定 Java：{runtime}")
        self.ctx.config.java_path = text
        self.ctx.save_config()

    def _browse_java(self) -> None:
        filter_text = "Java 可执行文件 (java.exe java)" if Path("/").anchor else "所有文件 (*)"
        chosen, _ = QFileDialog.getOpenFileName(self, "选择 java 可执行文件", "", filter_text)
        if chosen:
            self.java_edit.setText(chosen)
            self._apply_java()

    def rescan_java(self) -> None:
        self.java_info.setText("正在扫描…")

        def task(worker):
            bundled = scan_bundled_runtimes(self.ctx.paths.runtime_dir)
            system = scan_java_runtimes()
            merged = []
            seen = set()
            for runtime in bundled + system:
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
            on_success=self._on_java_scanned,
            quiet=True,
            show_progress=False,
        )

    def _on_java_scanned(self, runtimes) -> None:
        if not runtimes:
            self.java_info.setText("未检测到任何 Java 运行时。\n请安装 Java 后点击「重新扫描」，或手动指定路径。")
            return
        lines = [f"Java {r.major:<3} · {r.version:<16} · {r.vendor}" for r in runtimes]
        self.java_info.setText("\n".join(lines))

    def _apply_max_memory(self, value: int) -> None:
        rounded = max(512, int(round(value / 512.0) * 512))
        self.max_mem_label.setText(self._format_memory(rounded))
        self.ctx.config.max_memory_mb = rounded
        # 互锁：最大内存被调小后，初始内存不能还停留在更大的值上，
        # 否则 -Xms > -Xmx，JVM 会直接拒绝启动
        # （Initial heap size set to a larger value than the maximum heap size）。
        if self.ctx.config.min_memory_mb > rounded:
            self.ctx.config.min_memory_mb = rounded
            self.min_mem_slider.blockSignals(True)
            self.min_mem_slider.setValue(rounded)
            self.min_mem_slider.blockSignals(False)
            self.min_mem_label.setText(self._format_memory(rounded))
        self.ctx.save_config()

    def _apply_min_memory(self, value: int) -> None:
        rounded = max(256, int(round(value / 256.0) * 256))
        # 互锁：初始内存想超过最大内存时，把它按在最大内存上
        max_mb = int(self.ctx.config.max_memory_mb)
        if rounded > max_mb:
            rounded = max_mb
            self.min_mem_slider.blockSignals(True)
            self.min_mem_slider.setValue(max_mb)
            self.min_mem_slider.blockSignals(False)
        self.min_mem_label.setText(self._format_memory(rounded))
        self.ctx.config.min_memory_mb = rounded
        self.ctx.save_config()

    def _apply_window_size(self, _value: int) -> None:
        self.ctx.config.window_width = int(self.width_spin.value())
        self.ctx.config.window_height = int(self.height_spin.value())
        self.ctx.save_config()

    def _apply_client_id(self) -> None:
        from core.auth.microsoft import DEFAULT_CLIENT_ID

        text = self.client_id_edit.text().strip()
        self.ctx.config.ms_client_id = text or DEFAULT_CLIENT_ID
        self.ctx.save_config()
