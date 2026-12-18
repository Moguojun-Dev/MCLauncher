"""Modrinth 整合包（.mrpack）解析与一键安装。

.mrpack 本质是一个 zip 包：
    modrinth.index.json  —— 清单：依赖（游戏版本 / 加载器）+ 全部文件（URL / 哈希 / 落点）
    overrides/           —— 覆盖目录：配置、存档、资源包等，原样解压到游戏目录

一键安装做的事，等价于把「装原版 + 装加载器 + 逐个拖 mod + 拷配置」四步自动化：
    1. 解析清单，识别游戏版本与加载器
    2. 用现有加载器 provider 装出实例版本（Fabric 直接落 json，Forge/NeoForge 跑 installer）
    3. 用现有 VersionInstaller 补齐游戏本体与依赖
    4. 并发下载清单里的全部文件到游戏目录对应的子路径
    5. 解压 overrides 覆盖文件（带目录穿越防护）

设计上尽量复用已有管线，不另起炉灶 —— 加载器安装、资源下载、进度回调全部沿用
项目既有实现，整合包模块只负责「解析 + 编排 + 文件落点」。
"""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .downloader import DownloadTask, Downloader, DownloadResult
from .installer import InstallReport, VersionInstaller
from .loaders import PROVIDER_LABELS, get_provider
from .mojang import MojangAPI
from .paths import GamePaths

ProgressCallback = Callable[[int, int, int, int, str], None]
PhaseCallback = Callable[[str], None]
LineCallback = Callable[[str], None]

# Modrinth dependencies 里的键 ↔ 我们内部的加载器 key
_LOADER_DEPENDENCIES = (
    ("fabric-loader", "fabric"),
    ("forge", "forge"),
    ("neoforge", "neoforge"),
)


@dataclass
class ModpackFile:
    """清单里的一个待下载文件。"""

    path: str                    # 相对游戏目录的落点，如 mods/foo.jar、config/x.cfg
    url: str
    sha1: str | None = None
    sha512: str | None = None
    size: int | None = None
    label: str = ""

    @property
    def display_name(self) -> str:
        return self.label or Path(self.path).name


@dataclass
class ModpackInfo:
    """一份解析后的整合包元数据。"""

    source_path: Path
    name: str
    game_version: str
    loader_key: str
    loader_version: str          # 清单里的原始值（如 forge 的 "47.2.0"）
    files: list[ModpackFile] = field(default_factory=list)
    override_count: int = 0

    @property
    def loader_label(self) -> str:
        return PROVIDER_LABELS.get(self.loader_key, self.loader_key)

    @property
    def summary(self) -> str:
        return (
            f"{self.name} · Minecraft {self.game_version} · "
            f"{self.loader_label} {self.loader_version} · "
            f"{len(self.files)} 个文件" + (f" · {self.override_count} 个覆盖项" if self.override_count else "")
        )


@dataclass
class ModpackInstallReport:
    """整合包安装结果汇总。"""

    version_id: str = ""
    game_dir: Path | None = None
    downloaded: int = 0
    skipped: int = 0
    overrides: int = 0
    failed: list[tuple[ModpackFile, str]] = field(default_factory=list)
    game_report: InstallReport | None = None

    @property
    def ok(self) -> bool:
        return not self.failed and (self.game_report is None or self.game_report.ok)

    def summary(self) -> str:
        parts = [
            f"新下载 {self.downloaded} 个",
            f"已存在 {self.skipped} 个",
        ]
        if self.overrides:
            parts.append(f"覆盖 {self.overrides} 项")
        if self.failed:
            parts.append(f"失败 {len(self.failed)} 个")
        return "，".join(parts)


