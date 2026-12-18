"""验证「Java 缺失时自动下载」这条兜底链路。

用一个空白的 runtime 目录模拟「干净电脑」，然后启动一个本机跑不了的
版本（26.1，需要 Java 25），观察启动器是否会自动下载并成功启动游戏。

用法：
    python scripts/java_autofetch_test.py [版本号]

默认版本 26.1（需要 Java 25，本机只有 JDK 21）。
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import (  # noqa: E402
    GamePaths,
    JavaRuntimeManager,
    VersionInstaller,
    get_source,
    load_version,
    offline_session,
    prepare_java,
)
from core.java import scan_java_runtimes  # noqa: E402
from core.launcher import GameLauncher, LaunchOptions  # noqa: E402
from core.mojang import MojangAPI  # noqa: E402

VERSION = sys.argv[1] if len(sys.argv) > 1 else "26.1"


def main() -> int:
    paths = GamePaths()
    api = MojangAPI(get_source("bmclapi"), cache_dir=paths.root / "cache")

    print(f"=== Java 自动下载链路验证：{VERSION} ===")
    print(f"游戏目录 : {paths.root}")

    system = scan_java_runtimes()
    print(f"系统 Java: {[f'Java {r.major}' for r in system] or '无'}")

    # ---- 1. 解析版本，确认 Java 需求 ----
    print("\n--- 1. 解析版本需求 ---")
    summary = api.find_version(VERSION)
    if summary is None:
        print(f"[FAIL] 清单里找不到版本 {VERSION}")
        return 1
    data = api.fetch_version_json(summary)
    jv = data.get("javaVersion") or {}
    declared_major = jv.get("majorVersion")
    component = jv.get("component")
    print(f"声明 Java : {declared_major}")
    print(f"声明组件  : {component}")

    if not component:
        print("[WARN] 该版本未声明运行时组件，将退回按版本号匹配")

    need = int(declared_major or 25)

    # ---- 2. 用空白 runtime 目录模拟干净电脑 ----
    print("\n--- 2. 检查本机是否已能满足 ---")
    probe_root = Path(tempfile.mkdtemp(prefix="clean-runtime-"))
    print(f"模拟运行时目录: {probe_root}")

    from core.java import select_java

    can_local = select_java(system, need)
    if can_local is not None:
        print(f"[INFO] 本机系统 Java 已满足（{can_local}），无法验证下载链路")
        print("       请改用更高的 Java 需求版本重试")
        return 0
    print(f"[OK] 本机确实缺少 Java {need}，正好用来验证自动下载")

    # ---- 3. 走完整的 prepare_java 流程（真实下载） ----
    print(f"\n--- 3. 自动下载 Java {need}（真实下载，请稍候）---")
    manager = JavaRuntimeManager(probe_root)

    def log(text: str) -> None:
        print(f"   [日志] {text}")

    plan = prepare_java(
        manager,
        required_major=need,
        component_name=component,
        allow_download=True,
        log=log,
    )

    print(f"\n结果     : ok={plan.ok} source={plan.source} downloaded={plan.downloaded}")
    print(f"运行时   : {plan.runtime}")
    print(f"说明     : {plan.message}")
    if not plan.ok:
        print("[FAIL] 自动下载未能提供可用的 Java")
        return 1
    if not plan.downloaded:
        print("[WARN] 未触发下载（可能命中了本地缓存）")

    java_exe = plan.runtime.path if plan.runtime else None
    print(f"java.exe : {java_exe}")
    if java_exe is None or not Path(java_exe).is_file():
        print("[FAIL] java 可执行文件不存在")
        return 1

    # ---- 4. 用这个 Java 真正启动游戏 ----
    print("\n--- 4. 安装游戏文件 ---")
    installer = VersionInstaller(
        paths, api, workers=16,
        on_phase=lambda t: print(f"   阶段: {t}"),
    )
    report = installer.install(VERSION)
    print(f"安装结果 : {report.summary()}")
    if not report.ok:
        detail = report.failed[0][1] if report.failed else "未知错误"
        print(f"[FAIL] 安装失败：{detail}")
        return 1

    print("\n--- 5. 启动游戏（用刚下载的 Java）---")
    version = load_version(paths, VERSION)
    session = offline_session("AutoJavaTest")

    options = LaunchOptions(
        version_id=VERSION,
        session=session,
        java=plan.runtime,
        game_dir=paths.root,
        max_memory_mb=2048,
    )
    launcher = GameLauncher(paths)
    log_buffer: list[str] = []
    running = launcher.launch(version, options, log_buffer=log_buffer)
    print(f"进程 PID : {running.pid}")

    print("\n等待主菜单（最多 300 秒）…")
    import time

    ready = False
    exit_code = None
    startup_log: list[str] = []

    def remember(line: str) -> None:
        startup_log.append(line)

    for waited in range(0, 300, 10):
        time.sleep(10)
        if not running.is_running():
            exit_code = running.process.returncode
            print(f"  …进程已退出，返回码 {exit_code}")
            break
        text = "\n".join(log_buffer)
        if "Setting user" in text:
            if "Reloading ResourceManager" in text or "atlas" in text:
                ready = True
                print(f"  …{waited + 10}s  检测到资源加载，主菜单就绪")
                break
        print(f"  …{waited + 10}s  运行中，日志 {len(log_buffer)} 行")

    if running.is_running():
        print("正在关闭游戏…")
        running.terminate()
        try:
            running.process.wait(timeout=20)
        except Exception:  # noqa: BLE001
            running.kill()

    print("\n=== 结论 ===")
    print(f"Java 自动下载 : {'通过' if plan.downloaded else '未触发'}")
    print(f"进程启动      : {'通过' if running.pid else '失败'}")
    print(f"初始化检测    : {'通过' if ready else '未检测到'}")
    if plan.downloaded and ready:
        print(">>> 通过：本机缺失的 Java 被自动补齐，游戏成功启动到主菜单 <<<")
        return 0
    print(">>> 未完全通过，请检查上面的输出 <<<")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
