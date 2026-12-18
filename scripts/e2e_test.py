"""端到端实测：完整安装一个真实版本并实际启动游戏。

这是对整条链路的最终验证：
    版本解析 -> 下载 client/libraries/assets -> 解压 natives
    -> 构建参数 -> 拉起进程 -> 游戏真正进入主菜单

用法：
    <venv>/Scripts/python.exe scripts/e2e_test.py [版本号]
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import (  # noqa: E402
    ConfigStore,
    GameLauncher,
    GamePaths,
    LaunchOptions,
    MojangAPI,
    VersionInstaller,
    get_source,
    load_version,
    required_java_major,
    scan_java_runtimes,
    select_java,
)
from core.auth.offline import offline_session  # noqa: E402

DEFAULT_VERSION = "1.21.4"
LAUNCH_TIMEOUT = 240  # 秒
TEST_PLAYER = "LauncherTest"


def log(message: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {message}", flush=True)


def main() -> int:
    version_id = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_VERSION

    log(f"=== 端到端实测：Minecraft {version_id} ===")

    store = ConfigStore()
    config = store.load()
    paths = GamePaths(config.game_dir or None)
    api = MojangAPI(get_source(config.download_source), cache_dir=store.cache_dir)

    log(f"游戏目录 : {paths.root}")
    log(f"下载源   : {api.source.label}")

    # ------------------------------------------------------------------
    # 阶段 1：安装
    # ------------------------------------------------------------------
    log("--- 阶段 1/2：安装游戏文件 ---")

    last_pct = [-1]

    def on_phase(name: str) -> None:
        print()
        log(f"阶段：{name}")

    def on_progress(done: int, total: int, done_bytes: int, total_bytes: int, msg: str) -> None:
        if total_bytes > 0:
            pct = int(done_bytes * 100 / total_bytes)
        elif total > 0:
            pct = int(done * 100 / total)
        else:
            pct = 0
        if pct != last_pct[0]:
            last_pct[0] = pct
            mb_done = done_bytes / 1024 / 1024
            mb_total = total_bytes / 1024 / 1024
            print(
                f"\r  下载进度 {pct:3d}%  {done}/{total} 个文件  "
                f"{mb_done:.1f}/{mb_total:.1f} MB",
                end="",
                flush=True,
            )

    installer = VersionInstaller(
        paths,
        api,
        workers=config.download_workers,
        on_phase=on_phase,
        on_progress=on_progress,
    )

    started = time.time()
    report = installer.install(version_id)
    elapsed = time.time() - started

    print()
    log(f"安装完成，耗时 {elapsed:.0f}s —— {report.summary()}")

    if not report.ok:
        log(f"!! 有 {len(report.failed)} 个文件下载失败：")
        for task, error in report.failed[:8]:
            log(f"   - {task.display_name}: {error}")
        return 1

    # ------------------------------------------------------------------
    # 阶段 2：启动
    # ------------------------------------------------------------------
    log("--- 阶段 2/2：启动游戏 ---")

    version = load_version(paths, version_id)
    runtimes = scan_java_runtimes()
    need = required_java_major(version_id, version.java_major)
    runtime = select_java(runtimes, need)

    if runtime is None:
        log(f"!! 找不到可用的 Java {need}，可用运行时：{[str(r) for r in runtimes]}")
        return 1

    log(f"所需 Java : {need}")
    log(f"实际使用 : {runtime}")

    session = offline_session(TEST_PLAYER)
    log(f"离线账户 : {session.username}  uuid={session.uuid}")

    options = LaunchOptions(
        version_id=version_id,
        session=session,
        java=runtime,
        game_dir=paths.root,
        max_memory_mb=config.max_memory_mb,
        min_memory_mb=config.min_memory_mb,
        launcher_name="MCLauncher",
        launcher_version="1.0.0",
    )

    launcher = GameLauncher(paths)

    # 先干跑一遍，确认参数组装没问题
    command = launcher.launch(version, options, dry_run=True)
    log(f"命令长度 : {len(command)} 个参数")
    log(f"主类     : {version.main_class}")
    cp_arg = next((a for a in command if a.endswith(".jar") and ";" in a), None)
    if cp_arg:
        entries = cp_arg.split(";")
        log(f"类路径   : {len(entries)} 个条目，最后一项 = {Path(entries[-1]).name}")

    # 真实启动
    logs: list[str] = []
    markers = {"init": False, "menu": False}
    menu_markers = (
        "Sound engine started",
        "Created: 1024x512",
        "OpenAL initialized",
        "Narrator library for x64 successfully loaded",
    )

    def on_line(line: str) -> None:
        logs.append(line)
        if "Setting user" in line or "Backend library" in line:
            markers["init"] = True
        if any(marker in line for marker in menu_markers):
            markers["menu"] = True

    running = launcher.launch(
        version, options, on_line=on_line, log_buffer=logs
    )

    log(f"进程已启动，PID = {running.pid}")
    log(f"等待游戏初始化（最多 {LAUNCH_TIMEOUT} 秒）…")

    start = time.time()
    exited_early = False
    while time.time() - start < LAUNCH_TIMEOUT:
        if not running.is_running():
            exited_early = True
            break
        if markers["menu"]:
            break
        elapsed = int(time.time() - start)
        if elapsed % 15 == 0 and elapsed > 0:
            log(
                f"  …已等待 {elapsed}s  初始化={markers['init']}  主菜单={markers['menu']}"
                f"  日志行数={len(logs)}"
            )
            time.sleep(1)
        time.sleep(0.5)

    reached_menu = markers["menu"] and not exited_early

    if reached_menu:
        log("检测到主菜单就绪标志，再保持 6 秒后关闭游戏")
        time.sleep(6)

    # 收尾：关闭进程
    if running.is_running():
        log("正在关闭游戏进程…")
        running.terminate()
        try:
            code = running.wait(timeout=25)
            log(f"进程已退出，返回码 {code}")
        except Exception:  # noqa: BLE001
            log("进程未响应 terminate，强制结束")
            running.kill()
    else:
        log(f"进程已自行退出，返回码 {running.process.returncode}")

    # ------------------------------------------------------------------
    # 结果
    # ------------------------------------------------------------------
    print()
    log("=== 日志尾部（最后 25 行）===")
    for line in logs[-25:]:
        print("    " + line)

    print()
    log("=== 结论 ===")
    log(f"文件安装   : {'成功' if report.ok else '失败'}")
    log(f"进程启动   : {'成功' if running.pid else '失败'}")
    log(f"初始化检测 : {'通过' if markers['init'] else '未检测到'}")
    log(f"主菜单就绪 : {'通过' if reached_menu else '未达成'}")
    log(f"日志总行数 : {len(logs)}")

    if reached_menu:
        log(">>> 端到端实测通过：启动器可以正常启动 Minecraft <<<")
        return 0

    if exited_early:
        log(">>> 游戏进程提前退出，请看上面的日志尾部定位原因 <<<")
    else:
        log(">>> 超时未进入主菜单，请看上面的日志尾部 <<<")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
