"""后台任务线程封装。

界面卡死的唯一原因是把耗时操作放在了主线程。这里统一约定：
凡涉及网络请求、文件下载、进程操作，一律丢进 TaskWorker 执行，
通过 Qt 信号回到主线程刷新界面（跨线程 emit 是安全的，Qt 会自动排队）。
"""

from __future__ import annotations

import threading
import traceback
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal


class TaskWorker(QThread):
    """把一个可调用对象放到后台线程运行。

    回调签名：task_fn(worker) -> Any
    worker 本身会被传入，方便任务内部检查取消状态、发日志。
    """

    # done_files, total_files, done_bytes, total_bytes, message
    progress = Signal(int, int, int, int, str)
    phase = Signal(str)
    message = Signal(str)
    # 通用事件通道：任务内部可以向前端推送结构化事件
    event = Signal(str, object)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, task_fn: Callable[["TaskWorker"], Any], parent: Any = None) -> None:
        super().__init__(parent)
        self._task_fn = task_fn
        self._cancel_event = threading.Event()

    # ---- 供任务内部使用 ----------------------------------------------
    @property
    def cancel_event(self) -> threading.Event:
        return self._cancel_event

    def is_cancelled(self) -> bool:
        return self._cancel_event.is_set()

    def notify(self, text: str) -> None:
        """向界面发一条日志。"""
        self.message.emit(text)

    def emit_event(self, name: str, payload: Any = None) -> None:
        """向前端推送结构化事件（例如设备码登录的用户码）。"""
        self.event.emit(name, payload)

    def report_phase(self, text: str) -> None:
        self.phase.emit(text)

    def report_progress(
        self, done_files: int, total_files: int, done_bytes: int, total_bytes: int, msg: str
    ) -> None:
        self.progress.emit(done_files, total_files, done_bytes, total_bytes, msg)

    # ---- 线程主循环 --------------------------------------------------
    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:  # noqa: D102 - QThread 接口
        try:
            result = self._task_fn(self)
        except Exception as exc:  # noqa: BLE001 - 需要把任何异常都反馈到界面
            detail = str(exc) or exc.__class__.__name__
            self.failed.emit(detail)
            return
        self.succeeded.emit(result)


def human_size(num_bytes: float) -> str:
    """把字节数格式化成易读形式。"""
    if num_bytes <= 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    index = 0
    value = float(num_bytes)
    while value >= 1024 and index < len(units) - 1:
        value /= 1024
        index += 1
    if index == 0:
        return f"{int(value)} {units[index]}"
    return f"{value:.1f} {units[index]}"


def human_speed(bytes_per_second: float) -> str:
    return f"{human_size(bytes_per_second)}/s"
