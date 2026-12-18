"""NeoForge 加载器支持。

NeoForge 是 Forge 在 1.20.2 之后分叉出来的分支，
版本号规则为「去掉 MC 版本号的 1. 前缀」，例如 MC 1.21.1 对应 NeoForge 21.1.x。

安装流程比 Forge 曲折得多，原因如下：

NeoForge 的 installer 里 `install_profile.json` 给**每个依赖库写死了完整 URL**
（官方分析明确说 "No maven-style artifact resolution is attempted"），
全部指向 `maven.neoforged.net`。而这个域名在国内**完全连不通**
（实测 TCP 握手 10s 超时，`mirrors.neoforged.net` 同样不通），
于是 installer 会逐个库超时，最后报 "These libraries failed to download"。

尝试过但**无效**的手段：
  - `--mirror <url>`：只影响少数需要动态解析的构件，写死 URL 的 70 个库不受影响
  - 给 installer 挂代理：用户环境不可控，不能依赖

真正有效的思路是 **`--offline` + 预置依赖**：
  1. 先用 `--offline` 跑一次，它会打印每一行
     「Found no cached library at <本地路径>, expecting download from <官方URL>」
     —— 这正好给出完整的「目标路径 → 官方 URL」映射，不需要自己解析 profile
  2. 把这些官方 URL 的 host 换成可用镜像，用我们自己的下载器并发拉取到对应路径
  3. 再跑一次 `--offline`，此时依赖齐备，installer 直接完成安装
"""

from __future__ import annotations

import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import requests

from ..mojang import request_headers

# 官方 maven 的完整地址（installer 内部写死的前缀）
OFFICIAL_MAVEN = "https://maven.neoforged.net/releases"

# 构件下载候选源。installer 连不上官方时，我们把它的 URL 换成这些镜像。
# BMCLAPI 会 302 到高校镜像，走的是我们自己的下载器（带 UA 伪装与退避重试）。
ARTIFACT_MIRRORS = (
    "https://bmclapi2.bangbang93.com/maven",
    "https://maven.neoforged.net/releases",
)

MAVEN_BASES = (
    "https://maven.neoforged.net/releases",
    "https://bmclapi2.bangbang93.com/maven",
)
NOFORGE_EOL = (1, 20, 1)  # NeoForge 从 1.20.2 起提供

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

# 匹配 installer --offline 输出里的「缺失库」提示
_MISSING_RE = re.compile(
    r"Found no cached library at (?P<local>.+?), "
    r"expecting download from (?P<remote>https?://\S+?), "
    r"but running in offline mode"
)


@dataclass
class LoaderVersion:
    id: str
    label: str
    stable: bool = True


def _metadata() -> list[str]:
    """读取 NeoForge 的全部版本号。

    NeoForge 官方 maven 在国内偶发超时，因此给出读超时更宽裕的设置，
    并合并多个来源的版本列表（镜像可能不完整，只取第一个是危险的）。
    """
    collected: dict[str, None] = {}
    errors: list[str] = []

    for base in MAVEN_BASES:
        url = f"{base}/net/neoforged/neoforge/maven-metadata.xml"
        try:
            response = requests.get(url, headers=request_headers(), timeout=(10, 60))
            if response.status_code != 200:
                errors.append(f"{base}: HTTP {response.status_code}")
                continue
            root = ET.fromstring(response.content)
            versions = [node.text for node in root.iter("version") if node.text]
            if not versions:
                errors.append(f"{base}: 版本列表为空")
                continue
            for version in versions:
                collected.setdefault(version, None)
        except (requests.RequestException, ET.ParseError) as exc:
            errors.append(f"{base}: {type(exc).__name__}")

    if not collected:
        raise RuntimeError(f"无法获取 NeoForge 版本列表：{'; '.join(errors)}")

    return list(collected.keys())


def neo_prefix(game_version: str) -> str:
    """把 MC 版本号映射成 NeoForge 版本前缀。"""
    parts = game_version.split(".")
    if len(parts) >= 2 and parts[0] == "1":
        return f"{parts[1]}.{parts[2] if len(parts) > 2 else '0'}"
    return game_version


def list_versions(game_version: str) -> list[LoaderVersion]:
    """列出适用于指定原版版本的 NeoForge 版本。"""
    prefix = neo_prefix(game_version) + "."
    result: list[LoaderVersion] = []
    for raw in _metadata():
        if not raw.startswith(prefix):
            continue
        result.append(LoaderVersion(id=raw, label=f"NeoForge {raw}", stable=True))
    result.reverse()
    return result


def download_installer(version: str, dest_dir: Path, on_line=None) -> Path:
    """下载 NeoForge 安装器。

    官方源 maven.neoforged.net 在国内经常连不上（实测连接超时 10s），
    因此把 BMCLAPI 镜像作为并列候选，并对限流做退避重试。
    """
    from ._installer import download_with_retry

    target = Path(dest_dir) / f"neoforge-{version}-installer.jar"
    relative = f"net/neoforged/neoforge/{version}/neoforge-{version}-installer.jar"
    urls = [f"{base}/{relative}" for base in MAVEN_BASES]

    return download_with_retry(
        urls,
        target,
        label="NeoForge",
        on_line=on_line,
        timeout=(10, 180),
    )


