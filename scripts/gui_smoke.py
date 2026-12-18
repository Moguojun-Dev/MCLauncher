"""GUI 冒烟测试：真实创建主窗口，短暂显示后自动退出。

用于确认界面在无人操作的情况下也能正常构建与销毁。
"""

from __future__ import annotations

import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core import ConfigStore  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.theme import stylesheet  # noqa: E402


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("MC 启动器")
    app.setStyleSheet(stylesheet())

    store = ConfigStore()
    window = MainWindow(store)
    window.show()

    print(f"[OK] 主窗口已创建，尺寸 {window.width()}x{window.height()}")
    print(f"[OK] 页面数量：{window.stack.count()}")
    print(f"[OK] 游戏目录：{window.ctx.paths.root}")
    print(f"[OK] 下载源：{window.ctx.config.download_source}")
    print(f"[OK] 已安装版本数：{len(window.ctx.paths.installed_versions())}")

    # 2.5 秒后自动退出，避免留下一个需要手动关闭的窗口
    QTimer.singleShot(2500, app.quit)
    code = app.exec()
    print(f"[OK] 界面正常退出，退出码 {code}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