def _safe_join(root: Path, relative: str) -> Path | None:
    """把清单里的相对路径安全地拼到游戏目录，拦住 `../` 目录穿越。

    .mrpack 来自第三方，清单里的 path 字段理论上可以写任意路径。
    绝不能让它写到游戏目录之外（尤其是覆盖文件解压时）。
    """
    normalized = relative.replace("\\", "/")
    # 绝对路径一律拒绝：清单里的文件必须是相对游戏目录的。
    # Windows 盘符路径（C:/...）与正斜杠开头的 POSIX 绝对路径都要拦。
    if normalized.startswith("/") or Path(relative).is_absolute():
        return None
    relative = normalized.lstrip("/")
    if not relative:
        return None
    target = (root / relative).resolve()
    try:
        target.relative_to(root.resolve())
    except ValueError:
        return None
    return target


def parse_mrpack(path: str | Path) -> ModpackInfo:
    """解析一份 .mrpack，返回元数据；格式不对时抛出可读的 ValueError。"""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"找不到整合包文件：{path}")

    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            if "modrinth.index.json" not in names:
                raise ValueError("这不是有效的 Modrinth 整合包（缺少 modrinth.index.json）")
            raw = zf.read("modrinth.index.json")
    except zipfile.BadZipFile as exc:
        raise ValueError(f"整合包文件已损坏，无法打开：{exc}") from exc

    try:
        data: dict[str, Any] = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"整合包清单解析失败：{exc}") from exc

    deps = data.get("dependencies")
    if not isinstance(deps, dict):
        raise ValueError("整合包清单缺少 dependencies 字段")

    game_version = str(deps.get("minecraft", "")).strip()
    if not game_version:
        raise ValueError("整合包清单没有声明 Minecraft 版本")

    loader_key = ""
    loader_version = ""
    for dep_key, key in _LOADER_DEPENDENCIES:
        value = deps.get(dep_key)
        if value:
            loader_key = key
            loader_version = str(value).strip()
            break
    if not loader_key or not loader_version:
        raise ValueError("整合包没有声明受支持的加载器（Fabric / Forge / NeoForge）")

    files: list[ModpackFile] = []
    for item in data.get("files", []) or []:
        if not isinstance(item, dict):
            continue
        rel = str(item.get("path", "")).strip()
        url = str(item.get("url", "")).strip()
        if not rel or not url:
            continue
        hashes = item.get("hashes") if isinstance(item.get("hashes"), dict) else {}
        files.append(
            ModpackFile(
                path=rel,
                url=url,
                sha1=(hashes.get("sha1") or None),
                sha512=(hashes.get("sha512") or None),
                size=item.get("fileSize"),
                label=str(item.get("name") or "") or None,  # type: ignore[arg-type]
            )
        )

    if not files:
        raise ValueError("整合包清单里没有任何可下载的文件")

    override_count = sum(
        1 for name in names
        if name.startswith("overrides/") and not name.endswith("/")
    )

    name = str(data.get("name") or path.stem).strip() or path.stem
    return ModpackInfo(
        source_path=path,
        name=name,
        game_version=game_version,
        loader_key=loader_key,
        loader_version=loader_version,
        files=files,
        override_count=override_count,
    )


def normalize_loader_version(loader_key: str, game_version: str, raw: str) -> str:
    """把清单里的加载器版本号转成 provider.install 需要的格式。

    Modrinth 清单里 forge 只写纯数字（如 "47.2.0"），而我们的 Forge
    provider 需要 Maven 的带游戏版本前缀格式（"1.20.1-47.2.0"）。
    Fabric / NeoForge 则可直接使用清单里的值。
    """
    value = raw.strip()
    if loader_key == "forge" and not value.startswith(f"{game_version}-"):
        return f"{game_version}-{value}"
    return value


def resolve_modpack_game_dir(paths: GamePaths, version_id: str, isolation: bool) -> Path:
    """整合包文件落点：开启版本隔离时用实例目录，否则用游戏根目录。"""
    return paths.version_dir(version_id) if isolation else paths.root


