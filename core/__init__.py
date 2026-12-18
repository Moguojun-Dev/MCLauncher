"""Minecraft 启动器核心引擎。

纯 Python 实现，不依赖任何 GUI 框架，可独立用于命令行或测试。
"""

# 应用版本号：唯一的权威来源。
# PyInstaller 打包时会读取它生成 Windows 版本资源
# （右键 exe → 属性 → 详细信息 里的产品名/版本号就来自这里），
# 界面上的版本显示也引用它 —— 改这里一处即可。
__version__ = "1.1.0"

from .auth.microsoft import MicrosoftAuth
from .auth.offline import AuthSession, offline_session, offline_uuid
from .config import ConfigStore, LauncherConfig, config_dir, new_account_record
from .downloader import DownloadResult, DownloadTask, Downloader
from .installer import InstallReport, VersionInstaller
from .java import (
    JavaRuntime,
    probe_java,
    required_java_major,
    scan_bundled_runtimes,
    scan_java_runtimes,
    select_java,
)
from .java_runtime import (
    JavaPlan,
    JavaRuntimeManager,
    RuntimeComponent,
    current_platform_key,
    prepare_java,
)
from .launcher import GameLauncher, LaunchOptions, RunningGame, build_command, resolve_game_dir
from .legacy import build_memory_args, is_legacy, optimize_options, system_ram_mb
from .modpack import (
    ModpackInfo,
    ModpackInstallReport,
    install_modpack,
    normalize_loader_version,
    parse_mrpack,
    resolve_modpack_game_dir,
)
from .mojang import SOURCES, DownloadSource, MojangAPI, get_source, pick_best_source, probe_sources
from .paths import (
    GamePaths,
    default_game_dir,
    describe_free_space,
    recommend_game_dir,
)
from .version import Library, VersionJSON, load_version

__all__ = [
    "AuthSession",
    "ConfigStore",
    "DownloadResult",
    "DownloadSource",
    "DownloadTask",
    "Downloader",
    "GameLauncher",
    "GamePaths",
    "InstallReport",
    "JavaRuntime",
    "install_loader",
    "JavaRuntime",
    "JavaRuntimeManager",
    "JavaPlan",
    "prepare_java",
    "RuntimeComponent",
    "current_platform_key",
    "LaunchOptions",
    "LauncherConfig",
    "Library",
    "MicrosoftAuth",
    "MojangAPI",
    "RunningGame",
    "SOURCES",
    "VersionInstaller",
    "VersionJSON",
    "build_command",
    "build_memory_args",
    "is_legacy",
    "optimize_options",
    "ModpackInfo",
    "ModpackInstallReport",
    "install_modpack",
    "normalize_loader_version",
    "parse_mrpack",
    "resolve_modpack_game_dir",
    "resolve_game_dir",
    "system_ram_mb",
    "config_dir",
    "default_game_dir",
    "describe_free_space",
    "recommend_game_dir",
    "get_source",
    "pick_best_source",
    "probe_sources",
    "load_version",
    "new_account_record",
    "offline_session",
    "offline_uuid",
    "probe_java",
    "required_java_major",
    "scan_bundled_runtimes",
    "scan_java_runtimes",
    "select_java",
]

