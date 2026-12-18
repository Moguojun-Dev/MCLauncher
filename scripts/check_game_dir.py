"""游戏目录选址的回归测试。

锁死三条容易写错、且错了以后用户极难自行发现的规则：

1. **默认不得落在系统盘** —— 游戏本体 + 资源 + Java 运行时动辄数 GB，
   默认丢到 C 盘会把系统盘吃满，而用户往往等到快满了才发现。
2. **选址必须瞬间完成** —— 早期实现遍历 A~Z 对每个不存在的盘符调
   exists()，每次触发真实设备查询，21 个字母最坏要等一分多钟，
   表现为「启动器打开后卡死」。
3. **关掉首次问询框不能被当成同意** —— 否则用户再也没机会换盘。

运行方式：
    <venv>/Scripts/python.exe scripts/check_game_dir.py
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox  # noqa: E402

from core import ConfigStore, GamePaths, default_game_dir, describe_free_space  # noqa: E402
from core.paths import (  # noqa: E402
    _free_bytes,
    _list_ready_drives,
    _system_drive,
    pick_game_dir,
    recommend_game_dir,
)
from ui.main_window import MainWindow  # noqa: E402
from ui.theme import stylesheet  # noqa: E402

failures: list[str] = []


def section(title: str) -> None:
    print()
    print("=" * 62)
    print(f"  {title}")
    print("=" * 62)


def check_core() -> None:
    section("1. 选址核心逻辑")

    system_drive = _system_drive()
    ready = _list_ready_drives()
    print(f"  系统盘  : {system_drive}:")
    print(f"  已就绪盘: {', '.join(f'{l}:' for l, _ in ready) or '（无）'}")

    start = time.time()
    picked = pick_game_dir()
    cost = time.time() - start
    print(f"  自动选中: {picked}   耗时 {cost:.4f}s")

    # 必须避开系统盘，除非确实没有别的可写盘
    on_system = picked.drive.rstrip(":").upper() == system_drive
    if on_system:
        alternatives = [
            (letter, root)
            for letter, root in ready
            if letter != system_drive and _free_bytes(root) >= 20 * 1024**3
        ]
        if alternatives:
            failures.append(f"存在更合适的盘却选了系统盘：{alternatives}")
            print("  [FAIL] 有其它可用盘，却仍然选了系统盘")
        else:
            print("  [OK ] 无其它可用盘，退回系统盘属合理行为")
    else:
        print("  [OK ] 已避开系统盘")

    # 假死回归：选址必须是毫秒级
    if cost > 1.0:
        failures.append(f"选址耗时异常（{cost:.2f}s），疑似在逐个等待不存在的盘符")
        print(f"  [FAIL] 耗时 {cost:.2f}s 过慢，疑似遍历盘符导致假死")
    else:
        print("  [OK ] 耗时正常（无假死风险）")

    # recommend_game_dir 应与 default 一致（无环境变量时）
    rec = recommend_game_dir()
    if rec != picked:
        failures.append(f"recommend_game_dir()={rec} 与 default_game_dir()={picked} 不一致")
        print(f"  [FAIL] 推荐目录与默认目录不一致：{rec} vs {picked}")
    else:
        print(f"  [OK ] recommend_game_dir() 一致：{rec}")


def check_gamepaths_flags() -> None:
    section("2. 自动 / 手动 目录的区分")

    auto = GamePaths()
    manual = GamePaths(ROOT / "somewhere" / ".minecraft")

    flag_ok = auto.picked_automatically is True
    print(f"  [{'OK ' if flag_ok else 'FAIL'}] GamePaths() 标记为自动: {auto.picked_automatically}")
    if not flag_ok:
        failures.append("GamePaths() 未标记为自动选址")

    flag_ok = manual.picked_automatically is False
    print(f"  [{'OK ' if flag_ok else 'FAIL'}] GamePaths(指定) 标记为手动: {manual.picked_automatically}")
    if not flag_ok:
        failures.append("手动指定的目录被误标为自动选址")

    if str(manual.root) != str(ROOT / "somewhere" / ".minecraft"):
        failures.append("手动指定的路径被改写")
        print(f"  [FAIL] 手动路径被改写：{manual.root}")
    else:
        print(f"  [OK ] 手动路径原样保留：{manual.root}")


def check_free_space_text() -> None:
    section("3. 剩余空间描述")

    system_drive = _system_drive()
    for probe, label in ((f"{system_drive}:/", "系统盘"), (str(GamePaths().root), "选中目录")):
        text = describe_free_space(probe)
        print(f"  {label:<8} {probe:<34} {text}")

    text = describe_free_space(f"{system_drive}:/")
    if "系统盘" not in text:
        failures.append("系统盘的剩余空间描述未给出警示")
        print("  [FAIL] 系统盘描述缺少警示")
    else:
        print("  [OK ] 系统盘会给出警示文案")

    # 不存在的目录也要能算（向上找存在的祖先）
    ghost = describe_free_space(str(GamePaths().root / "not" / "created" / "yet"))
    if "未知" in ghost:
        failures.append(f"不存在的目录无法估算空间：{ghost}")
        print(f"  [FAIL] 不存在的目录估算失败：{ghost}")
    else:
        print(f"  [OK ] 不存在的目录也能估算：{ghost}")


class _DialogRecorder:
    """拦截 QMessageBox，模拟用户在首次问询框里的三种选择。"""

    def __init__(self) -> None:
        self.choice: str | None = None
        self._orig_exec = QMessageBox.exec
        self._orig_clicked = QMessageBox.clickedButton

    def install(self, choice: str | None) -> None:
        self.choice = choice
        recorder = self

        def fake_exec(self):  # noqa: ANN001
            buttons = {b.text(): b for b in self.buttons()}
            if recorder.choice == "keep":
                self._wb_clicked = buttons.get("就用这里")
            elif recorder.choice == "change":
                self._wb_clicked = buttons.get("换个位置")
            else:
                self._wb_clicked = None  # 点 X / Esc
            return 0

        def fake_clicked(self):  # noqa: ANN001
            return getattr(self, "_wb_clicked", None)

        QMessageBox.exec = fake_exec
        QMessageBox.clickedButton = fake_clicked

    def restore(self) -> None:
        QMessageBox.exec = self._orig_exec
        QMessageBox.clickedButton = self._orig_clicked


def check_first_run_dialog(app: QApplication) -> None:
    section("4. 首次运行问询框的三种结果")

    recorder = _DialogRecorder()
    QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: "")  # type: ignore[assignment]

    outcomes: dict[str, tuple[str, bool]] = {}

    try:
        for name, choice in (("关掉对话框", None), ("就用这里", "keep"), ("换个位置", "change")):
            tmp = Path(tempfile.mkdtemp(prefix="mc-dir-case-"))
            try:
                recorder.install(choice)
                window = MainWindow(ConfigStore(tmp))
                window.maybe_ask_game_dir()
                outcomes[name] = (
                    window.ctx.config.game_dir,
                    window.ctx.config.game_dir_confirmed,
                )
                gd, cf = outcomes[name]
                print(f"  {name:<10} game_dir={gd!r:<28} confirmed={cf}")
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
    finally:
        recorder.restore()

    # 关掉对话框 = 未表态，既不能写死目录也不能标记已确认
    gd, cf = outcomes["关掉对话框"]
    if cf or gd:
        failures.append("关掉问询框被当成了同意（用户将永远失去换盘机会）")
        print("  [FAIL] 关掉对话框却记录了确认")
    else:
        print("  [OK ] 关掉对话框：保持自动选择，下次仍会询问")

    # 就用这里 = 写死目录 + 标记确认
    gd, cf = outcomes["就用这里"]
    system_drive = _system_drive()
    gd_drive = Path(gd).drive.rstrip(":").upper() if gd else ""
    if gd and cf and gd_drive != system_drive:
        print(f"  [OK ] 就用这里：写入 {gd}")
    else:
        failures.append(f"「就用这里」处理异常：game_dir={gd!r} confirmed={cf}")
        print(f"  [FAIL] 就用这里：game_dir={gd!r} confirmed={cf}")

    # 换个位置 = 跳设置页，不能擅自确认
    gd, cf = outcomes["换个位置"]
    if cf:
        failures.append("「换个位置」却已标记 confirmed")
        print("  [FAIL] 换个位置却已标记确认")
    else:
        print("  [OK ] 换个位置：等待用户实际选择")

    # 配置文件确实落盘
    tmp = Path(tempfile.mkdtemp(prefix="mc-dir-persist-"))
    try:
        recorder.install("keep")
        window = MainWindow(ConfigStore(tmp))
        window.maybe_ask_game_dir()
        cfg = tmp / "config.json"
        if not cfg.is_file():
            failures.append("确认后配置未落盘")
            print("  [FAIL] 配置未落盘")
        else:
            data = json.loads(cfg.read_text(encoding="utf-8"))
            saved = data.get("game_dir") or ""
            ok = saved.upper().startswith(system_drive) is False and bool(saved)
            print(f"  [{'OK ' if ok else 'FAIL'}] 落盘 game_dir={saved!r}")
            if not ok:
                failures.append(f"落盘目录异常：{saved!r}")
    finally:
        recorder.restore()
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyleSheet(stylesheet())

    check_core()
    check_gamepaths_flags()
    check_free_space_text()
    check_first_run_dialog(app)

    section("总结")
    if failures:
        print("  发现问题：")
        for item in failures:
            print(f"    - {item}")
        return 1
    print("  全部通过 ✓")
    QTimer.singleShot(50, app.quit)
    app.exec()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
