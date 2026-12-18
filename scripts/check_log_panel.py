"""日志面板回归：级别解析、过滤、崩溃预警、定位。

用真实 Minecraft / Forge 日志样本喂给 LogPanel，
验证「崩溃前兆一眼看到」这条验收标准。
"""

from __future__ import annotations

import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

from ui.theme import stylesheet  # noqa: E402
from ui.widgets.log_panel import LogPanel, _find_crash_report, _parse_level  # noqa: E402

failures: list[str] = []


def check(label: str, ok: bool) -> None:
    print(f"  [{'OK ' if ok else 'FAIL'}] {label}")
    if not ok:
        failures.append(label)


# --------------------------------------------------------------------
# 1. 级别解析
# --------------------------------------------------------------------
print("=" * 62)
print("  1. 日志级别解析（真实格式样本）")
print("=" * 62)

samples = [
    ("[10:18:15] [Render thread/INFO]: Setting user: Steve", "INFO"),
    ("[10:18:16] [main/WARN]: Mod not loaded", "WARN"),
    ("[10:18:17] [main/ERROR] [mixin/]: Mixin apply failed", "ERROR"),
    ("[10:18:18] [WorkerMain/FATAL]: Exception in thread", "ERROR"),
    ("[启动器] 游戏进程已启动（PID 1234）", "INFO"),
    ("    at java.base/java.lang.ClassLoader.loadClass(ClassLoader.java:525)", "STACK"),
    ("Caused by: java.lang.ClassNotFoundException: net.minecraftforge", "STACK"),
    ("... 3 more", "STACK"),
]
for line, want in samples:
    level, _ = _parse_level(line)
    check(f"{level:<6} <- {line[:52]}", level == want)

# 堆栈行跟在 INFO 后的降级处理：仍识别为 STACK（错误上下文）
level, _ = _parse_level("        at com.example.Foo.bar(Foo.java:1)")
check(f"缩进堆栈行识别: {level}", level == "STACK")

# --------------------------------------------------------------------
# 2. 崩溃报告路径提取
# --------------------------------------------------------------------
print()
print("=" * 62)
print("  2. 崩溃报告路径提取")
print("=" * 62)

line = (
    "Time: 2026-10-24 10:18:20\n"
    "Description: Initializing game\n\n"
)
report_line = (
    "The game crashed whilst initializing game"
)
path_line = (
    "[main/INFO]: Crash report saved to: C://Users//me//AppData//Roaming//.minecraft//crash-reports//crash-2026-10-24_10.18.20-client.txt"
)
crash = _find_crash_report(path_line)
check(f"提取到崩溃报告: {crash}", crash is not None and "crash-2026" in crash)
check("普通行不误报", _find_crash_report("[INFO]: Loaded 5000 recipes") is None)

# --------------------------------------------------------------------
# 3. 面板行为：预警横幅 / 过滤 / 定位
# --------------------------------------------------------------------
print()
print("=" * 62)
print("  3. 面板行为")
print("=" * 62)

app = QApplication.instance() or QApplication(sys.argv)
app.setStyleSheet(stylesheet())

panel = LogPanel("运行日志")

# 喂一段真实感日志流
game_lines = [
    "[10:18:15] [main/INFO]: Loading Minecraft 1.20.1 with Java 21",
    "[10:18:16] [main/INFO]: Loading for Forge 47.4.0",
    "[10:18:17] [main/INFO]: Found 12 mods",
    "[10:18:18] [main/WARN]: Mod file some-mod.jar is missing dependencies",
    "[10:18:19] [main/ERROR]: Failed to initialize mod 'some-mod'",
    "org.spongepowered.asm.mixin.transformer.throwables.MixinTransformerError",
    "    at org.spongepowered.asm.mixin.transformer.MixinTransformer.apply(MixinTransformer.java:1000)",
    "Caused by: java.lang.ClassNotFoundException: com.example.SomeClass",
    "[10:18:20] [main/INFO]: Crash report saved to: C://fake//.minecraft//crash-reports//crash-2026-10-24-client.txt",
]
panel.append("\n".join(game_lines))

check("横幅已显示（崩溃报告路径）", panel.crash_banner.isVisibleTo(panel))
check("横幅文案含「崩溃报告」", "崩溃报告" in panel.crash_banner.text())
check("错误计数 = 1 条 ERROR 行", panel._error_count == 1)
check("「定位首个错误」按钮出现", panel.locate_button.isVisibleTo(panel))
# appendHtml 会复用初始空块，所以 blockCount() 恰好等于已渲染行数
check("渲染块数 = 全部行数（默认过滤器）", panel.view.blockCount() == len(game_lines))

# 切到「仅警告与错误」：WARN + ERROR + 2 条堆栈行（异常类名行无级别标记，算 INFO 被过滤）
panel.filter_combo.setCurrentIndex(1)
filtered_blocks = panel.view.blockCount()
check(f"过滤后只剩警告/错误/堆栈（{filtered_blocks} 块）", filtered_blocks == 4)

# 切回全部
panel.filter_combo.setCurrentIndex(0)
check("切回全部恢复完整视图", panel.view.blockCount() == len(game_lines))

# 定位首个错误：光标应落在 ERROR 行
panel._locate_first_error()
cursor_text = panel.view.textCursor().block().text()
check(f"定位到错误行: {cursor_text[:40]}", "Failed to initialize" in cursor_text)

# 清空后状态归零
panel.clear()
check("清空后横幅隐藏", not panel.crash_banner.isVisibleTo(panel))
check("清空后错误计数归零", panel._error_count == 0)
check("清空后视图为空", panel.view.blockCount() == 1)

# --------------------------------------------------------------------
print()
print("=" * 62)
print("  总结")
print("=" * 62)
if failures:
    print("  发现问题：")
    for item in failures:
        print(f"    - {item}")
    sys.exit(1)
print("  全部通过 ✓")
