"""应用上下文：集中管理共享状态与后台任务调度。"""

from __future__ import annotations

import threading
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from core import ConfigStore, GamePaths, LauncherConfig, MojangAPI, SOURCES, get_source, pick_best_source

from .workers import TaskWorker


class AppContext(QObject):
    """全局单例式的共享上下文，各页面通过它通信。"""

    # 数据变更通知
    versions_changed = Signal()
    accounts_changed = Signal()
    config_changed = Signal()

    # 任务状态
    task_started = Signal(str)
    task_finished = Signal(str)
    task_progress = Signal(int, int, int, int, str)
    busy_changed = Signal(bool)
    log_line = Signal(str)

    def __init__(self, store: ConfigStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self.config: LauncherConfig = store.load()
        self.paths = GamePaths(self.config.game_dir or None)
        self._api: MojangAPI | None = None
        self._auto_key: str | None = None
        self._auto_probe_started = False
        self._auto_lock = threading.Lock()
        self._workers: set[TaskWorker] = set()
        self._active_tasks = 0

    # ------------------------------------------------------------------
    # 基础访问
    # ------------------------------------------------------------------
    @property
    def resolved_source_key(self) -> str:
        """把配置里的 ``download_source`` 解析成具体源。

        ``auto`` 表示「实测一下再决定」：BMCLAPI 现在把请求 302 到
        签名 CDN，不同运营商体验差异极大，写死一个源总有人下不动。

        探测放到后台线程做，先用默认源顶着 —— 绝不能让主线程为了
        测速卡三秒，那比下载慢更让人恼火。
        """
        key = (self.config.download_source or "auto").strip().lower()
        if key != "auto":
            return key
        if self._auto_key:
            return self._auto_key
        self._start_auto_probe()
        return "bmclapi"

    def _start_auto_probe(self) -> None:
        with self._auto_lock:
            if self._auto_probe_started:
                return
            self._auto_probe_started = True

        def run() -> None:
            try:
                best = pick_best_source(timeout=(3, 6))
            except Exception:  # noqa: BLE001 - 探测失败就沿用默认源
                best = "bmclapi"
            self._auto_key = best
            label = SOURCES[best].label if best in SOURCES else best
            self.log_line.emit(f"[网络] 自动选择下载源：{label}")

        threading.Thread(target=run, name="source-probe", daemon=True).start()

    @property
    def api(self) -> MojangAPI:
        """按当前下载源获取 API 客户端（源变化时自动重建）。"""
        key = self.resolved_source_key
        if self._api is None or self._api.source.key != key:
            self._api = MojangAPI(
                get_source(key),
                cache_dir=self.store.cache_dir,
            )
        return self._api

    def save_config(self) -> None:
        self.store.save(self.config)

    def apply_config(self) -> None:
        """配置变更后重建依赖对象并广播。"""
        self.paths = GamePaths(self.config.game_dir or None)
        self._api = None
        self._auto_key = None
        self._auto_probe_started = False
        self.save_config()
        self.config_changed.emit()

    def confirm_game_dir(self, directory: str) -> None:
        """记录用户选定的游戏目录，并标记「目录已确认」。

        一旦确认，启动器不会再自动改道 —— 包括用户刻意选择 C 盘的情况。
        我们只负责给出更好默认值与警告，不替用户做最终决定。
        """
        self.config.game_dir = directory
        self.config.game_dir_confirmed = True
        self.apply_config()

    @property
    def auto_picked_game_dir(self) -> bool:
        """当前目录是不是启动器自动挑的（用户还没表态过）。"""
        return bool(getattr(self.paths, "picked_automatically", False))

    # ------------------------------------------------------------------
    # 任务调度
    # ------------------------------------------------------------------
    def run_task(
        self,
        title: str,
        task_fn: Callable[[TaskWorker], Any],
        on_success: Callable[[Any], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        show_progress: bool = True,
        quiet: bool = False,
    ) -> TaskWorker:
        """在后台线程执行任务，并自动接入全局进度显示。

        quiet=True 表示这是后台静默任务（例如扫描 Java），
        不应触发忙碌指示，也不应覆盖状态栏标题。

        返回 worker 便于调用方持有引用（QThread 被 GC 回收会导致崩溃）。
        """
        worker = TaskWorker(task_fn)
        self._workers.add(worker)

        if not quiet:
            self._active_tasks += 1
            self.busy_changed.emit(True)
            self.task_started.emit(title)

        if show_progress:
            worker.progress.connect(self.task_progress.emit)
            if not quiet:
                worker.phase.connect(self.task_started.emit)
        worker.message.connect(self.log_line.emit)

        def _cleanup() -> None:
            self._workers.discard(worker)
            if quiet:
                return
            self._active_tasks = max(0, self._active_tasks - 1)
            self.task_finished.emit(title)
            if self._active_tasks == 0:
                self.busy_changed.emit(False)

        def _ok(result: Any) -> None:
            _cleanup()
            if on_success:
                on_success(result)

        def _fail(message: str) -> None:
            _cleanup()
            self.log_line.emit(f"[错误] {message}")
            if on_error:
                on_error(message)

        worker.succeeded.connect(_ok)
        worker.failed.connect(_fail)
        worker.finished.connect(lambda: self._workers.discard(worker))

        worker.start()
        return worker

    @property
    def is_busy(self) -> bool:
        return self._active_tasks > 0
