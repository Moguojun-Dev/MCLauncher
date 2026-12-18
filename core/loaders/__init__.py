"""Mod 加载器安装支持。

三种加载器走两条不同的技术路线：

    Fabric            -> 官方提供 profile/json，直接落盘即可
    Forge / NeoForge  -> 下载官方 installer 并用 Java 执行

统一暴露 PROVIDERS 字典和 LoaderVersion，供界面层使用。
"""

from __future__ import annotations

from typing import Protocol

from . import fabric, forge, neoforge


class LoaderProvider(Protocol):
    key: str
    label: str

    def list_versions(self, game_version: str) -> list: ...

    def install(self, paths, game_version, loader_version, java_path=None, on_phase=None, on_line=None) -> str: ...


PROVIDERS: dict[str, object] = {
    "fabric": fabric,
    "forge": forge,
    "neoforge": neoforge,
}

PROVIDER_LABELS: dict[str, str] = {
    "fabric": "Fabric",
    "forge": "Forge",
    "neoforge": "NeoForge",
}


def get_provider(key: str):
    if key not in PROVIDERS:
        raise ValueError(f"不支持的加载器类型: {key}")
    return PROVIDERS[key]


__all__ = ["PROVIDERS", "PROVIDER_LABELS", "LoaderVersion", "get_provider"]

# 统一类型别名，方便界面层标注
LoaderVersion = fabric.LoaderVersion
