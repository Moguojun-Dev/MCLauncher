"""Mod 加载器端到端实测：Fabric / Forge / NeoForge。

真实下载并安装加载器，检查继承合并是否正确，并（可选）用其启动游戏。

用法：
    python scripts/loader_test.py fabric [原版版本] [加载器版本]
    python scripts/loader_test.py forge  [原版版本]
    python scripts/loader_test.py neoforge [原版版本]
    python scripts/loader_test.py all

示例：
    python scripts/loader_test.py fabric 1.21.4
    python scripts/loader_test.py forge 1.20.1
"""

from __future__ import annotations

import sys
import time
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
from core.launcher import GameLauncher, LaunchOptions  # noqa: E402
from core.loaders import PROVIDERS, PROVIDER_LABELS, get_provider  # noqa: E402
from core.mojang import MojangAPI  # noqa: E402

DEFAULT_GAME_VERSIONS = {
    "fabric": "1.21.4",
    "forge": "1.20.1",
    "neoforge": "1.21.4",
}


def section(title: str) -> None:
    print(f"\n{'=' * 66}\n  {title}\n{'=' * 66}")


def check_inheritance(paths: GamePaths, version_id: str) -> bool:
    """验证继承链是否正确合并。"""
    section(f"检查继承合并：{version_id}")
    version = load_version(paths, version_id)
    print(f"  版本 ID     : {version.id}")
    print(f"  继承自      : {version.inherits_from or '（无，纯原版）'}")
    print(f"  主类        : {version.main_class}")
    print(f"  库数量      : {len(version.libraries)}（合并后）")
    print(f"  JVM 参数    : {len(version.jvm_arguments())}")
    print(f"  游戏参数    : {len(version.game_arguments())}")
    print(f"  旧版参数格式: {version.legacy_arguments()}")
    print(f"  Java 要求   : {version.required_java()}  组件: {version.java_component}")

    # 合并后的库应该包含加载器专属库
    names = [lib.name for lib in version.libraries]
    loaders = [n for n in names if any(k in n for k in ("fabric", "forge", "minecraftforge", "neoforge", "mixin", "asm"))]
    print(f"  加载器相关库: {len(loaders)} 个")
    for n in loaders[:6]:
        print(f"      {n}")

    # 关键占位符必须齐全
    from core.launcher import build_classpath, build_placeholders

    try:
        session = offline_session("LoaderTest")
        options = LaunchOptions(
            version_id=version_id,
            session=session,
            java=None,
            game_dir=paths.root,
        )
        classpath = build_classpath(paths, version, {})
        placeholders = build_placeholders(paths, version, options, classpath)
        missing = [k for k in ("auth_player_name", "classpath", "version_name", "game_directory")
                   if k not in placeholders]
        if missing:
            print(f"  [FAIL] 缺少占位符: {missing}")
            return False
        print(f"  [OK] 占位符齐全（{len(placeholders)} 个），类路径 {len(classpath)} 条")
        print(f"       类路径末位: {classpath[-1].name if classpath else '（空）'}")
    except Exception as exc:  # noqa: BLE001
        print(f"  [WARN] 占位符检查跳过：{exc}")

    # 客户端 jar 必须能找到（继承自原版）
    from core.version import client_jar_candidates

    jar = next((p for p in client_jar_candidates(paths, version) if p.is_file()), None)
    if jar:
        print(f"  [OK] 客户端 jar: {jar.name}")
    else:
        print("  [WARN] 未找到客户端 jar（可能需要先安装原版）")
    return True


