"""内存滑块回归：互锁（-Xms 不得超过 -Xmx）与 GB 格式化。

背景 bug：两条滑块各自为政，最大内存拖到 512、初始内存停在 8192 时，
会生成 -Xms8192M -Xmx512M，JVM 直接拒绝启动：
    Initial heap size set to a larger value than the maximum heap size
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

from PySide6.QtWidgets import QApplication  # noqa: E402

from core import ConfigStore  # noqa: E402
from ui.context import AppContext  # noqa: E402
from ui.pages.settings import SettingsPage  # noqa: E402

failures: list[str] = []


def check(label: str, ok: bool) -> None:
    print(f"  [{'OK ' if ok else 'FAIL'}] {label}")
    if not ok:
        failures.append(label)


# --------------------------------------------------------------------
# 1. 格式化
# --------------------------------------------------------------------
print("=" * 62)
print("  1. 内存格式化")
print("=" * 62)
cases = [
    (512, "512 MB"),
    (1024, "1024 MB（1 GB）"),
    (2048, "2048 MB（2 GB）"),
    (5632, "5632 MB（5.5 GB）"),
    (16384, "16384 MB（16 GB）"),
    (256, "256 MB"),
]
for mb, want in cases:
    got = SettingsPage._format_memory(mb)
    check(f"{mb:>6} -> {got}", got == want)

# --------------------------------------------------------------------
# 2. 互锁：把最大内存拖到比初始内存小
# --------------------------------------------------------------------
print()
print("=" * 62)
print("  2. 互锁：最大内存调小 → 初始内存跟着降")
print("=" * 62)

app = QApplication.instance() or QApplication(sys.argv)
tmp = Path(tempfile.mkdtemp(prefix="mc-mem-"))
ctx = AppContext(ConfigStore(tmp))

# 正常起点：max 4096 / min 512
ctx.config.max_memory_mb = 4096
ctx.config.min_memory_mb = 512
page = SettingsPage(ctx)
page._load_values()

# 用户把最大内存拖到 512 → 初始内存必须被拽下来
page._apply_max_memory(512)
check(
    f"max=512 后 min={ctx.config.min_memory_mb}（期望 512）",
    ctx.config.min_memory_mb == 512,
)

# 恢复 max=4096，再把 min 拖到 8192 → 必须按在 4096 上
page._apply_max_memory(4096)
page._apply_min_memory(8192)
check(
    f"min 拖到 8192 被按在 {ctx.config.min_memory_mb}（期望 4096）",
    ctx.config.min_memory_mb == 4096,
)

# 滑块位置也同步（不能显示一个值、存另一个值）
check(
    f"min 滑块位置 = {page.min_mem_slider.value()}（期望 4096）",
    page.min_mem_slider.value() == 4096,
)

# 标签格式化生效
check(
    f"max 标签 = {page.max_mem_label.text()!r}",
    "GB" in page.max_mem_label.text(),
)

# --------------------------------------------------------------------
# 3. 旧配置兜底：手改配置文件成 Xms > Xmx，加载时修正
# --------------------------------------------------------------------
print()
print("=" * 62)
print("  3. 加载旧/坏配置时兜底")
print("=" * 62)

ctx.config.max_memory_mb = 1024
ctx.config.min_memory_mb = 8192  # 坏数据
page._load_values()
check(
    f"坏配置加载后 min={ctx.config.min_memory_mb}（期望 ≤ 1024）",
    ctx.config.min_memory_mb <= 1024,
)

print()
print("=" * 62)
if failures:
    print("  发现问题：")
    for item in failures:
        print(f"    - {item}")
    sys.exit(1)
print("  全部通过 ✓")
