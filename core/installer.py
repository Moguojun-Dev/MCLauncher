"""版本安装流水线：把一份版本 JSON 变成可启动的完整游戏目录。

安装流程（分阶段，每阶段结束会回调通知 UI）：

    1. 解析继承链，补齐每一层的 version json
    2. 下载 client.jar（归属原版那一层）
    3. 下载 libraries（按 rules 过滤平台）
    4. 下载 natives 分类库
    5. 下载资源索引 asset index
    6. 下载全部资源文件（hash 寻址）
    7. 解压 natives 动态库到版本目录
    8. 为老版本生成 legacy 虚拟资源目录
"""

from __future__ import annotations

import json
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .downloader import DownloadTask, Downloader
from .mojang import DownloadSource, MojangAPI
from .paths import GamePaths
from .rules import current_arch
from .version import Library, VersionJSON, load_version

# 安装阶段判定平台适用性时使用的默认特性开关
DEFAULT_FEATURES: dict[str, bool] = {
    "is_demo_user": False,
    "has_custom_resolution": False,
    "has_quick_plays_support": False,
    "is_quick_play_singleplayer": False,
    "is_quick_play_multiplayer": False,
    "is_quick_play_realms": False,
}


def is_64bit_platform() -> bool:
    return current_arch() in ("x86_64", "arm64")


@dataclass
class InstallReport:
    """安装结果汇总。"""

    version_id: str
    downloaded: int = 0
    skipped: int = 0
    failed: list[tuple[DownloadTask, str]] = field(default_factory=list)
    version: VersionJSON | None = None

    @property
    def ok(self) -> bool:
        return not self.failed

    def summary(self) -> str:
        parts = [f"新下载 {self.downloaded} 个", f"已存在 {self.skipped} 个"]
        if self.failed:
            parts.append(f"失败 {len(self.failed)} 个")
        return "，".join(parts)


ProgressCallback = Callable[[int, int, int, int, str], None]
PhaseCallback = Callable[[str], None]


