"""官方 Java 运行时的下载与安装。

这是「零配置开箱即用」的关键一环。

Minecraft 版本 JSON 里有一个 `javaVersion` 字段：

    {"component": "java-runtime-epsilon", "majorVersion": 25}

`component` 指向 Mojang 官方分发的运行时组件名。只要照着它把运行时
下载到 `游戏目录/runtime/<component>/<平台>/`，就能在不惊动系统、
不需要管理员权限、不问用户一句话的前提下把游戏跑起来。

这正是官方启动器和 PCL2 的做法：**不安装 Java，只是把 Java 放进游戏目录**，
启动时直接指向那个 java.exe。
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import requests

from .downloader import DownloadTask, Downloader
from .java import JavaRuntime, probe_java

# Mojang 的 Java 运行时总清单（所有平台、所有组件）
RUNTIME_ALL_URL = (
    "https://launchermeta.mojang.com/v1/products/java-runtime/"
    "2ec0cc96c44e5a76b9c8b7c39df7210883d12871/all.json"
)

USER_AGENT = "MCLauncher/1.0 (+https://github.com/)"

# 组件名 -> 人类可读的说明，用于日志和界面
COMPONENT_LABELS: dict[str, str] = {
    "jre-legacy": "Java 8 (jre-legacy)",
    "java-runtime-alpha": "Java 16 (alpha)",
    "java-runtime-beta": "Java 17 (beta)",
    "java-runtime-gamma": "Java 17 (gamma)",
    "java-runtime-gamma-snapshot": "Java 17 快照 (gamma-snapshot)",
    "java-runtime-delta": "Java 21 (delta)",
    "java-runtime-epsilon": "Java 25 (epsilon)",
    "minecraft-java-exe": "Minecraft 自带 Java 启动器",
}

# 平台标识：Mojang 清单里的顶层键
PLATFORM_KEYS: dict[tuple[str, str], str] = {
    ("win32", "x86_64"): "windows-x64",
    ("win32", "x86"): "windows-x86",
    ("win32", "arm64"): "windows-arm64",
    ("darwin", "x86_64"): "mac-os",
    ("darwin", "arm64"): "mac-os-arm64",
    ("linux", "x86_64"): "linux",
    ("linux", "x86"): "linux-i386",
}


def current_platform_key() -> str | None:
    """返回当前机器在 Mojang 运行时清单里对应的平台键。"""
    from .rules import current_arch

    sys_key = "win32" if sys.platform == "win32" else ("darwin" if sys.platform == "darwin" else "linux")
    arch = current_arch()
    if arch == "x86":  # x86_64 的别名归一
        arch = "x86"
    return PLATFORM_KEYS.get((sys_key, arch)) or PLATFORM_KEYS.get((sys_key, "x86_64"))


def java_exe_name() -> str:
    return "java.exe" if sys.platform == "win32" else "java"


@dataclass
class RuntimeComponent:
    """清单里的一个可下载运行时组件。"""

    name: str
    platform: str
    version_name: str
    manifest_url: str
    manifest_sha1: str
    manifest_size: int

    @property
    def label(self) -> str:
        base = COMPONENT_LABELS.get(self.name, self.name)
        return f"{base} · {self.version_name}"

    @property
    def install_dir_name(self) -> str:
        """安装到 runtime/ 下的目录名，与官方启动器保持一致。"""
        return self.name


@dataclass
class RuntimeFile:
    """运行时清单里描述的一个文件。"""

    path: str                      # 相对路径，如 bin/java.exe
    url: str                       # 下载地址
    sha1: str | None = None
    size: int | None = None
    executable: bool = False


class JavaRuntimeManager:
    """负责查询、下载、安装官方 Java 运行时。"""

    def __init__(
        self,
        runtime_root: Path,
        session: requests.Session | None = None,
        timeout: int = 30,
    ) -> None:
        self.runtime_root = Path(runtime_root)
        self.timeout = timeout
        self._session = session
        self._catalog_cache: dict[str, list[RuntimeComponent]] | None = None

    # ---- 网络会话 -----------------------------------------------------
    def _make_session(self) -> requests.Session:
        if self._session is not None:
            return self._session
        session = requests.Session()
        session.headers.update({"User-Agent": USER_AGENT})
        return session

    def _get_json(self, url: str) -> dict[str, Any]:
        session = self._make_session()
        response = session.get(url, timeout=self.timeout)
        response.raise_for_status()
        return response.json()

    # ---- 清单查询 -----------------------------------------------------
    def fetch_catalog(self, platform: str | None = None, use_cache: bool = True) -> list[RuntimeComponent]:
        """拉取当前平台可用的全部运行时组件。"""
        platform = platform or current_platform_key()
        if platform is None:
            return []

        if self._catalog_cache is None or not use_cache:
            data = self._get_json(RUNTIME_ALL_URL)
            self._catalog_cache = {}
            for plat_key, components in data.items():
                if not isinstance(components, dict):
                    continue
                parsed: list[RuntimeComponent] = []
                for name, entries in components.items():
                    if not isinstance(entries, list):
                        continue
                    for entry in entries:
                        manifest = entry.get("manifest") or {}
                        version = entry.get("version") or {}
                        if not manifest.get("url"):
                            continue
                        parsed.append(
                            RuntimeComponent(
                                name=name,
                                platform=plat_key,
                                version_name=str(version.get("name", "?")),
                                manifest_url=manifest["url"],
                                manifest_sha1=manifest.get("sha1", ""),
                                manifest_size=int(manifest.get("size") or 0),
                            )
                        )
                self._catalog_cache[plat_key] = parsed

        return list(self._catalog_cache.get(platform, []))

    def find_component(self, component_name: str, platform: str | None = None) -> RuntimeComponent | None:
        """按组件名查找运行时（例如 java-runtime-epsilon）。"""
        for component in self.fetch_catalog(platform):
            if component.name == component_name:
                return component
        return None

    def component_for_java_major(self, major: int, platform: str | None = None) -> RuntimeComponent | None:
        """在不知道组件名时，按 Java 主版本号挑选最合适的组件。

        仅在版本 JSON 没有声明 component 时兜底（多见于很老的版本）。
        """
        catalog = self.fetch_catalog(platform)
        if not catalog:
            return None

        # 按已知的主版本映射挑首选组件名
        preferred: dict[int, tuple[str, ...]] = {
            8: ("jre-legacy",),
            16: ("java-runtime-alpha",),
            17: ("java-runtime-gamma", "java-runtime-beta", "java-runtime-gamma-snapshot"),
            21: ("java-runtime-delta",),
            25: ("java-runtime-epsilon",),
        }
        names = preferred.get(major, ())
        by_name = {c.name: c for c in catalog}
        for name in names:
            if name in by_name:
                return by_name[name]

        # 完全未知：挑一个版本号最接近的
        def score(component: RuntimeComponent) -> tuple[int, int]:
            return (abs(_major_of_version(component.version_name) - major), 0)

        candidates = [c for c in catalog if c.name != "minecraft-java-exe"]
        if not candidates:
            return None
        return min(candidates, key=score)

    # ---- 本地检查 -----------------------------------------------------
    def install_dir(self, component_name: str, platform: str | None = None) -> Path:
        platform = platform or current_platform_key() or "unknown"
        return self.runtime_root / component_name / platform

    def local_java_exe(self, component_name: str, platform: str | None = None) -> Path:
        """返回某组件安装后 java 可执行文件的位置。"""
        return self.install_dir(component_name, platform) / "bin" / java_exe_name()

    def is_installed(self, component_name: str, platform: str | None = None) -> bool:
        """判断组件是否已完整落地（以 java 可执行文件为准）。"""
        return self.local_java_exe(component_name, platform).is_file()

    def local_runtime(self, component_name: str, platform: str | None = None) -> JavaRuntime | None:
        """若组件已安装，直接返回可用的 JavaRuntime。"""
        exe = self.local_java_exe(component_name, platform)
        if not exe.is_file():
            return None
        return probe_java(exe)

    # ---- 安装 ---------------------------------------------------------
    def fetch_file_list(self, component: RuntimeComponent) -> list[RuntimeFile]:
        """下载组件的 manifest.json，展开成待下载文件列表。"""
        data = self._get_json(component.manifest_url)
        files: list[RuntimeFile] = []

        for relative, entry in (data.get("files") or {}).items():
            if not isinstance(entry, dict):
                continue
            raw = (entry.get("downloads") or {}).get("raw") or {}
            url = raw.get("url")
            if not url:
                # 目录项：只需要在本地建目录
                continue
            files.append(
                RuntimeFile(
                    path=relative,
                    url=url,
                    sha1=raw.get("sha1"),
                    size=raw.get("size"),
                    executable=bool(entry.get("executable")),
                )
            )

        return files

    def install(
        self,
        component: RuntimeComponent,
        downloader: Downloader,
        progress: Callable[[str, int, int, int, int], None] | None = None,
        force: bool = False,
    ) -> JavaRuntime:
        """下载并安装一个运行时组件，返回装好后的运行时信息。

        progress 回调签名：(message, done_files, total_files, done_bytes, total_bytes)
        """
        dest_root = self.install_dir(component.name, component.platform)
        dest_root.mkdir(parents=True, exist_ok=True)

        if not force and self.is_installed(component.name, component.platform):
            existing = self.local_runtime(component.name, component.platform)
            if existing is not None:
                return existing

        files = self.fetch_file_list(component)
        if not files:
            raise RuntimeError(f"运行时 {component.name} 的文件清单为空")

        tasks = [
            DownloadTask(
                url=item.url,
                dest=dest_root / item.path,
                sha1=item.sha1,
                size=item.size,
                label=item.path,
            )
            for item in files
        ]

        result = downloader.run(tasks)
        if result.failed:
            sample = result.failed[0]
            raise RuntimeError(
                f"运行时 {component.name} 有 {len(result.failed)} 个文件下载失败，"
                f"例如 {sample[0].display_name}：{sample[1]}"
            )

        # Windows 下 java.exe 的可执行位不适用，但 Unix 必须显式设置
        if sys.platform != "win32":
            for item in files:
                if item.executable:
                    target = dest_root / item.path
                    try:
                        mode = target.stat().st_mode
                        target.chmod(mode | 0o755)
                    except OSError:
                        pass

        # 记录一份安装标记，便于排查
        marker = dest_root / ".mclauncher-runtime.json"
        try:
            marker.write_text(
                json.dumps(
                    {
                        "component": component.name,
                        "platform": component.platform,
                        "version": component.version_name,
                        "files": len(files),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError:
            pass

        runtime = self.local_runtime(component.name, component.platform)
        if runtime is None:
            raise RuntimeError(f"运行时 {component.name} 安装完成但无法探测到可用的 Java")
        return runtime


def _major_of_version(version_name: str) -> int:
    """从 "25.0.1" / "1.8.0_51" 里取出主版本号。"""
    from .java import parse_major

    return parse_major(version_name)


# ---------------------------------------------------------------------------
# 高层入口：为某个版本准备可用的 Java
# ---------------------------------------------------------------------------

@dataclass
class JavaPlan:
    """一次 Java 准备工作的结论。"""

    runtime: JavaRuntime | None = None
    source: str = ""                       # manual / bundled / system / downloaded
    downloaded: bool = False
    component: str = ""
    message: str = ""
    searched: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.runtime is not None


def prepare_java(
    manager: JavaRuntimeManager,
    required_major: int,
    component_name: str | None = None,
    manual_path: str | None = None,
    allow_download: bool = True,
    downloader: Downloader | None = None,
    progress: Callable[[str], None] | None = None,
    log: Callable[[str], None] | None = None,
) -> JavaPlan:
    """确保有可用的 Java 来启动游戏，缺则自动下载。

    查找顺序（先本地后网络，逐级放宽）：

        1. 用户手动指定的 java 路径
        2. 版本 JSON 声明的组件，本地 runtime/ 里已经装好
        3. 本地 runtime/ 里任何版本合适的运行时
        4. 系统上安装的 Java
        5. 从 Mojang 官方下载对应组件
    """

    def say(text: str) -> None:
        if log:
            log(text)

    plan = JavaPlan(component=component_name or "")

    # ---- 1. 手动指定 --------------------------------------------------
    if manual_path:
        manual = Path(manual_path)
        plan.searched.append(f"手动指定：{manual}")
        if manual.is_file():
            runtime = probe_java(manual)
            if runtime and runtime.major:
                if runtime.major == required_major or (required_major >= 16 and runtime.major >= required_major):
                    plan.runtime = runtime
                    plan.source = "manual"
                    plan.message = f"使用手动指定的 {runtime}"
                    say(f"Java：使用手动指定 {runtime}")
                    return plan
                say(f"Java：手动指定的 {runtime} 版本不符（需要 Java {required_major}），继续查找")

    # ---- 2/3. 本地 runtime/ -------------------------------------------
    from .java import select_java, scan_bundled_runtimes

    bundled = scan_bundled_runtimes(manager.runtime_root)
    if bundled:
        plan.searched.append(f"游戏目录内置运行时 {len(bundled)} 个")
        picked = select_java(bundled, required_major)
        if picked is not None:
            plan.runtime = picked
            plan.source = "bundled"
            plan.message = f"使用游戏目录内置的 {picked}"
            say(f"Java：使用游戏目录内置 {picked}")
            return plan
        say(f"Java：游戏目录内置 {len(bundled)} 个运行时，但都不满足 Java {required_major}")

    # 声明的组件已装好时（即使扫描没认出）直接用
    if component_name:
        local = manager.local_runtime(component_name)
        if local is not None and local.major == required_major:
            plan.runtime = local
            plan.source = "bundled"
            plan.message = f"使用已安装的运行时组件 {component_name}"
            say(f"Java：使用已安装组件 {component_name} → {local}")
            return plan

    # ---- 4. 系统 Java -------------------------------------------------
    from .java import scan_java_runtimes

    system = scan_java_runtimes()
    if system:
        plan.searched.append(f"系统 Java {len(system)} 个")
        picked = select_java(system, required_major)
        if picked is not None:
            plan.runtime = picked
            plan.source = "system"
            plan.message = f"使用系统安装的 {picked}"
            say(f"Java：使用系统安装的 {picked}")
            return plan
        say(f"Java：系统有 {len(system)} 个 Java，但都不满足 Java {required_major}")

    # ---- 5. 自动下载 ---------------------------------------------------
    if not allow_download:
        plan.message = f"未找到满足 Java {required_major} 的运行时，且已禁用自动下载"
        say(f"Java：{plan.message}")
        return plan

    plan.searched.append("Mojang 官方运行时清单")

    component = None
    if component_name:
        try:
            component = manager.find_component(component_name)
        except Exception as exc:  # noqa: BLE001
            say(f"Java：查询官方运行时清单失败（{exc}）")
    if component is None:
        try:
            component = manager.component_for_java_major(required_major)
        except Exception as exc:  # noqa: BLE001
            say(f"Java：按版本号匹配运行时失败（{exc}）")

    if component is None:
        plan.message = f"官方未提供满足 Java {required_major} 的运行时"
        say(f"Java：{plan.message}")
        return plan

    say(f"Java：本机缺少 Java {required_major}，开始自动下载 {component.label}")

    if progress:
        progress(f"准备下载 {component.label}")

    if downloader is None:
        downloader = Downloader(workers=8)

    try:
        runtime = manager.install(component, downloader, progress=_wrap_progress(progress))
    except Exception as exc:  # noqa: BLE001
        plan.message = f"下载 Java 运行时失败：{exc}"
        say(f"Java：{plan.message}")
        return plan

    plan.runtime = runtime
    plan.source = "downloaded"
    plan.downloaded = True
    plan.component = component.name
    plan.message = f"已自动下载并安装 {component.label}"
    say(f"Java：自动安装完成 → {runtime}")
    return plan


def _wrap_progress(
    progress: Callable[[str], None] | None,
) -> Callable[[int, int, int, int, str], None] | None:
    """把下载器的五参进度回调压缩成单条消息。"""
    if progress is None:
        return None

    def callback(done_files: int, total_files: int, done_bytes: int, total_bytes: int, current: str) -> None:
        if total_bytes > 0:
            percent = int(done_bytes * 100 / total_bytes)
            progress(f"下载 Java 运行时  {percent}%  {done_files}/{total_files} 个文件")
        else:
            progress(f"下载 Java 运行时  {done_files}/{total_files} 个文件")

    return callback
