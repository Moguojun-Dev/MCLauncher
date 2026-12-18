"""Minecraft 版本 JSON 的解析与继承合并。

现代启动器最核心的数据结构。需要处理三个棘手问题：

1. **新旧参数格式**：1.13 之前用 `minecraftArguments` 字符串，
   之后改成带 rules 的 `arguments` 对象。
2. **库文件的平台规则**：`rules` 决定某个库在当前系统是否要下载。
3. **inheritsFrom 继承**：Forge / Fabric / NeoForge 生成的版本 JSON 只有增量，
   必须把父版本（原版）合并进来才能组成完整可启动的定义。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .paths import GamePaths
from .rules import allowed_by_rules, current_os


# ---------------------------------------------------------------------------
# 库文件
# ---------------------------------------------------------------------------

@dataclass
class Library:
    """一条 library 定义（对应 version JSON 里 libraries 数组的一项）。"""

    name: str
    raw: dict[str, Any] = field(default_factory=dict)

    # ---- 坐标解析 -----------------------------------------------------
    @property
    def _parts(self) -> list[str]:
        return self.name.split(":")

    @property
    def group(self) -> str:
        return self._parts[0] if self._parts else ""

    @property
    def artifact(self) -> str:
        return self._parts[1] if len(self._parts) > 1 else ""

    @property
    def version(self) -> str:
        # name 形如 group:artifact:version[:classifier][@ext]
        if len(self._parts) < 3:
            return ""
        return self._parts[2].split("@")[0]

    @property
    def extension(self) -> str:
        if len(self._parts) >= 3 and "@" in self._parts[2]:
            return self._parts[2].split("@", 1)[1]
        return "jar"

    def maven_relative_path(self, classifier: str | None = None) -> str:
        """按 Maven 仓库布局生成相对路径。"""
        group_path = self.group.replace(".", "/")
        filename = f"{self.artifact}-{self.version}"
        if classifier:
            filename += f"-{classifier}"
        filename += f".{self.extension}"
        return f"{group_path}/{self.artifact}/{self.version}/{filename}"

    # ---- 规则 ---------------------------------------------------------
    @property
    def rules(self) -> list[dict[str, Any]] | None:
        return self.raw.get("rules")

    @property
    def repository(self) -> str | None:
        """该库声明的专属仓库地址。

        Fabric / Forge 的库常常没有 downloads.artifact.url，
        而是用顶层 `url` 字段指向自家 maven（例如 https://maven.fabricmc.net/）。
        忽略它就会去错误的主机找文件，得到 404。
        """
        url = self.raw.get("url")
        if isinstance(url, str) and url.strip():
            return url.strip()
        return None

    def is_allowed(self, features: Mapping[str, bool] | None = None) -> bool:
        """在指定平台特性下该库是否需要。"""
        if not allowed_by_rules(self.rules, features):
            return False
        # 少数老库用 os.name 显式限制平台
        os_names = self.raw.get("os")
        if isinstance(os_names, dict):
            names = os_names.get("name")
            if names and current_os() != names:
                return False
        return True

    # ---- 原生库 -------------------------------------------------------
    @property
    def natives(self) -> dict[str, str] | None:
        return self.raw.get("natives")

    def native_classifier(self, arch_64: bool = True) -> str | None:
        """返回当前平台对应的 natives classifier，例如 natives-windows-x86_64。"""
        natives = self.natives
        if not natives:
            return None

        key = current_os()
        classifier = natives.get(key)
        if not classifier:
            # 不同年代的版本对 macOS / Linux 的写法不一致，做一层别名兼容
            alias = {"osx": "macos", "macos": "osx", "linux": "unix"}.get(key)
            if alias:
                classifier = natives.get(alias)
        if not classifier:
            return None
        return classifier.replace("${arch}", "64" if arch_64 else "32")

    def extract_rules(self) -> list[str] | None:
        extract = self.raw.get("extract")
        if isinstance(extract, dict):
            return extract.get("exclude")
        return None


# ---------------------------------------------------------------------------
# 完整版本定义
# ---------------------------------------------------------------------------

class VersionJSON:
    """一个已合并继承关系的版本定义。"""

    def __init__(self, raw: dict[str, Any], version_id: str) -> None:
        self.raw = raw
        self.id = version_id

    # ---- 基础字段 -----------------------------------------------------
    @property
    def main_class(self) -> str:
        return self.raw.get("mainClass", "")

    @property
    def inherits_from(self) -> str | None:
        return self.raw.get("inheritsFrom")

    @property
    def asset_index(self) -> dict[str, Any] | None:
        return self.raw.get("assetIndex")

    @property
    def assets_id(self) -> str:
        idx = self.asset_index
        if idx:
            return idx.get("id", "legacy")
        return self.raw.get("assets", "legacy")

    @property
    def libraries(self) -> list[Library]:
        return [Library(item.get("name", ""), item) for item in self.raw.get("libraries", [])]

    @property
    def java_version(self) -> dict[str, Any] | None:
        return self.raw.get("javaVersion")

    @property
    def java_major(self) -> int | None:
        jv = self.java_version
        if jv and jv.get("majorVersion"):
            return int(jv["majorVersion"])
        return None

    @property
    def java_component(self) -> str | None:
        """版本声明的官方运行时组件名（如 java-runtime-epsilon）。

        有它就能精确下载到官方分发的那一份 Java，不必猜。
        """
        jv = self.java_version
        if jv and jv.get("component"):
            return str(jv["component"])
        return None

    def required_java(self) -> int:
        """该版本需要的 Java 主版本，声明值优先。"""
        from .java import required_java_major

        return required_java_major(self.id, self.java_major)

    @property
    def client_download(self) -> dict[str, Any] | None:
        downloads = self.raw.get("downloads")
        if isinstance(downloads, dict):
            return downloads.get("client")
        return None

    @property
    def logging(self) -> dict[str, Any] | None:
        return self.raw.get("logging")

    @property
    def type(self) -> str:
        return self.raw.get("type", "release")

    @property
    def uses_bootstrap_launcher(self) -> bool:
        """该版本是否通过 cpw.mods 的 BootstrapLauncher 启动（Forge / NeoForge）。

        这个判断决定了「原版客户端 jar 要不要进 classpath」，两种加载器
        的需求是**相反**的：

        - Fabric 的 KnotClient 需要在 classpath 上看到原版 jar，
          它在运行时对原版类做 patch，没有原版 jar 就起不来。
        - Forge / NeoForge 的 BootstrapLauncher 会搭建 JPMS 模块层，
          其中 Forge 的 srg 客户端 jar 已经完整重映射并替换了原版 jar，
          两个 jar 都含 `net.minecraft.server` 等包，同时出现会直接抛
            java.lang.module.ResolutionException:
                Module minecraft contains package net.minecraft.server,
                module _1._20._1 exports package net.minecraft.server to minecraft
          因此必须把原版 jar 排除在外。
        """
        main = (self.main_class or "").lower()
        if "bootstraplauncher" in main or "modlauncher" in main:
            return True
        # 兜底：Forge 通过 -DignoreList 声明要忽略哪些 jar，
        # 这个参数只有 bootstrap 体系才会带。
        return any("ignoreList=" in arg for arg in self.jvm_arguments({}))

    # ---- 参数 ---------------------------------------------------------
    def jvm_arguments(self, features: Mapping[str, bool] | None = None) -> list[str]:
        return self._collect_arguments("jvm", features)

    def game_arguments(self, features: Mapping[str, bool] | None = None) -> list[str]:
        args = self._collect_arguments("game", features)
        if args:
            return args
        # 兼容 1.13 之前的字符串格式
        legacy = self.raw.get("minecraftArguments")
        if legacy:
            return legacy.split()
        return []

    def _collect_arguments(
        self, key: str, features: Mapping[str, bool] | None
    ) -> list[str]:
        arguments = self.raw.get("arguments")
        if not isinstance(arguments, dict):
            return []
        entries = arguments.get(key)
        if not isinstance(entries, list):
            return []

        result: list[str] = []
        for entry in entries:
            if isinstance(entry, str):
                result.append(entry)
            elif isinstance(entry, dict):
                if allowed_by_rules(entry.get("rules"), features):
                    value = entry.get("value")
                    if isinstance(value, str):
                        result.append(value)
                    elif isinstance(value, list):
                        result.extend(str(v) for v in value)
        return result

    def legacy_arguments(self) -> bool:
        """是否使用了 1.13 之前的旧参数格式。"""
        return "minecraftArguments" in self.raw and not isinstance(
            self.raw.get("arguments"), dict
        )

    def to_dict(self) -> dict[str, Any]:
        return self.raw


# ---------------------------------------------------------------------------
# 加载与继承合并
# ---------------------------------------------------------------------------

def _library_key(item: dict[str, Any]) -> str:
    """计算库的唯一标识，用于冲突消解。

    关键：**不含版本号**。Maven 的冲突消解以 group:artifact 为单位，
    同一构件的不同版本只能保留一个。

    踩过的坑：原版 1.21.4 自带 ASM 9.6，Fabric 自带 ASM 9.10.1。
    若按完整坐标去重，两份 ASM 会同时进入 classpath，
    Fabric 启动时会直接抛
        IllegalStateException: duplicate ASM classes found on classpath
    """
    name = item.get("name", "")
    if not name:
        return ""

    # name 形如 group:artifact:version[:classifier][@ext]
    parts = name.split(":")
    if len(parts) < 3:
        return name

    classifier = ""
    if len(parts) >= 4:
        classifier = ":" + parts[3].split("@")[0]
    return f"{parts[0]}:{parts[1]}{classifier}"


def _merge_libraries(
    parent: list[dict[str, Any]], child: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """合并 libraries：同构件由子版本覆盖父版本，且保持父在前、子在后。

    顺序有讲究 —— classpath 里父版本库在前、加载器库在后，
    否则 Forge 覆盖掉的库可能被原版抢先。

    去重以 group:artifact 为单位（见 _library_key），子版本的同名库
    会**原地替换**父版本，保证同一构件只有一个版本进入 classpath。
    """
    merged: list[dict[str, Any]] = []
    index: dict[str, int] = {}

    for item in parent:
        key = _library_key(item)
        if key and key in index:
            merged[index[key]] = item
        else:
            index[key] = len(merged)
            merged.append(item)

    for item in child:
        key = _library_key(item)
        if key and key in index:
            merged[index[key]] = item
        else:
            index[key] = len(merged)
            merged.append(item)

    return merged


def _merge_arguments(parent: dict[str, Any], child: dict[str, Any]) -> dict[str, Any]:
    """合并 arguments，按 game / jvm 分组拼接。"""
    result: dict[str, Any] = {}

    for key in ("game", "jvm"):
        combined: list[Any] = []
        p = parent.get(key)
        c = child.get(key)
        if isinstance(p, list):
            combined.extend(p)
        if isinstance(c, list):
            combined.extend(c)
        if combined:
            result[key] = combined

    return result


# 子版本一旦出现就完全覆盖父版本的字段
_OVERRIDE_KEYS = (
    "mainClass",
    "assetIndex",
    "assets",
    "downloads",
    "javaVersion",
    "logging",
    "type",
    "releaseTime",
    "time",
    "minecraftArguments",
    "complianceLevel",
    "minimumLauncherVersion",
    "clientVersion",
)


def merge_version(parent: dict[str, Any], child: dict[str, Any]) -> dict[str, Any]:
    """把父版本定义合并进子版本定义，返回完整的版本 JSON。"""
    merged: dict[str, Any] = dict(parent)

    for key in _OVERRIDE_KEYS:
        if key in child:
            merged[key] = child[key]

    merged["id"] = child.get("id", parent.get("id"))
    if "inheritsFrom" in child:
        merged["inheritsFrom"] = child["inheritsFrom"]
    elif "inheritsFrom" in parent:
        merged["inheritsFrom"] = parent["inheritsFrom"]

    merged["libraries"] = _merge_libraries(
        parent.get("libraries", []) or [], child.get("libraries", []) or []
    )

    if isinstance(child.get("arguments"), dict) or isinstance(parent.get("arguments"), dict):
        merged["arguments"] = _merge_arguments(
            parent.get("arguments") or {}, child.get("arguments") or {}
        )

    # 保留父版本的其他自定义字段
    for key, value in parent.items():
        merged.setdefault(key, value)

    return merged


def load_version(paths: GamePaths, version_id: str) -> VersionJSON:
    """加载版本 JSON，并递归解析 inheritsFrom 形成完整定义。"""
    raw = _load_raw(paths, version_id)
    return VersionJSON(raw, version_id)


def _load_raw(paths: GamePaths, version_id: str, _depth: int = 0) -> dict[str, Any]:
    if _depth > 10:
        raise ValueError(f"版本继承层数过深，可能存在循环引用: {version_id}")

    path = paths.version_json(version_id)
    if not path.is_file():
        raise FileNotFoundError(f"版本 {version_id} 未安装（缺少 {path}）")

    with open(path, "r", encoding="utf-8") as fp:
        data = json.load(fp)

    parent_id = data.get("inheritsFrom")
    if not parent_id:
        return data

    parent_raw = _load_raw(paths, parent_id, _depth + 1)
    return merge_version(parent_raw, data)


def version_jar_path(paths: GamePaths, version: VersionJSON) -> Path:
    """定位该版本实际使用的客户端 jar。

    加载器版本通常不自己带 jar，而是继承原版的 jar。
    """
    if version.client_download or version.inherits_from is None:
        return paths.version_jar(version.id)

    if version.inherits_from:
        # 自身目录下没有 jar 就回退到父版本
        own = paths.version_jar(version.id)
        if own.is_file():
            return own
        return paths.version_jar(version.inherits_from)

    return paths.version_jar(version.id)


def client_jar_candidates(paths: GamePaths, version: VersionJSON) -> list[Path]:
    """所有可能存放客户端 jar 的路径，按优先级排序。"""
    candidates: list[Path] = []
    if version.inherits_from:
        candidates.append(paths.version_jar(version.inherits_from))
    candidates.append(paths.version_jar(version.id))

    if version.inherits_from:
        # 再往上一层（Forge 继承原版，原版可能还继承别的）
        parent_json = paths.version_json(version.inherits_from)
        if parent_json.is_file():
            try:
                with open(parent_json, "r", encoding="utf-8") as fp:
                    parent_data = json.load(fp)
                grand = parent_data.get("inheritsFrom")
                if grand:
                    candidates.append(paths.version_jar(grand))
            except (OSError, json.JSONDecodeError):
                pass

    seen: set[str] = set()
    unique: list[Path] = []
    for path in candidates:
        key = str(path).lower()
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique
