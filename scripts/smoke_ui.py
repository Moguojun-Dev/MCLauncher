"""离屏冒烟：把主窗口渲染成 PNG，用于在无显示器环境下检查界面。

用法：
    <venv>/python scripts/smoke_ui.py [页面序号] [输出.png]

页面序号对应左侧导航：0 首页 1 版本 2 存档 3 下载 4 账户 5 设置
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtGui import QFont, QFontDatabase  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core import ConfigStore, GamePaths  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402
from ui.theme import stylesheet  # noqa: E402


def main() -> int:
    page = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "smoke" / f"page{page}.png"
    out.parent.mkdir(parents=True, exist_ok=True)

    app = QApplication(sys.argv[:1])

    # offscreen 平台自带的字体库是空的，中文会全变成方块。
    # 显式加载系统雅黑，截图才有参考价值。
    for candidate in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyh.ttf"):
        if Path(candidate).is_file():
            QFontDatabase.addApplicationFont(candidate)
            app.setFont(QFont("Microsoft YaHei UI", 9))
            break

    app.setStyleSheet(stylesheet())

    window = MainWindow(ConfigStore())

    # 可选：临时把游戏目录指到别处（只改内存，不写回配置）
    override = os.environ.get("MC_SMOKE_GAME_DIR")
    if override:
        window.ctx.paths = GamePaths(override)
        window.worlds_page.refresh()
    height = int(os.environ.get("MC_SMOKE_H", "800"))
    window.resize(1240, height)
    window.show()
    window._switch_page(page)

    # 下载中心可通过 MC_SMOKE_TAB 指定标签：0 原版 1 加载器 2 整合包
    tab = os.environ.get("MC_SMOKE_TAB")
    downloads = getattr(window, "downloads_page", None)
    if page == 3 and tab is not None and downloads is not None:
        downloads.tabs.setCurrentIndex(int(tab))
        app.processEvents()

    for _ in range(8):
        app.processEvents()

    # 让滚动区域回到顶部，避免截图刚好卡在中间
    worlds = getattr(window, "worlds_page", None)
    if page == 2 and worlds is not None:
        worlds.detail_scroll.verticalScrollBar().setValue(0)
        app.processEvents()
        print(f"存档数: {len(worlds.saves)}")
        for s in worlds.saves:
            print(f"  - {s.name} | {s.version_name} | seed={s.seed}")

    window.grab().save(str(out))
    print(f"已保存: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
