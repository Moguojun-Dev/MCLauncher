"""构建启动命令行并拉起 Minecraft 进程。

需要兼容两代参数体系：

    1.13+   arguments: {jvm: [...], game: [...]}，元素可带 rules 条件
    <=1.12  minecraftArguments: "--username ${auth_player_name} ..."

JVM 参数有个细节：版本 JSON 里**从不包含内存设置**，无论新旧版本，
-XX 内存参数都必须由启动器自己注入。老版本还缺少
`-Djava.library.path` 和 `-cp`，需要启动器补齐默认模板。
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable, Mapping

from .auth.offline import AuthSession
from .java import JavaRuntime
from .legacy import build_memory_args
from .paths import GamePaths
from .version import VersionJSON, client_jar_candidates

# 老版本没有 arguments.jvm，用这套模板兜底
DEFAULT_JVM_TEMPLATE = [
    "-Djava.library.path=${natives_directory}",
    "-Dminecraft.launcher.brand=${launcher_name}",
    "-Dminecraft.launcher.version=${launcher_version}",
    "-cp",
    "${classpath}",
]

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


@dataclass
class LaunchOptions:
    """一次启动的全部可配置项。"""

    version_id: str
    session: AuthSession
    java: JavaRuntime
    game_dir: Path

    max_memory_mb: int = 2048
    min_memory_mb: int = 512
    width: int | None = None
    height: int | None = None
    fullscreen: bool = False
    demo: bool = False

    extra_jvm_args: list[str] = field(default_factory=list)
    extra_game_args: list[str] = field(default_factory=list)

    # 直连服务器（可选）
    server: str | None = None
    port: int | None = None

    launcher_name: str = "MCLauncher"
    launcher_version: str = "1.0.0"
    version_isolation: bool = False


def build_features(options: LaunchOptions) -> dict[str, bool]:
    """根据启动选项推导 rules 判定用的特性开关。"""
    return {
        "is_demo_user": options.demo,
        "has_custom_resolution": bool(options.width and options.height),
        "has_quick_plays_support": False,
        "is_quick_play_singleplayer": False,
        "is_quick_play_multiplayer": False,
        "is_quick_play_realms": False,
    }


def resolve_game_dir(paths: GamePaths, options: LaunchOptions) -> Path:
    """开启版本隔离时，游戏目录指向版本自己的文件夹。"""
    if options.version_isolation:
        return paths.version_dir(options.version_id)
    return Path(options.game_dir)


def build_classpath(
    paths: GamePaths,
    version: VersionJSON,
    features: Mapping[str, bool],
) -> list[Path]:
    """收集 classpath，顺序为「库文件在前，客户端 jar 在最后」。

    这个顺序不能随意调整：Forge 等加载器依赖自己在 classpath 中
    排在原版库之后的顺序来覆盖类实现。
    """
    entries: list[Path] = []
    seen: set[str] = set()

    def add(path: Path) -> None:
        key = str(path).lower()
        if key in seen:
            return
        seen.add(key)
        entries.append(path)

    for lib in version.libraries:
        if not lib.is_allowed(features):
            continue
        downloads = lib.raw.get("downloads")
        downloads = downloads if isinstance(downloads, dict) else {}
        artifact = downloads.get("artifact")
        if isinstance(artifact, dict) and artifact.get("path"):
            add(paths.libraries_dir / artifact["path"])
        elif lib.group and lib.artifact and lib.version:
            add(paths.libraries_dir / lib.maven_relative_path())

    # Forge / NeoForge 走 BootstrapLauncher：它会自建 JPMS 模块层，
    # 而 Forge 的 srg 客户端 jar 已经完整替代了原版 jar。
    # 若把原版 jar 也塞进 classpath，两个包都含 net.minecraft.server，
    # 模块解析会直接失败：
    #   Module minecraft contains package net.minecraft.server,
    #   module _1._20._1 exports package net.minecraft.server to minecraft
    # Fabric 正相反 —— KnotClient 必须能看到原版 jar 才能做运行时 patch。
    if version.uses_bootstrap_launcher:
        return entries

    for candidate in client_jar_candidates(paths, version):
        if candidate.is_file():
            add(candidate)
            break

    return entries


def find_client_jar(paths: GamePaths, version: VersionJSON) -> Path | None:
    for candidate in client_jar_candidates(paths, version):
        if candidate.is_file():
            return candidate
    return None


def _apply_placeholders(args: Iterable[str], mapping: Mapping[str, str]) -> list[str]:
    """把参数里的 ${xxx} 占位符替换成实际值。"""
    result: list[str] = []
    for arg in args:
        text = arg
        for key, value in mapping.items():
            if key in text:
                text = text.replace(key, value)
        result.append(text)
    return result


def build_placeholders(
    paths: GamePaths,
    version: VersionJSON,
    options: LaunchOptions,
    classpath: list[Path],
) -> dict[str, str]:
    """构造完整的占位符映射表。"""
    session = options.session
    # natives 目录与版本实例一一对应，安装阶段也是解压到同一个位置
    natives = paths.natives_dir(options.version_id)
    game_dir = resolve_game_dir(paths, options)

    separator = ";" if sys.platform == "win32" else ":"
    classpath_str = separator.join(str(p) for p in classpath)

    return {
        # 账户相关
        "${auth_player_name}": session.username,
        "${auth_uuid}": session.uuid or "0" * 32,
        "${auth_access_token}": session.access_token,
        "${auth_session}": f"token:{session.access_token}:{session.uuid}",
        "${auth_xuid}": session.xuid or "0",
        "${user_type}": session.user_type,
        "${user_properties}": "{}",
        "${clientid}": "0",
        # 目录相关
        "${game_directory}": str(game_dir),
        "${assets_root}": str(paths.assets_dir),
        "${assets_index_name}": version.assets_id,
        "${natives_directory}": str(natives),
        "${library_directory}": str(paths.libraries_dir),
        "${classpath}": classpath_str,
        "${classpath_separator}": separator,
        # 版本与启动器
        "${version_name}": options.version_id,
        "${version_type}": version.type,
        "${launcher_name}": options.launcher_name,
        "${launcher_version}": options.launcher_version,
        "${profile_name}": options.version_id,
        # 显示
        "${resolution_width}": str(options.width or 854),
        "${resolution_height}": str(options.height or 480),
    }


def build_command(
    paths: GamePaths,
    version: VersionJSON,
    options: LaunchOptions,
) -> list[str]:
    """组装完整的 java 命令行。"""
    features = build_features(options)
    classpath = build_classpath(paths, version, features)
    placeholders = build_placeholders(paths, version, options, classpath)

    if not version.main_class:
        raise ValueError(f"版本 {options.version_id} 缺少 mainClass，无法启动")
    if not classpath:
        raise ValueError(f"版本 {options.version_id} 的类路径为空，可能未安装完整")

    # ---- JVM 参数 ----
    jvm_args = version.jvm_arguments(features)
    if not jvm_args:
        jvm_args = list(DEFAULT_JVM_TEMPLATE)

    # log4j 配置（1.12+）
    logging = version.logging
    if isinstance(logging, dict):
        client_cfg = logging.get("client")
        if isinstance(client_cfg, dict):
            file_info = client_cfg.get("file") or {}
            config_id = file_info.get("id")
            argument = client_cfg.get("argument", "")
            if config_id and argument:
                config_path = paths.assets_dir / "log_configs" / config_id
                if config_path.is_file():
                    jvm_args.append(argument.replace("${path}", str(config_path)))

    jvm_args = _apply_placeholders(jvm_args, placeholders)

    # ---- 游戏参数 ----
    game_args = version.game_arguments(features)
    game_args = _apply_placeholders(game_args, placeholders)

    # WiFi/演示/全屏等附加参数
    if options.fullscreen:
        game_args.append("--fullscreen")
    if options.server:
        game_args.extend(["--server", options.server])
        if options.port:
            game_args.extend(["--port", str(options.port)])

    game_args.extend(options.extra_game_args)

    # ---- 内存与 GC：按版本年代自动调档（见 core/legacy.py 的说明）----
    memory_args, _memory_notes = build_memory_args(
        options.version_id, options.max_memory_mb, options.min_memory_mb
    )

    encoding_args = ["-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-Dstderr.encoding=UTF-8"]

    command = [str(options.java.path)]
    command.extend(memory_args)
    command.extend(encoding_args)
    command.extend(options.extra_jvm_args)
    command.extend(jvm_args)
    command.append(version.main_class)
    command.extend(game_args)
    return command


class RunningGame:
    """一个正在运行的游戏进程，支持实时日志回调与终止。"""

    def __init__(self, process: subprocess.Popen, command: list[str]) -> None:
        self.process = process
        self.command = command
        self._readers: list[threading.Thread] = []

    @property
    def pid(self) -> int | None:
        return self.process.pid

    def is_running(self) -> bool:
        return self.process.poll() is None

    def attach_output(
        self,
        on_line: Callable[[str], None] | None = None,
        buffer: list[str] | None = None,
        keep: int = 500,
    ) -> None:
        """异步读取进程输出，逐行回调（同时滚动保留在 buffer 里）。"""
        stream = self.process.stdout
        if stream is None:
            return

        def pump() -> None:
            try:
                for raw in iter(stream.readline, ""):
                    if raw == "":
                        break
                    line = raw.rstrip("\r\n")
                    if buffer is not None:
                        buffer.append(line)
                        if len(buffer) > keep:
                            del buffer[: len(buffer) - keep]
                    if on_line:
                        try:
                            on_line(line)
                        except Exception:  # noqa: BLE001 - 日志回调不应影响游戏
                            pass
            except (OSError, ValueError):
                pass
            finally:
                try:
                    stream.close()
                except OSError:
                    pass

        thread = threading.Thread(target=pump, name="mc-log-reader", daemon=True)
        thread.start()
        self._readers.append(thread)

    def wait(self, timeout: float | None = None) -> int:
        return self.process.wait(timeout=timeout)

    def terminate(self) -> None:
        if self.is_running():
            self.process.terminate()

    def kill(self) -> None:
        if self.is_running():
            self.process.kill()


class GameLauncher:
    """启动器门面：构建命令并运行。"""

    def __init__(
        self,
        paths: GamePaths,
        launcher_name: str = "MCLauncher",
        launcher_version: str = "1.0.0",
    ) -> None:
        self.paths = paths
        self.launcher_name = launcher_name
        self.launcher_version = launcher_version

    def launch(
        self,
        version: VersionJSON,
        options: LaunchOptions,
        on_line: Callable[[str], None] | None = None,
        log_buffer: list[str] | None = None,
        dry_run: bool = False,
    ) -> RunningGame | list[str]:
        """启动游戏。dry_run=True 时只返回命令行，便于排查参数问题。"""
        options.launcher_name = self.launcher_name
        options.launcher_version = self.launcher_version

        command = build_command(self.paths, version, options)
        if dry_run:
            return command

        game_dir = resolve_game_dir(self.paths, options)
        game_dir.mkdir(parents=True, exist_ok=True)

        creation_flags = _NO_WINDOW
        process = subprocess.Popen(
            command,
            cwd=str(game_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            creationflags=creation_flags,
        )

        running = RunningGame(process, command)
        running.attach_output(on_line=on_line, buffer=log_buffer)
        return running