def install_modpack(
    paths: GamePaths,
    api: MojangAPI,
    info: ModpackInfo,
    *,
    java_path: str | None = None,
    isolation: bool = True,
    workers: int = 16,
    on_phase: PhaseCallback | None = None,
    on_progress: ProgressCallback | None = None,
    on_line: LineCallback | None = None,
) -> ModpackInstallReport:
    """一键安装整合包：装加载器 → 补齐游戏 → 下载文件 → 解压覆盖。

    java_path 仅 Forge / NeoForge 需要（它们的 installer 是 Java 程序）。
    isolation 决定 mod 与覆盖文件落到实例目录还是游戏根目录。
    """
    phase = on_phase or (lambda _name: None)
    line = on_line or (lambda _text: None)
    report = ModpackInstallReport()
    paths.ensure_dirs()

    # --- 1. 装加载器实例 ---
    loader_version = normalize_loader_version(
        info.loader_key, info.game_version, info.loader_version
    )
    phase(f"安装 {info.loader_label} 加载器")
    line(f"[整合包] 开始安装 {info.loader_label} {info.loader_version}")
    provider = get_provider(info.loader_key)
    version_id = provider.install(
        paths,
        info.game_version,
        loader_version,
        java_path=java_path,
        on_phase=phase,
        on_line=line,
    )
    report.version_id = version_id

    game_dir = resolve_modpack_game_dir(paths, version_id, isolation)
    game_dir.mkdir(parents=True, exist_ok=True)
    report.game_dir = game_dir

    # --- 2. 补齐游戏本体与依赖 ---
    phase("补齐游戏本体")
    installer = VersionInstaller(
        paths,
        api,
        workers=workers,
        on_phase=phase,
        on_progress=on_progress,
    )
    game_report = installer.install(version_id)
    report.game_report = game_report
    if not game_report.ok:
        # 游戏本体都没齐，整包没有意义，直接返回让上层报错
        return report

    # --- 3. 下载清单里的全部文件 ---
    phase(f"下载 {len(info.files)} 个整合包文件")
    download_tasks: list[tuple[DownloadTask, ModpackFile]] = []
    for mod_file in info.files:
        dest = _safe_join(game_dir, mod_file.path)
        if dest is None:
            line(f"[整合包] 已跳过可疑路径：{mod_file.path}")
            continue
        download_tasks.append(
            (
                DownloadTask(
                    url=mod_file.url,
                    dest=dest,
                    sha1=mod_file.sha1,
                    size=mod_file.size,
                    label=mod_file.display_name,
                ),
                mod_file,
            )
        )

    downloader = Downloader(
        workers=workers,
        progress_callback=on_progress,
    )
    result: DownloadResult = downloader.run([task for task, _ in download_tasks])
    report.downloaded = len(result.succeeded)
    report.skipped = len(result.skipped)
    origin_by_task = {id(task): mod_file for task, mod_file in download_tasks}
    for task, error in result.failed:
        report.failed.append((origin_by_task.get(id(task), ModpackFile(task.dest.name, "")), error))

    # --- 4. 解压 overrides 覆盖文件 ---
    if info.override_count:
        phase("解压整合包配置")
        report.overrides = _extract_overrides(info.source_path, game_dir, line=line)

    phase("完成")
    return report


def _extract_overrides(
    mrpack_path: Path,
    game_dir: Path,
    *,
    line: LineCallback | None = None,
) -> int:
    """把 overrides/ 下的文件原样解压到游戏目录，带目录穿越防护。"""
    line = line or (lambda _text: None)
    count = 0
    with zipfile.ZipFile(mrpack_path) as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            name = member.filename
            if not name.startswith("overrides/"):
                continue
            relative = name[len("overrides/"):]
            dest = _safe_join(game_dir, relative)
            if dest is None:
                line(f"[整合包] 已跳过可疑覆盖路径：{name}")
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member) as src, open(dest, "wb") as dst:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    dst.write(chunk)
            count += 1
    return count


__all__ = [
    "ModpackFile",
    "ModpackInfo",
    "ModpackInstallReport",
    "install_modpack",
    "normalize_loader_version",
    "parse_mrpack",
    "resolve_modpack_game_dir",
]
