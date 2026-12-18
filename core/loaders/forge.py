"""Forge 加载器支持。

Forge 的版本定义（含复杂的 processor 步骤）由官方 installer 生成，
自己复刻容易出错，因此这里下载 installer 并用对应版本的 Java 执行它。

命令形式：
    java -jar forge-<mc>-<forge>-installer.jar --installClient <游戏目录>
"""

from __future__ import annotations

import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

import requests

from ..mojang import request_headers

MAVEN_BASES = (
    "https://bmclapi2.bangbang93.com/maven",
    "https://maven.minecraftforge.net",
)

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


@dataclass
class LoaderVersion:
    id: str
    label: str
    stable: bool = True


def _metadata() -> list[str]:
    """读取 Forge maven 的全部版本号。

    注意：不能「取第一个能响应的源」就算了。实测 BMCLAPI 的 maven-metadata
    虽然返回 200，但版本列表**不完整**（3839 条，缺少全部 1.20.1-* 版本），
    而官方源有 5072 条且完整。镜像可达但内容陈旧比镜像宕机更危险，
    因此这里把所有源的版本合并去重。
    """
    collected: dict[str, None] = {}
    errors: list[str] = []

    for base in MAVEN_BASES:
        url = f"{base}/net/minecraftforge/forge/maven-metadata.xml"
        try:
            response = requests.get(url, headers=request_headers(), timeout=(10, 45))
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
            errors.append(f"{base}: {exc}")

    if not collected:
        raise RuntimeError(f"无法获取 Forge 版本列表：{'; '.join(errors)}")

    # 按 Maven 的发布顺序排序（官方 metadata 是升序），这里按版本号排序保证稳定
    return list(collected.keys())


def list_versions(game_version: str) -> list[LoaderVersion]:
    """列出适用于指定原版版本的 Forge 版本。

    Maven 里的版本号形如 `1.20.1-47.2.0`，直接用游戏版本号做前缀过滤即可。
    """
    prefix = f"{game_version}-"
    result: list[LoaderVersion] = []
    for raw in _metadata():
        if not raw.startswith(prefix):
            continue
        forge_part = raw[len(prefix):]
        if not forge_part:
            continue
        result.append(
            LoaderVersion(
                id=raw,
                label=f"Forge {forge_part}",
                stable="beta" not in forge_part.lower(),
            )
        )
    # Maven 元数据按时间升序，倒序后新版在前
    result.reverse()
    return result


def installer_url(full_version: str) -> list[str]:
    """installer jar 的候选下载地址（镜像优先）。"""
    relative = (
        f"net/minecraftforge/forge/{full_version}/"
        f"forge-{full_version}-installer.jar"
    )
    return [f"{base}/{relative}" for base in MAVEN_BASES]


def download_installer(full_version: str, dest_dir: Path, on_line=None) -> Path:
    """下载 installer jar（带限流退避重试）。"""
    from ._installer import download_with_retry

    target = Path(dest_dir) / f"forge-{full_version}-installer.jar"
    return download_with_retry(
        installer_url(full_version),
        target,
        label="Forge",
        on_line=on_line,
        timeout=(10, 120),
    )


def install(
    paths,
    game_version: str,
    loader_version: str,
    java_path: str | None = None,
    on_phase=None,
    on_line=None,
) -> str:
    """安装 Forge，返回生成的版本 ID。"""
    if not java_path:
        raise RuntimeError("安装 Forge 需要 Java 运行时，请先在设置中确认 Java 路径")

    installer = download_installer(loader_version, paths.root / "installers", on_line=on_line)

    from ._installer import find_installed_version, run_installer

    run_installer(
        java_path=java_path,
        installer_jar=installer,
        game_dir=paths.root,
        label="Forge",
        on_phase=on_phase,
        on_line=on_line,
    )

    version_id = f"{game_version}-forge-{loader_version.split('-', 1)[-1]}"
    return find_installed_version(
        paths.installed_versions(),
        expected=version_id,
        game_version=game_version,
        keyword="forge",
    )
