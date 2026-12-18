"""Java 运行时探测、版本识别与自动匹配。

Minecraft 不同版本对 Java 的要求差异很大：

    <= 1.16.5      Java 8
    1.17.x         Java 16（实践中用 17 也可）
    1.18 ~ 1.20.4  Java 17
    >= 1.20.5      Java 21

权威依据是版本 JSON 里的 `javaVersion.majorVersion` 字段，
下面的映射表只在旧版本缺失该字段时兜底。

探测优先读 JDK 自带的 `release` 文件（秒级、无需启动进程），
失败才回退到执行 `java -version`。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# Windows 下避免弹出黑框
_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


@dataclass(frozen=True)
class JavaRuntime:
    """一个可用的 Java 运行时。"""

    path: Path
    major: int          # 主版本号，8 / 17 / 21 ...
    version: str        # 完整版本串，例如 21.0.12
    arch: str = "unknown"
    vendor: str = "unknown"

    @property
    def is_64bit(self) -> bool:
        return "64" in self.arch.lower()

    def __str__(self) -> str:  # pragma: no cover - 展示用
        return f"Java {self.version} ({self.vendor})"


# ---------------------------------------------------------------------------
# 版本号解析
# ---------------------------------------------------------------------------

def parse_major(version: str) -> int:
    """把 Java 版本串归一化成主版本号。

    "1.8.0_402" -> 8      "21.0.12" -> 21      "17" -> 17
    """
    text = version.strip().strip('"')
    if not text:
        return 0
    m = re.match(r"^(\d+)", text)
    if not m:
        return 0
    first = int(m.group(1))
    if first == 1:
        m2 = re.match(r"^1\.(\d+)", text)
        return int(m2.group(1)) if m2 else 1
    return first


def parse_mc_version(version_id: str) -> tuple[int, ...] | None:
    """把 MC 版本号解析成可比较的元组。

    "1.20.4" -> (1, 20, 4)     "24w14a" -> None（快照，交由调用方兜底）
    """
    m = re.match(r"^(\d+(?:\.\d+)*)", version_id)
    if not m:
        return None
    try:
        return tuple(int(x) for x in m.group(1).split("."))
    except ValueError:
        return None


# 版本号 -> Java 主版本的兜底映射表（仅在版本 JSON 未声明时使用）
# 顺序很重要：从高到低匹配
_JAVA_REQUIREMENT_TABLE: tuple[tuple[tuple[int, ...], int], ...] = (
    ((1, 20, 5), 21),
    ((1, 18), 17),
    ((1, 17), 17),   # 官方标 16，但 16 已极难获取且 17 兼容良好
    ((1, 12), 8),
    ((0,), 8),
)

# 新版命名方案（如 26.1）无法从版本号推断 Java 需求，
# 兜底给当前已知的最新要求。真实场景请务必传入 json 里声明的 majorVersion。
LATEST_KNOWN_JAVA = 25


def required_java_major(version_id: str, declared: int | None = None) -> int:
    """推导某个 MC 版本所需的 Java 主版本。

    declared 来自版本 JSON 的 javaVersion.majorVersion，**优先级最高**，
    这是唯一权威来源（例如 26.1 需要 Java 25，无法从版本号推断出来）。
    """
    if declared:
        return int(declared)

    parsed = parse_mc_version(version_id)
    if parsed is None:
        # 快照版本（如 24w14a）：按最新要求处理
        return LATEST_KNOWN_JAVA

    if parsed[0] >= 2:
        # 新命名方案（26.x 之类），版本号不再编码 Java 需求
        return LATEST_KNOWN_JAVA

    for threshold, major in _JAVA_REQUIREMENT_TABLE:
        if parsed >= threshold:
            return major

    return 8


# ---------------------------------------------------------------------------
# 单个运行时探测
# ---------------------------------------------------------------------------

def _read_release_file(java_exe: Path) -> dict[str, str]:
    """向上查找 JDK 根目录下的 release 文件并解析成字典。"""
    for parent in list(java_exe.parents)[:4]:
        release = parent / "release"
        if not release.is_file():
            continue
        data: dict[str, str] = {}
        try:
            for line in release.read_text(encoding="utf-8", errors="ignore").splitlines():
                if "=" not in line:
                    continue
                key, _, value = line.partition("=")
                data[key.strip()] = value.strip().strip('"')
        except OSError:
            continue
        return data
    return {}


def _probe_by_process(java_exe: Path) -> JavaRuntime | None:
    """执行 java -version 解析输出版本，作为 release 文件的兜底方案。"""
    try:
        proc = subprocess.run(
            [str(java_exe), "-version"],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    text = (proc.stderr or "") + "\n" + (proc.stdout or "")
    m = re.search(r'version "([^"]+)"', text)
    if not m:
        return None
    version = m.group(1)

    vendor = "unknown"
    if "Temurin" in text:
        vendor = "Eclipse Temurin"
    elif "AdoptOpenJDK" in text:
        vendor = "AdoptOpenJDK"
    elif "Zulu" in text:
        vendor = "Azul Zulu"
    elif "Corretto" in text:
        vendor = "Amazon Corretto"
    elif "Microsoft" in text:
        vendor = "Microsoft"
    elif "OpenJDK" in text:
        vendor = "OpenJDK"

    return JavaRuntime(
        path=java_exe,
        major=parse_major(version),
        version=version,
        arch=current_arch_guess(),
        vendor=vendor,
    )


def current_arch_guess() -> str:
    from .rules import current_arch

    return current_arch()


def probe_java(java_exe: Path | str) -> JavaRuntime | None:
    """探测一个 java 可执行文件，返回运行时信息；不可用返回 None。"""
    java_exe = Path(java_exe)
    if not java_exe.is_file():
        return None

    info = _read_release_file(java_exe)
    if info.get("JAVA_VERSION"):
        version = info["JAVA_VERSION"]
        major = parse_major(version)
        if major:
            return JavaRuntime(
                path=java_exe,
                major=major,
                version=version,
                arch=info.get("OS_ARCH", "unknown"),
                vendor=info.get("IMPLEMENTOR", "unknown"),
            )

    return _probe_by_process(java_exe)


# ---------------------------------------------------------------------------
# 系统扫描
# ---------------------------------------------------------------------------

def _search_roots() -> list[Path]:
    """列出可能存放 JDK 的根目录（只扫一层子目录，保证速度）。"""
    roots: list[Path] = []

    if sys.platform == "win32":
        program_files = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        program_files_x86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        local_appdata = os.environ.get("LOCALAPPDATA")
        local = Path(local_appdata) if local_appdata else None

        vendors = [
            "Java", "Eclipse Adoptium", "Eclipse Foundation", "Microsoft",
            "Zulu", "BellSoft", "Amazon Corretto", "Semeru", "AdoptOpenJDK",
            "RedHat", "SapMachine", "GraalVM", "OpenJDK", "JetBrains",
            "Android", "IBM",
        ]
        for base in (program_files, program_files_x86):
            for vendor in vendors:
                candidate = base / vendor
                if candidate.is_dir():
                    roots.append(candidate)

        for vendor in ("Eclipse Adoptium", "Microsoft", "Java", "Zulu"):
            if local and (local / "Programs" / vendor).is_dir():
                roots.append(local / "Programs" / vendor)

        if local and (local / "Programs" / "JetBrains").is_dir():
            # JetBrains 交给 IDE 管理的运行时（常见于开发机）
            roots.append(local / "Programs" / "JetBrains")

    elif sys.platform == "darwin":
        roots.append(Path("/Library/Java/JavaVirtualMachines"))
        roots.append(Path.home() / "Library/Java/JavaVirtualMachines")
    else:
        for base in ("/usr/lib/jvm", "/usr/java", "/opt/java", str(Path.home() / ".sdkman/candidates/java")):
            path = Path(base)
            if path.is_dir():
                roots.append(path)

    return roots


def _iter_java_exes(root: Path, max_depth: int = 3):
    """在 root 下有限深度地搜索 java 可执行文件。"""
    exe_name = "java.exe" if sys.platform == "win32" else "java"
    root = Path(root)

    def walk(path: Path, depth: int):
        if depth > max_depth:
            return
        try:
            entries = list(path.iterdir())
        except (OSError, PermissionError):
            return
        for entry in entries:
            try:
                if entry.is_file() and entry.name == exe_name:
                    # 只接受 .../bin/java 结构
                    if entry.parent.name == "bin":
                        yield entry
                elif entry.is_dir():
                    yield from walk(entry, depth + 1)
            except OSError:
                continue

    if root.is_file():
        if root.name == exe_name:
            yield root
        return
    yield from walk(root, 0)


def scan_java_runtimes(extra_paths: list[Path] | None = None) -> list[JavaRuntime]:
    """扫描系统上所有可用的 Java 运行时，去重后按主版本降序返回。"""
    candidates: list[Path] = []

    # 1) 用户显式配置的路径优先
    if extra_paths:
        candidates.extend(extra_paths)

    # 2) JAVA_HOME
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        candidates.append(Path(java_home) / "bin" / ("java.exe" if sys.platform == "win32" else "java"))

    # 3) PATH 里的 java
    which = shutil.which("java")
    if which:
        candidates.append(Path(which))

    # 4) 各厂商安装目录
    for root in _search_roots():
        candidates.extend(_iter_java_exes(root))

    runtimes: list[JavaRuntime] = []
    seen: set[str] = set()
    for exe in candidates:
        try:
            key = str(exe.resolve()).lower()
        except OSError:
            key = str(exe).lower()
        if key in seen:
            continue
        seen.add(key)

        runtime = probe_java(exe)
        if runtime and runtime.major:
            runtimes.append(runtime)

    runtimes.sort(key=lambda r: (r.major, r.version), reverse=True)
    return runtimes


def scan_bundled_runtimes(runtime_root: Path) -> list[JavaRuntime]:
    """扫描官方启动器自带的 runtime 目录（形如 runtime/java-runtime-delta/windows-x64/...）。"""
    found: list[JavaRuntime] = []
    if not Path(runtime_root).is_dir():
        return found
    for exe in _iter_java_exes(Path(runtime_root), max_depth=5):
        runtime = probe_java(exe)
        if runtime and runtime.major:
            found.append(runtime)
    found.sort(key=lambda r: r.major, reverse=True)
    return found


# ---------------------------------------------------------------------------
# 匹配策略
# ---------------------------------------------------------------------------

def select_java(
    runtimes: list[JavaRuntime],
    required_major: int,
) -> JavaRuntime | None:
    """为指定 Java 主版本需求挑选最合适的运行时。

    策略：
      1. 主版本完全一致 —— 优先取版本号最高的
      2. 需求 >= 16 时允许向上兼容（例如要 16 用 17 跑）
      3. Java 8 的需求绝不允许用高版本顶替，因为大量老 Mod 会在高版本下崩溃
    """
    if not runtimes:
        return None

    exact = [r for r in runtimes if r.major == required_major]
    if exact:
        return max(exact, key=lambda r: r.version)

    if required_major >= 16:
        higher = [r for r in runtimes if r.major > required_major]
        if higher:
            return min(higher, key=lambda r: (r.major, r.version))

    return None