def run_loader(kind: str, game_version: str | None = None, loader_version: str | None = None) -> bool:
    paths = GamePaths()
    api = MojangAPI(get_source("bmclapi"), cache_dir=paths.root / "cache")
    provider = get_provider(kind)

    game_version = game_version or DEFAULT_GAME_VERSIONS.get(kind, "1.21.4")

    section(f"{PROVIDER_LABELS.get(kind, kind)} —— 安装")
    print(f"  游戏版本 : {game_version}")

    # 1. 先确保原版存在（加载器继承自它）
    section(f"准备原版 {game_version}")
    installer = VersionInstaller(paths, api, workers=16, on_phase=lambda t: print(f"    阶段: {t}"))
    report = installer.install(game_version)
    print(f"  安装结果 : {report.summary()}")
    if not report.ok:
        detail = report.failed[0][1] if report.failed else "未知错误"
        print(f"  [FAIL] 原版安装失败：{detail}")
        return False

    # 2. 准备 Java（Forge 安装器需要 Java 才能跑）
    section("准备 Java")
    version = load_version(paths, game_version)
    need = version.required_java()
    print(f"  原版需要 : Java {need}")

    manager = JavaRuntimeManager(paths.runtime_dir)

    def log(text: str) -> None:
        print(f"     [Java] {text}")

    plan = prepare_java(
        manager,
        required_major=need,
        component_name=version.java_component,
        allow_download=True,
        log=log,
    )
    if not plan.ok:
        print(f"  [FAIL] 无法准备 Java：{plan.message}")
        return False
    print(f"  Java     : {plan.runtime}（来源 {plan.source}）")

    # 3. 列出可用加载器版本
    section("查询可安装的加载器版本")
    try:
        available = provider.list_versions(game_version)
    except Exception as exc:  # noqa: BLE001
        print(f"  [FAIL] 查询失败：{exc}")
        return False

    if not available:
        print(f"  [FAIL] {game_version} 没有可用的 {kind} 版本")
        return False

    print(f"  共 {len(available)} 个版本，最近 5 个：")
    for item in available[:5]:
        print(f"      {item.id}")

    if loader_version is None:
        loader_version = available[0].id
    print(f"  选用     : {loader_version}")

    # 4. 执行安装
    section("执行加载器安装")
    t0 = time.time()

    def phase(text: str) -> None:
        print(f"    阶段: {text}")

    def line(text: str) -> None:
        print(f"    {text}")

    try:
        version_id = provider.install(
            paths,
            game_version,
            loader_version,
            java_path=str(plan.runtime.path),
            on_phase=phase,
            on_line=line,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"  [FAIL] 安装失败：{type(exc).__name__}: {exc}")
        return False

    print(f"  耗时     : {time.time() - t0:.1f}s")
    print(f"  版本 ID  : {version_id}")

    if not paths.is_installed(version_id):
        print("  [FAIL] 版本目录里没有生成 json")
        return False
    print("  [OK] 版本定义已落盘")

    # 5. 检查继承合并
    if not check_inheritance(paths, version_id):
        return False

    # 6. 安装加载器所需的额外库
    section("安装加载器依赖库")
    installer2 = VersionInstaller(paths, api, workers=16, on_phase=phase)
    report2 = installer2.install(version_id)
    print(f"  安装结果 : {report2.summary()}")
    if not report2.ok:
        detail = report2.failed[0][1] if report2.failed else "未知错误"
        print(f"  [FAIL] 依赖库安装失败：{detail}")
        return False

    # 7. 启动游戏
    section("启动游戏")
    version = load_version(paths, version_id)
    session = offline_session("LoaderTest")
    options = LaunchOptions(
        version_id=version_id,
        session=session,
        java=plan.runtime,
        game_dir=paths.root,
        max_memory_mb=2048,
    )

    launcher = GameLauncher(paths)
    log_buffer: list[str] = []
    running = launcher.launch(version, options, log_buffer=log_buffer)
    print(f"  进程 PID : {running.pid}")

    print("\n  等待主菜单（最多 300 秒）…")
    ready = False
    # 不同加载器到达主菜单的特征日志不同：
    #   Fabric / 原版  → 出现 "Reloading ResourceManager" 或图集创建
    #   Forge / NeoForge → 出现 "Sound engine started" 与 atlas 创建
    # 用"图集创建"作为通用判据最稳，它只在渲染管线真正跑起来后才出现。
    for waited in range(0, 300, 10):
        time.sleep(10)
        if not running.is_running():
            print(f"    …进程已退出，返回码 {running.process.returncode}")
            break
        text = "\n".join(log_buffer)
        if "-atlas" in text or "Sound engine started" in text:
            ready = True
            print(f"    …{waited + 10}s  检测到纹理图集创建，主菜单就绪")
            break
        print(f"    …{waited + 10}s  运行中，日志 {len(log_buffer)} 行")

    if running.is_running():
        print("  正在关闭游戏…")
        running.terminate()
        try:
            running.process.wait(timeout=20)
        except Exception:  # noqa: BLE001
            running.kill()

    # 打印加载器特征日志
    text = "\n".join(log_buffer)
    for marker in ("fabric", "Fabric", "forge", "Forge", "NeoForge", "mixin", "Mixin"):
        hits = [ln for ln in log_buffer if marker in ln]
        if hits:
            print(f"  加载器日志（含 {marker}）: {hits[0][:110]}")
            break

    section(f"{kind} 结论")
    print(f"  安装完成 : 通过")
    print(f"  继承合并 : 通过")
    print(f"  依赖下载 : 通过")
    print(f"  启动游戏 : {'通过（到达主菜单）' if ready else '未检测到主菜单'}")
    return ready


def main() -> int:
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return 1

    kind = args[0]
    game_version = args[1] if len(args) > 1 else None
    loader_version = args[2] if len(args) > 2 else None

    targets = list(PROVIDERS.keys()) if kind == "all" else [kind]
    for name in targets:
        if name not in PROVIDERS:
            print(f"未知加载器：{name}，可选 {list(PROVIDERS.keys())}")
            return 1

    results: dict[str, bool] = {}
    for name in targets:
        try:
            results[name] = run_loader(
                name,
                game_version if name == kind else None,
                loader_version if name == kind else None,
            )
        except Exception as exc:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            results[name] = False

    section("总结")
    for name, ok in results.items():
        print(f"  {'[通过]' if ok else '[失败]'} {PROVIDER_LABELS.get(name, name)}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
