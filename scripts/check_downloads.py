"""下载中心回归：启动首载 + 空列表三种状态。

背景 bug：load_manifest 只有「点刷新按钮」和「配置变更」两个触发点，
启动时没人调它 —— 下载中心列表出生就是白板，状态栏还挂着「就绪」。
另一个坑：加载失败只写日志，页面沉默躺平。
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core import ConfigStore  # noqa: E402
from ui.context import AppContext  # noqa: E402
from ui.pages.downloads import DownloadsPage  # noqa: E402

failures: list[str] = []


def check(label: str, ok: bool) -> None:
    print(f"  [{'OK ' if ok else 'FAIL'}] {label}")
    if not ok:
        failures.append(label)


app = QApplication.instance() or QApplication(sys.argv)

# --------------------------------------------------------------------
# 1. 构造页面 → 首载自动触发
# --------------------------------------------------------------------
print("=" * 62)
print("  1. 启动首载")
print("=" * 62)

tmp = Path(tempfile.mkdtemp(prefix="mc-dl-"))
ctx = AppContext(ConfigStore(tmp))
page = DownloadsPage(ctx)

check(
    f"构造后立即进入加载状态（_loading={page._loading}）",
    page._loading is True,
)
check(
    "列表出现「正在获取」占位项",
    page.version_list.count() == 1 and "正在获取" in page.version_list.item(0).text(),
)
check("占位项不可选中", not page.version_list.item(0).flags() & Qt.ItemFlag.ItemIsSelectable)

# 让后台任务真正跑完（缓存命中时很快）
deadline = 15_000_000
while page._loading and deadline > 0:
    app.processEvents()
    deadline -= 1

check(f"任务结束后 _loading=False（实际 {page._loading}）", page._loading is False)
check(
    f"清单加载完成（{len(page._manifest)} 个版本）",
    len(page._manifest) > 100,
)
check(
    "列表渲染了真实版本行",
    page.version_list.count() >= 1
    and "正在获取" not in page.version_list.item(0).text()
    and "失败" not in page.version_list.item(0).text(),
)

# --------------------------------------------------------------------
# 2. 失败状态可见
# --------------------------------------------------------------------
print()
print("=" * 62)
print("  2. 失败状态占位")
print("=" * 62)

page._loading = False
page._manifest = []
page._error = "('Connection aborted.', ConnectionResetError(10054))"
page._render_versions()
text = page.version_list.item(0).text()
check(f"失败占位项可见：{text[:44]}…", "清单获取失败" in text and "刷新" in text)
check("失败占位项为红色", page.version_list.item(0).foreground().color().red() == 255)
check("安装按钮禁用", not page.install_vanilla_button.isEnabled())

print()
print("=" * 62)
if failures:
    print("  发现问题：")
    for item in failures:
        print(f"    - {item}")
    # 等 TaskWorker（QThread）彻底收摊再退出，否则解释器关闭时
    # 有线程还活着，Windows 上会以 0x7F 崩掉 —— 测试明明全过却报错
    deadline = 5_000_000
    while ctx._workers and deadline > 0:
        app.processEvents()
        deadline -= 1
    sys.exit(1)
print("  全部通过 ✓")
deadline = 5_000_000
while ctx._workers and deadline > 0:
    app.processEvents()
    deadline -= 1
sys.exit(0)
