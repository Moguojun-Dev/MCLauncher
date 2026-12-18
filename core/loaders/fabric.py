"""Fabric 加载器支持。

Fabric 官方提供了 profile/json 接口，直接返回一份继承原版的完整版本定义，
所以安装只需要把 JSON 落到 versions 目录，不需要启动任何 Java 进程 ——
这也是 Fabric 安装比 Forge 快得多的原因。
"""

from __future__ import annotations

from dataclasses import dataclass

import requests

from ..mojang import request_headers

META_BASES = (
    "https://meta.fabricmc.net/v2",
    "https://bmclapi2.bangbang93.com/fabric-meta/v2",
)


@dataclass
class LoaderVersion:
    """一个可安装的加载器版本。"""

    id: str
    label: str
    stable: bool = True


def _get_json(path: str, timeout: tuple[int, int] = (10, 45)):
    """依次尝试镜像源，返回第一个成功结果。"""
    last_error: Exception | None = None
    for base in META_BASES:
        try:
            response = requests.get(
                f"{base}{path}", headers=request_headers(), timeout=timeout
            )
            if response.status_code == 200:
                return response.json()
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
    raise RuntimeError(f"无法获取 Fabric 元数据（{path}）：{last_error}")


def list_versions(game_version: str) -> list[LoaderVersion]:
    """列出某个原版版本可用的 Fabric 加载器版本。"""
    data = _get_json(f"/versions/loader/{game_version}")
    versions: list[LoaderVersion] = []
    for entry in data:
        loader = entry.get("loader", {})
        version_id = loader.get("version")
        if not version_id:
            continue
        versions.append(
            LoaderVersion(
                id=version_id,
                label=f"Fabric {version_id}" + ("（稳定）" if loader.get("stable") else ""),
                stable=bool(loader.get("stable")),
            )
        )
    return versions


def build_profile(game_version: str, loader_version: str) -> dict:
    """获取继承原版的完整版本 JSON。"""
    return _get_json(f"/versions/loader/{game_version}/{loader_version}/profile/json")


def install(
    paths,
    game_version: str,
    loader_version: str,
    java_path: str | None = None,
    on_phase=None,
    on_line=None,
) -> str:
    """安装 Fabric，返回生成的版本 ID。"""
    if on_phase:
        on_phase("获取 Fabric 版本定义")

    profile = build_profile(game_version, loader_version)
    version_id = profile.get("id") or f"fabric-loader-{loader_version}-{game_version}"
    profile["id"] = version_id
    profile.setdefault("inheritsFrom", game_version)
    profile["type"] = profile.get("type", "release")

    target_dir = paths.version_dir(version_id)
    target_dir.mkdir(parents=True, exist_ok=True)

    import json

    target = target_dir / f"{version_id}.json"
    with open(target, "w", encoding="utf-8") as fp:
        json.dump(profile, fp, indent=2, ensure_ascii=False)

    if on_line:
        on_line(f"[Fabric] 已生成版本定义 {version_id}")

    return version_id