def _run_offline_probe(java_path: str, installer: Path, game_dir: Path) -> str:
    """用 --offline 跑一次 installer，收集它报告的缺失依赖列表。

    返回合并后的输出文本。installer 的离线模式不会发任何网络请求，
    只会逐条报告「期望从哪下载、应该放到哪」，正好用来生成下载清单。
    """
    command = [
        str(java_path), "-jar", str(installer),
        "--offline",
        "--installClient", str(game_dir),
    ]
    try:
        process = subprocess.run(
            command,
            cwd=str(game_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=600,
            creationflags=_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("NeoForge 安装器离线探测超时") from exc
    except OSError as exc:
        raise RuntimeError(f"无法执行 NeoForge 安装器：{exc}") from exc

    return (process.stdout or "") + (process.stderr or "")


def _parse_missing_libraries(output: str) -> list[tuple[Path, str]]:
    """从 --offline 输出里解析出「本地目标路径 → 官方下载地址」。"""
    found: list[tuple[Path, str]] = []
    seen: set[str] = set()
    for match in _MISSING_RE.finditer(output):
        local = match.group("local").strip()
        remote = match.group("remote").strip()
        if not local or not remote:
            continue
        key = local.lower()
        if key in seen:
            continue
        seen.add(key)
        found.append((Path(local), remote))
    return found


def _mirror_urls(remote: str) -> list[str]:
    """把安装器写死的官方 URL 换成一串候选镜像地址。"""
    urls: list[str] = []
    if remote.startswith(OFFICIAL_MAVEN):
        tail = remote[len(OFFICIAL_MAVEN):].lstrip("/")
        for base in ARTIFACT_MIRRORS:
            urls.append(f"{base}/{tail}")
    # 保留官方原址作为最后兜底（万一某个库只有官方有）
    if remote not in urls:
        urls.append(remote)
    return urls


def prefetch_libraries(
    java_path: str,
    installer: Path,
    game_dir: Path,
    on_line=None,
    workers: int = 16,
) -> int:
    """提前把 installer 需要的依赖下载到本地，绕开它写死的官方源。

    返回实际下载的库数量。
    """
    from ..downloader import DownloadTask, Downloader

    output = _run_offline_probe(java_path, installer, game_dir)
    missing = _parse_missing_libraries(output)
    if not missing:
        return 0

    if on_line:
        on_line(f"[NeoForge] 需预取 {len(missing)} 个依赖库（安装器写死的官方源在国内不可达）")

    tasks: list[DownloadTask] = []
    for dest, remote in missing:
        candidates = _mirror_urls(remote)
        tasks.append(
            DownloadTask(
                url=candidates[0],
                dest=dest,
                fallback_urls=candidates[1:],
                label=dest.name,
            )
        )

    result = Downloader(workers=workers, retries=5).run(tasks)
    if on_line:
        on_line(
            f"[NeoForge] 预取完成：成功 {len(result.succeeded)}，"
            f"跳过 {len(result.skipped)}，失败 {len(result.failed)}"
        )
    if result.failed:
        detail = result.failed[0][1]
        names = ", ".join(t.display_name for t, _ in result.failed[:3])
        raise RuntimeError(f"NeoForge 依赖预取失败（{names} 等）：{detail}")
    return len(result.succeeded) + len(result.skipped)


def install(
    paths,
    game_version: str,
    loader_version: str,
    java_path: str | None = None,
    on_phase=None,
    on_line=None,
) -> str:
    """安装 NeoForge，返回生成的版本 ID。"""
    if not java_path:
        raise RuntimeError("安装 NeoForge 需要 Java 运行时，请先在设置中确认 Java 路径")

    installer = download_installer(loader_version, paths.root / "installers", on_line=on_line)

    from ._installer import ensure_launcher_profile, find_installed_version, run_installer

    ensure_launcher_profile(paths.root, on_line=on_line)

    # 第一步：预取依赖，避免安装器自己去连不可达的官方源
    if on_phase:
        on_phase("正在预取 NeoForge 依赖库")
    prefetch_libraries(java_path, installer, paths.root, on_line=on_line)

    # 第二步：正常安装（依赖已就位，安装器不会再卡在网络）
    run_installer(
        java_path=java_path,
        installer_jar=installer,
        game_dir=paths.root,
        label="NeoForge",
        on_phase=on_phase,
        on_line=on_line,
    )

    version_id = f"neoforge-{loader_version}"
    return find_installed_version(
        paths.installed_versions(),
        expected=version_id,
        game_version=game_version,
        keyword="neoforge",
    )
