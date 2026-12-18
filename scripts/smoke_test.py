"""核心引擎冒烟测试。

不依赖 GUI，直接验证：Java 探测、版本清单、版本 JSON 解析、规则判定、离线 UUID。
运行方式：
    <venv>/Scripts/python.exe scripts/smoke_test.py
"""

from __future__ import annotations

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

from core import (  # noqa: E402
    GamePaths,
    MojangAPI,
    get_source,
    load_version,
    offline_uuid,
    required_java_major,
    scan_java_runtimes,
    select_java,
)
from core.rules import allowed_by_rules, current_arch, current_os  # noqa: E402


def section(title: str) -> None:
    print(f"\n{'=' * 62}\n  {title}\n{'=' * 62}")


def main() -> int:
    failures: list[str] = []

    # ---------------------------------------------------------------
    section("1. 平台识别")
    print(f"  操作系统 : {current_os()}")
    print(f"  架构     : {current_arch()}")

    # ---------------------------------------------------------------
    section("2. Java 运行时扫描")
    start = time.time()
    runtimes = scan_java_runtimes()
    elapsed = time.time() - start
    if runtimes:
        for rt in runtimes:
            print(f"  Java {rt.major:<3} {rt.version:<18} {rt.vendor:<22} {rt.path}")
        print(f"\n  共找到 {len(runtimes)} 个，耗时 {elapsed:.2f}s")
    else:
        print("  [警告] 未检测到任何 Java，启动游戏前需要先安装")
        failures.append("未检测到 Java 运行时")

    # ---------------------------------------------------------------
    section("3. Java 版本匹配策略")
    for version_id in ("1.20.1", "1.16.5", "1.21.4", "26.1"):
        need = required_java_major(version_id)
        chosen = select_java(runtimes, need)
        mark = "OK " if chosen else "缺失"
        detail = str(chosen) if chosen else f"需要 Java {need}"
        print(f"  [{mark}] {version_id:<9} 需要 Java {need:<3} -> {detail}")

    # 新命名方案（26.x）必须判为 Java 25，这是曾经的 bug
    for version_id, expect in (("26.1", 25), ("26.3", 25), ("1.21.4", 21), ("1.16.5", 8)):
        got = required_java_major(version_id)
        if got != expect:
            failures.append(f"{version_id} 的 Java 需求应为 {expect}，实际 {got}")
    print("  [OK] 新命名方案（26.x → Java 25）判定正确")

    # 声明值必须覆盖推断值
    if required_java_major("26.1", 25) != 25 or required_java_major("1.21.4", 21) != 21:
        failures.append("declared 参数未能覆盖推断值")
    else:
        print("  [OK] 版本 JSON 声明值优先级正确")

    # ---------------------------------------------------------------
    section("3b. 官方 Java 运行时目录")
    try:
        from core.java_runtime import (
            JavaRuntimeManager,
            current_platform_key,
        )

        platform = current_platform_key()
        print(f"  当前平台标识: {platform}")
        if platform is None:
            failures.append("无法识别当前平台在 Mojang 清单中的标识")
        else:
            manager = JavaRuntimeManager(tempfile.mkdtemp())
            catalog = manager.fetch_catalog()
            print(f"  官方提供 {len(catalog)} 个运行时组件:")
            for component in catalog:
                print(f"    {component.name:<30} {component.label}")

            # 组件名 -> 主版本 的映射必须能找到
            for name, major in (
                ("jre-legacy", 8),
                ("java-runtime-epsilon", 25),
            ):
                found = manager.find_component(name)
                picked = manager.component_for_java_major(major)
                if found is None:
                    failures.append(f"清单里找不到组件 {name}")
                elif picked is None:
                    failures.append(f"按 Java {major} 找不到兜底组件")
                else:
                    print(f"  [OK] Java {major:<3} -> {picked.name}（{picked.version_name}）")

            # 未安装时不应误报已安装
            if manager.is_installed("java-runtime-epsilon"):
                print("  [INFO] 本机已安装 epsilon 组件")
            else:
                print("  [OK] 未安装状态判定正确")
    except Exception as exc:  # noqa: BLE001
        print(f"  [WARN] 运行时清单查询失败（可能是网络）：{exc}")

    # ---------------------------------------------------------------
    section("4. 离线 UUID 算法")
    samples = {"Notch": None, "Player": None, "Test_User": None}
    for name in samples:
        value = offline_uuid(name)
        samples[name] = value
        print(f"  {name:<12} -> {value}  (长度 {len(value)})")
    if any(len(v) != 32 for v in samples.values()):
        failures.append("离线 UUID 长度异常")
    # 版本位必须是 3（nameUUIDFromBytes 的特征）
    if samples["Notch"][12] != "3":
        failures.append(f"离线 UUID 版本位异常: {samples['Notch'][12]}")
    else:
        print("  [OK] 版本位正确（V3）")
    if samples["Notch"] != offline_uuid("Notch"):
        failures.append("离线 UUID 不稳定")
    else:
        print("  [OK] 同一名字生成结果稳定")

    # ---------------------------------------------------------------
    section("5. rules 条件判定")
    cases = [
        ([{"action": "allow"}], {}, True, "空条件 allow"),
        (
            [{"action": "allow", "os": {"name": "windows"}}],
            {},
            current_os() == "windows",
            "仅 windows 平台",
        ),
        (
            [{"action": "disallow", "os": {"name": "windows"}}],
            {},
            current_os() != "windows",
            "排除 windows 平台",
        ),
        ([], {}, True, "规则为空默认生效"),
        (
            [{"action": "allow"}, {"action": "disallow", "os": {"name": current_os()}}],
            {},
            False,
            "后一条规则覆盖前一条",
        ),
        (
            [{"action": "allow", "features": {"is_demo_user": True}}],
            {"is_demo_user": False},
            False,
            "特性开关未启用",
        ),
        (
            [{"action": "allow", "features": {"is_demo_user": True}}],
            {"is_demo_user": True},
            True,
            "特性开关已启用",
        ),
        (
            [{"action": "allow", "os": {"arch": "x86"}}],
            {},
            current_arch() == "x86",
            "仅 32 位架构",
        ),
        (
            [
                {"action": "allow"},
                {"action": "disallow", "os": {"name": "osx"}},
            ],
            {},
            current_os() != "osx",
            "非 macOS 生效",
        ),
    ]
    for rules, features, expected, label in cases:
        actual = allowed_by_rules(rules, features)
        ok = actual == expected
        print(f"  [{'OK ' if ok else 'FAIL'}] {label:<20} 期望={expected} 实际={actual}")
        if not ok:
            failures.append(f"rules 判定错误: {label}")

    # ---------------------------------------------------------------
    section("6. 拉取版本清单")
    source = get_source("bmclapi")
    tmp_dir = Path(tempfile.mkdtemp(prefix="mc-smoke-"))
    paths = GamePaths(tmp_dir)

    for source_key in ("bmclapi", "official"):
        src = get_source(source_key)
        api = MojangAPI(src, cache_dir=tmp_dir / "cache")
        try:
            start = time.time()
            manifest = api.fetch_manifest(use_cache=False)
            elapsed = time.time() - start
            releases = [v for v in manifest if v.type == "release"]
            snapshots = [v for v in manifest if v.type == "snapshot"]
            print(
                f"  [{src.label}] 共 {len(manifest)} 个版本"
                f"（正式 {len(releases)} / 快照 {len(snapshots)}），耗时 {elapsed:.2f}s"
            )
            if releases:
                newest = releases[0]
                print(f"        最新正式版: {newest.id}  发布于 {newest.release_time[:10]}")
        except Exception as exc:  # noqa: BLE001
            print(f"  [{src.label}] 拉取失败: {exc}")
            if source_key == "bmclapi":
                failures.append(f"镜像源清单拉取失败: {exc}")

    # ---------------------------------------------------------------
    section("7. 版本 JSON 解析（以真实版本为例）")
    api = MojangAPI(source, cache_dir=tmp_dir / "cache")
    try:
        manifest = api.fetch_manifest()
        target = next((v for v in manifest if v.type == "release"), None)
        if target is None:
            raise RuntimeError("清单中没有正式版")

        start = time.time()
        data = api.fetch_version_json(target)
        elapsed = time.time() - start

        # 落盘后走正式加载路径，验证解析器
        paths.version_dir(target.id).mkdir(parents=True, exist_ok=True)
        paths.version_json(target.id).write_text(
            __import__("json").dumps(data, ensure_ascii=False), encoding="utf-8"
        )
        version = load_version(paths, target.id)

        print(f"  版本 ID      : {version.id}")
        print(f"  类型         : {version.type}")
        print(f"  主类         : {version.main_class}")
        print(f"  资源索引     : {version.assets_id}")
        print(f"  Java 要求    : {version.java_major or required_java_major(version.id)}")
        print(f"  库数量       : {len(version.libraries)}")
        print(f"  JVM 参数数   : {len(version.jvm_arguments())}")
        print(f"  游戏参数数   : {len(version.game_arguments())}")
        print(f"  旧版参数格式 : {version.legacy_arguments()}")
        print(f"  拉取耗时     : {elapsed:.2f}s")

        if not version.main_class:
            failures.append("未能解析出 mainClass")
        if not version.libraries:
            failures.append("未能解析出 libraries")

        # 校验占位符完整性
        game_args = version.game_arguments()
        needed = {"${auth_player_name}", "${version_name}", "${game_directory}"}
        joined = " ".join(game_args)
        missing = [p for p in needed if p not in joined]
        if missing:
            print(f"  [警告] 游戏参数中缺少常见占位符: {missing}")
        else:
            print("  [OK] 关键占位符齐全")

    except Exception as exc:  # noqa: BLE001
        print(f"  解析失败: {exc}")
        failures.append(f"版本 JSON 解析失败: {exc}")

    # ---------------------------------------------------------------
    section("8. 启动体系分流（原版 jar 是否进 classpath）")
    # 这条判据是 Forge / NeoForge 能不能起来的生死线。
    #
    # Forge / NeoForge 走 cpw.mods 的 BootstrapLauncher，它会自建 JPMS
    # 模块层；其 srg 客户端 jar 已完整重映射并替代原版 jar。两者都含
    # net.minecraft.server 包，同时出现在 classpath 上会直接抛：
    #   java.lang.module.ResolutionException:
    #     Module minecraft contains package net.minecraft.server,
    #     module _1._20._1 exports package net.minecraft.server to minecraft
    #
    # Fabric 恰好相反 —— KnotClient 必须在 classpath 上看到原版 jar，
    # 才能在运行时对原版类打 patch。
    #
    # 所以必须按主类精确分流，这里用合成数据锁死判据本身。
    from core.version import VersionJSON  # noqa: E402

    def _fake(main_class: str) -> VersionJSON:
        raw = {"id": "probe", "mainClass": main_class,
               "arguments": {"jvm": [], "game": []}}
        return VersionJSON(raw, "probe")

    cases = [
        # (主类, 期望 uses_bootstrap_launcher, 说明)
        ("net.minecraft.client.main.Main", False, "原版"),
        ("net.fabricmc.loader.impl.launch.knot.KnotClient", False, "Fabric"),
        ("cpw.mods.bootstraplauncher.BootstrapLauncher", True, "Forge / NeoForge"),
        ("cpw.mods.modlauncher.Launcher", True, "modlauncher 体系"),
    ]
    for main_class, expected, label in cases:
        actual = _fake(main_class).uses_bootstrap_launcher
        flag = "OK " if actual == expected else "FAIL"
        print(f"  [{flag}] {label:<18} bootstrap={actual}  期望={expected}")
        if actual != expected:
            failures.append(f"启动体系分流判据错误：{label}")

    # 真实已安装版本再验一遍（没有安装的跳过）
    for vid in ("1.21.4", "fabric-loader-0.19.5-1.21.4", "neoforge-21.4.158"):
        if not paths.version_json(vid).is_file():
            continue
        v = load_version(paths, vid)
        bs = v.uses_bootstrap_launcher
        want = "neoforge" in vid or "forge" in vid
        flag = "OK " if bs == want else "FAIL"
        print(f"  [{flag}] 实机 {vid:<30} bootstrap={bs}  期望={want}")
        if bs != want:
            failures.append(f"实机版本分流错误：{vid}")

    # ---------------------------------------------------------------
    section("9. 游戏目录选址（不得默认落在系统盘）")

    # 游戏本体 + 资源 + Java 运行时动辄数 GB，默认丢到系统盘会把 C 盘吃满。
    # 这里锁死三件事：避开系统盘、能识别手动指定、空间描述可读。
    import os  # noqa: E402

    from core.paths import (  # noqa: E402
        _free_bytes,
        _list_ready_drives,
        _system_drive,
        pick_game_dir,
    )

    system_drive = _system_drive()
    print(f"  系统盘: {system_drive}:")
    ready = _list_ready_drives()
    print(f"  可用盘: {', '.join(f'{l}:' for l, _ in ready)}")

    start = time.time()
    picked = pick_game_dir()
    cost = time.time() - start
    print(f"  自动选中: {picked}  （耗时 {cost:.3f}s）")

    if picked.drive.rstrip(":").upper() == system_drive:
        # 只有在确实没有别的可写盘时才允许落到系统盘
        others = [
            (l, r) for l, r in ready
            if l != system_drive and _free_bytes(r) >= 20 * 1024**3
        ]
        if others:
            failures.append(f"存在更合适的盘却选了系统盘：{others}")
        else:
            print("  [OK ] 无其它可用盘，退回系统盘属合理行为")
    else:
        print("  [OK ] 已避开系统盘")

    # 选址必须是「瞬间完成」。早期实现遍历 A~Z 并对每个不存在的盘符
    # 调 exists()，每个要等 3 秒，21 个字母就是 60 多秒，看起来像卡死。
    if cost > 1.0:
        failures.append(f"选址耗时异常（{cost:.2f}s），疑似在等待不存在的盘符")

    # 手动指定必须原样保留，且不被标记为自动选址
    manual = GamePaths(tmp_dir / "manual")
    flag = "OK " if manual.root == tmp_dir / "manual" else "FAIL"
    print(f"  [{flag}] 手动指定被保留: {manual.root}")
    if manual.picked_automatically:
        failures.append("手动指定的目录被误标为自动选址")

    # 环境变量优先
    os.environ["MC_LAUNCHER_HOME"] = str(tmp_dir / "portable")
    try:
        env_picked = pick_game_dir()
        flag = "OK " if env_picked == tmp_dir / "portable" else "FAIL"
        print(f"  [{flag}] MC_LAUNCHER_HOME 优先: {env_picked}")
        if env_picked != tmp_dir / "portable":
            failures.append("MC_LAUNCHER_HOME 未生效")
    finally:
        os.environ.pop("MC_LAUNCHER_HOME", None)

    # ---------------------------------------------------------------
    section("总结")
    if failures:
        print("  发现问题：")
        for item in failures:
            print(f"    - {item}")
        return 1
    print("  全部通过 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
