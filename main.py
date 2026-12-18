"""MC 启动器入口。

直接运行：
    <python> main.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core import ConfigStore  # noqa: E402
from core import __version__ as CORE_VERSION  # noqa: E402
from ui.appicon import build_app_icon  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.theme import stylesheet  # noqa: E402


def main() -> int:
    if sys.platform == "win32":
        # 让任务栏正确分组并显示自定义图标
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "MCLauncher.Desktop.1"
            )
        except Exception:  # noqa: BLE001
            pass

    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("MC 启动器")
    app.setApplicationDisplayName("MC 启动器")
    app.setOrganizationName("MCLauncher")
    app.setApplicationVersion(CORE_VERSION)
    app.setStyleSheet(stylesheet())
    app.setWindowIcon(build_app_icon())

    store = ConfigStore()
    window = MainWindow(store)
    window.show()

    # 首次运行时把「游戏装到哪个盘」摆到用户面前。
    # 用 singleShot 是为了等窗口先画出来，否则提示框会抢在界面之前弹出，
    # 看起来像启动失败。
    QTimer.singleShot(200, window.maybe_ask_game_dir)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