class VersionInstaller:
    """负责把一个版本完整安装到本地游戏目录。"""

    def __init__(
        self,
        paths: GamePaths,
        api: MojangAPI,
        *,
        workers: int = 16,
        on_phase: PhaseCallback | None = None,
        on_progress: ProgressCallback | None = None,
        source: DownloadSource | None = None,
    ) -> None:
        self.paths = paths
        self.api = api
        self.source = source or api.source
        self.workers = workers
        self.on_phase = on_phase or (lambda name: None)
        self.on_progress = on_progress

    # ------------------------------------------------------------------
    # 版本 JSON 继承链
    # ------------------------------------------------------------------
    def _read_raw(self, version_id: str) -> dict[str, Any] | None:
        path = self.paths.version_json(version_id)
        if not path.is_file():
            return None
        try:
            with open(path, "r", encoding="utf-8") as fp:
                return json.load(fp)
        except (OSError, json.JSONDecodeError):
            return None

    def save_version_json(self, version_id: str, data: dict[str, Any]) -> Path:
        path = self.paths.version_json(version_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fp:
            json.dump(data, fp, indent=2, ensure_ascii=False)
        return path

    def ensure_version_chain(self, version_id: str) -> list[str]:
        """确保版本及其所有祖先的 json 都在本地，返回 id 列表（自身在前）。"""
        chain: list[str] = []
        current: str | None = version_id
        guard = 0

        while current:
            guard += 1
            if guard > 10:
                raise ValueError(f"版本继承链异常，可能存在循环: {version_id}")

            data = self._read_raw(current)
            if data is None:
                # 本地缺失，从元数据 API 拉取（原版版本走这条路）
                data = self.api.fetch_version_json_by_id(current)
                self.save_version_json(current, data)

            chain.append(current)
            current = data.get("inheritsFrom")

        return chain

    # ------------------------------------------------------------------
    # 任务构建
    # ------------------------------------------------------------------
    def _client_jar_tasks(self, chain: list[str]) -> list[DownloadTask]:
        """为继承链上每一层里声明了 client 下载的版本准备 jar 任务。"""
        tasks: list[DownloadTask] = []
        for version_id in chain:
            data = self._read_raw(version_id) or {}
            downloads = data.get("downloads")
            if not isinstance(downloads, dict):
                continue
            client = downloads.get("client")
            if not isinstance(client, dict):
                continue

            dest = self.paths.version_jar(version_id)
            primary = self.source.client_jar_url(version_id, client.get("url"))
            fallbacks: list[str] = []
            declared = client.get("url")
            if declared and declared != primary:
                fallbacks.append(declared)

            tasks.append(
                DownloadTask(
                    url=primary or declared or "",
                    dest=dest,
                    sha1=client.get("sha1"),
                    size=client.get("size"),
                    fallback_urls=fallbacks,
                    label=f"{version_id}.jar",
                )
            )
        return tasks

    def _library_tasks(
        self,
        version: VersionJSON,
        features: Mapping[str, bool],
    ) -> tuple[list[DownloadTask], list[tuple[Library, Path]]]:
        """生成库文件下载任务，并返回需要解压的 natives 列表。"""
        tasks: list[DownloadTask] = []
        natives: list[tuple[Library, Path]] = []
        arch_64 = is_64bit_platform()

        for lib in version.libraries:
            if not lib.is_allowed(features):
                continue

            downloads = lib.raw.get("downloads")
            downloads = downloads if isinstance(downloads, dict) else {}
            artifact = downloads.get("artifact")

            handled = False
            if isinstance(artifact, dict) and artifact.get("path"):
                rel_path = artifact["path"]
                dest = self.paths.libraries_dir / rel_path
                primary = self.source.library_url(rel_path, artifact.get("url"))
                fallbacks = []
                if artifact.get("url") and artifact["url"] != primary:
                    fallbacks.append(artifact["url"])
                extras = self.source.library_fallback_urls(rel_path)
                for extra in extras:
                    if extra and extra not in fallbacks:
                        fallbacks.append(extra)

                tasks.append(
                    DownloadTask(
                        url=primary or artifact.get("url") or "",
                        dest=dest,
                        sha1=artifact.get("sha1"),
                        size=artifact.get("size"),
                        fallback_urls=fallbacks,
                        label=dest.name,
                    )
                )
                handled = True

            # 原生库（老版本需要解压到 natives 目录）
            classifier = lib.native_classifier(arch_64)
            if classifier:
                classifiers = downloads.get("classifiers")
                info = None
                if isinstance(classifiers, dict):
                    info = classifiers.get(classifier)

                if isinstance(info, dict) and info.get("path"):
                    rel_path = info["path"]
                    dest = self.paths.libraries_dir / rel_path
                    primary = self.source.library_url(rel_path, info.get("url"))
                    fallbacks = []
                    if info.get("url") and info["url"] != primary:
                        fallbacks.append(info["url"])
                    extras = self.source.library_fallback_urls(rel_path)
                    for extra in extras:
                        if extra and extra not in fallbacks:
                            fallbacks.append(extra)

                    tasks.append(
                        DownloadTask(
                            url=primary or info.get("url") or "",
                            dest=dest,
                            sha1=info.get("sha1"),
                            size=info.get("size"),
                            fallback_urls=fallbacks,
                            label=dest.name,
                        )
                    )
                    natives.append((lib, dest))
                    handled = True
                elif not isinstance(downloads.get("classifiers"), dict):
                    # 老式写法：没有 downloads 字段，直接按 maven 约定拼路径
                    rel_path = lib.maven_relative_path(classifier)
                    dest = self.paths.libraries_dir / rel_path
                    fallbacks: list[str] = []
                    repository = lib.repository
                    if repository:
                        fallbacks.append(repository.rstrip("/") + "/" + rel_path)
                    extras = self.source.library_fallback_urls(rel_path)
                    for extra in extras:
                        if extra and extra not in fallbacks:
                            fallbacks.append(extra)
                    tasks.append(
                        DownloadTask(
                            url=self.source.library_url(rel_path, None) or "",
                            dest=dest,
                            fallback_urls=fallbacks,
                            label=dest.name,
                        )
                    )
                    natives.append((lib, dest))
                    handled = True

            # 完全依赖 maven 约定的库（Forge / Fabric 常见）
            if not handled and lib.group and lib.artifact and lib.version:
                rel_path = lib.maven_relative_path()
                dest = self.paths.libraries_dir / rel_path
                primary = self.source.library_url(rel_path, None)

                # 该库声明的专属仓库（如 maven.fabricmc.net）优先作为备用来源，
                # 否则 Fabic 的库会因为不在 Maven Central 上而 404
                fallbacks: list[str] = []
                repository = lib.repository
                if repository:
                    fallbacks.append(repository.rstrip("/") + "/" + rel_path)
                extras = self.source.library_fallback_urls(rel_path)
                for extra in extras:
                    if extra and extra not in fallbacks:
                        fallbacks.append(extra)

                tasks.append(
                    DownloadTask(
                        url=primary or "",
                        dest=dest,
                        fallback_urls=fallbacks,
                        label=dest.name,
                    )
                )

        return tasks, natives

    def _attach_official_fallback(self, tasks: list[DownloadTask]) -> list[DownloadTask]:
        """给镜像任务补上官方备用地址。

        镜像 CDN 偶发中断或对某些构件返回 403 时（实测 BMCLAPI 会重定向到
        第三方高校镜像并 403），退回官方源比让整个安装失败要好。
        备用地址追加在末尾，正常情况仍走镜像。
        """
        for task in tasks:
            for candidate in self.source.official_fallbacks(task.url):
                if candidate and candidate != task.url and candidate not in task.fallback_urls:
                    task.fallback_urls.append(candidate)
        return tasks

    def _asset_index_task(self, version: VersionJSON) -> DownloadTask | None:
        index = version.asset_index
        if not isinstance(index, dict):
            return None
        declared = index.get("url")
        if not declared:
            return None
        dest = self.paths.asset_indexes_dir / f"{index.get('id')}.json"
        primary = self.source.asset_index_url(declared)
        fallbacks = [declared] if declared != primary else []
        return DownloadTask(
            url=primary,
            dest=dest,
            sha1=index.get("sha1"),
            size=index.get("size"),
            fallback_urls=fallbacks,
            label=f"资源索引 {index.get('id')}",
        )

    def _asset_object_tasks(self, version: VersionJSON) -> list[DownloadTask]:
        """读取资源索引，生成全部资源文件的下载任务。"""
        index_id = version.assets_id
        index_path = self.paths.asset_indexes_dir / f"{index_id}.json"
        if not index_path.is_file():
            return []

        try:
            with open(index_path, "r", encoding="utf-8") as fp:
                index_data = json.load(fp)
        except (OSError, json.JSONDecodeError):
            return []

        tasks: list[DownloadTask] = []
        objects = index_data.get("objects")
        if not isinstance(objects, dict):
            return tasks

        for name, info in objects.items():
            if not isinstance(info, dict):
                continue
            file_hash = info.get("hash")
            if not file_hash:
                continue
            dest = self.paths.asset_objects_dir / file_hash[:2] / file_hash
            tasks.append(
                DownloadTask(
                    url=self.source.asset_url(file_hash),
                    dest=dest,
                    sha1=file_hash,
                    size=info.get("size"),
                    label=name,
                )
            )
        return tasks

    # ------------------------------------------------------------------
    # 资源后处理
    # ------------------------------------------------------------------
    def _extract_natives(self, entries: Iterable[tuple[Library, Path]], version_id: str) -> int:
        """把 natives 库里的动态库解压到版本目录下的 natives 文件夹。"""
        target_dir = self.paths.natives_dir(version_id)
        if target_dir.exists():
            shutil.rmtree(target_dir, ignore_errors=True)
        target_dir.mkdir(parents=True, exist_ok=True)

        count = 0
        for lib, jar_path in entries:
            if not jar_path.is_file():
                continue
            excludes = lib.extract_rules() or ["META-INF/"]
            try:
                with zipfile.ZipFile(jar_path) as zf:
                    for info in zf.infolist():
                        if info.is_dir():
                            continue
                        name = info.filename
                        if any(name.startswith(prefix) for prefix in excludes):
                            continue
                        # 只要原生动态库，跳过 class 等无关内容
                        suffix = Path(name).suffix.lower()
                        if suffix not in (".dll", ".so", ".dylib", ".jnilib"):
                            continue
                        out = target_dir / Path(name).name
                        with zf.open(info) as src, open(out, "wb") as dst:
                            shutil.copyfileobj(src, dst)
                        count += 1
            except (zipfile.BadZipFile, OSError):
                continue
        return count

    def _build_legacy_virtual(self, version: VersionJSON) -> int:
        """老版本(1.7 之前)需要把资源以原始路径暴露成虚拟目录。"""
        index_id = version.assets_id
        index_path = self.paths.asset_indexes_dir / f"{index_id}.json"
        if not index_path.is_file():
            return 0

        try:
            with open(index_path, "r", encoding="utf-8") as fp:
                index_data = json.load(fp)
        except (OSError, json.JSONDecodeError):
            return 0

        if not (index_data.get("virtual") or index_data.get("map_to_resources")):
            return 0

        objects = index_data.get("objects")
        if not isinstance(objects, dict):
            return 0

        virtual_root = self.paths.asset_virtual_dir / index_id
        linked = 0
        for name, info in objects.items():
            if not isinstance(info, dict):
                continue
            file_hash = info.get("hash")
            if not file_hash:
                continue
            src = self.paths.asset_objects_dir / file_hash[:2] / file_hash
            if not src.is_file():
                continue
            dst = virtual_root / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                continue
            try:
                # 硬链接省磁盘，失败则退回复制
                dst.hardlink_to(src)
            except (OSError, NotImplementedError):
                try:
                    shutil.copy2(src, dst)
                except OSError:
                    continue
            linked += 1
        return linked

    # ------------------------------------------------------------------
    # 主流程
    # ------------------------------------------------------------------
    def install(
        self,
        version_id: str,
        features: Mapping[str, bool] | None = None,
    ) -> InstallReport:
        """完整安装一个版本（含所有依赖与资源）。"""
        report = InstallReport(version_id=version_id)
        feats = dict(DEFAULT_FEATURES)
        if features:
            feats.update(features)

        self.paths.ensure_dirs()

        # --- 阶段 1：版本 JSON 继承链 ---
        self.on_phase("解析版本信息")
        chain = self.ensure_version_chain(version_id)
        version = load_version(self.paths, version_id)
        report.version = version

        downloader = Downloader(
            workers=self.workers,
            progress_callback=self.on_progress,
        )

        # --- 阶段 2：核心文件（jar + 库 + natives + 资源索引）---
        self.on_phase("下载游戏核心文件")
        jar_tasks = self._client_jar_tasks(chain)
        lib_tasks, native_entries = self._library_tasks(version, feats)
        index_task = self._asset_index_task(version)

        core_tasks = jar_tasks + lib_tasks
        if index_task:
            core_tasks.append(index_task)
        core_tasks = self._attach_official_fallback(core_tasks)

        core_result = downloader.run(core_tasks)
        report.downloaded += len(core_result.succeeded)
        report.skipped += len(core_result.skipped)
        report.failed.extend(core_result.failed)

        # --- 阶段 3：资源文件 ---
        self.on_phase("下载游戏资源文件")
        asset_tasks = self._asset_object_tasks(version)
        asset_tasks = self._attach_official_fallback(asset_tasks)
        if asset_tasks:
            asset_result = downloader.run(asset_tasks)
            report.downloaded += len(asset_result.succeeded)
            report.skipped += len(asset_result.skipped)
            report.failed.extend(asset_result.failed)

        # --- 阶段 4：解压 natives ---
        if native_entries:
            self.on_phase("解压系统动态库")
            self._extract_natives(native_entries, version_id)

        # --- 阶段 5：老版本虚拟资源目录 ---
        self.on_phase("整理历史版本资源")
        self._build_legacy_virtual(version)

        self.on_phase("完成")
        return report
