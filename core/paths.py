"""Minecraft 游戏目录与路径解析。

启动器支持「多实例 / 版本隔离」，因此所有路径都相对一个 root 目录计算，
而不是硬编码成全局常量。

关于默认目录的取舍（**不要退回 C 盘**）：

游戏目录是启动器里最占空间的东西 —— 一个现代版本的库 + 资源 + 原生库
就要 500 MB 上下，再算上 Java 运行时（100~150 MB/个）和多个加载器实例，
轻松突破 5 GB；而 C 盘（系统盘）恰恰是最不该被这样消耗的地方，
一旦接近占满，Windows 的整体响应都会变差。

因此默认策略是「**优先放到空间更充裕的非系统盘**」：
  1. 环境变量 MC_LAUNCHER_HOME 显式指定 —— 最高优先级，方便做便携版
  2. 自动挑一个可用空间够大的非系统盘（如 D:\\Games\\.minecraft）
  3. 都不满足才退回用户目录下的 .minecraft

用户的显式设置（config.game_dir）始终优先于以上任何推断。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# 自动选址的两个门槛
# 低于这个可用空间就不考虑把游戏装上去
_MIN_FREE_BYTES = 20 * 1024**3
# 非系统盘上使用的相对路径
_PORTABLE_SUBPATH = Path("Games") / ".minecraft"


def _user_minecraft() -> Path:
    """各平台「用户目录下的 .minecraft」，作为最后的兜底。"""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / ".minecraft"


def _system_drive() -> str:
    """系统盘盘符（大写字母，不含冒号）。"""
    if sys.platform == "win32":
        return (os.environ.get("SystemDrive") or "C:").rstrip(":\\/").upper()
    return "/"


def _free_bytes(path: Path) -> int:
    """返回路径所在卷的可用字节数；取不到时返回 -1。"""
    try:
        import shutil

        return shutil.disk_usage(str(path)).free
    except OSError:
        return -1


def _list_ready_drives() -> list[tuple[str, Path]]:
    """列出当前**已就绪**的本地固定磁盘（盘符字母, 根路径）。

    只枚举 Windows 认为可用的盘，而不是死循环遍历 A~Z —— 对一个不存在的
    盘符调用 exists() 会触发一次真实的设备查询，21 个字母全跑一遍既慢又
    毫无意义。

    这里用 GetLogicalDrives 位掩码一次性拿到结果，然后逐个确认可访问性。
    """
    if sys.platform != "win32":
        return [("/", Path("/"))]

    drives: list[tuple[str, Path]] = []
    try:
        import ctypes

        # 位 0 = A:, 位 1 = B:, ... 一次系统调用拿到全部
        mask = ctypes.windll.kernel32.GetLogicalDrives()
    except Exception:  # noqa: BLE001 - 非常规环境，退回逐个探测
        mask = 0

    for index in range(26):
        if mask and not (mask >> index) & 1:
            continue
        letter = chr(ord("A") + index)
        root = Path(f"{letter}:\\")
        if root.is_dir():
            drives.append((letter, root))
    return drives


def _drive_type(root: Path) -> int:
    """返回盘符类型：2 可移动 / 3 固定 / 4 网络 / 5 光驱 / 0 未知。"""
    if sys.platform != "win32":
        return 3
    try:
        import ctypes

        return int(ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(str(root))))
    except Exception:  # noqa: BLE001
        return 0


def _pick_best_secondary_volume() -> Path | None:
    """在所有可选盘里挑剩余空间最大的，返回它的 .minecraft 根路径。

    跳过系统盘、光驱、网络盘；可移动盘（移动硬盘 / U 盘）是允许的 ——
    很多玩家的整合包就是装在移动硬盘上的。
    """
    system_drive = _system_drive()
    best: tuple[int, Path] | None = None

    for letter, root in _list_ready_drives():
        if letter == system_drive:
            continue
        # 光驱（5）没有可用空间，直接排除；网络盘（4）读写慢且不稳定
        if _drive_type(root) in (4, 5):
            continue
        free = _free_bytes(root)
        if free < _MIN_FREE_BYTES:
            continue
        if best is None or free > best[0]:
            best = (free, root / _PORTABLE_SUBPATH)

    return best[1] if best else None


def pick_game_dir() -> Path:
    """为「首次使用」挑选一个落盘位置。

    只有**全新用户**才会走到这里：一旦用户在设置里选过目录，
    或者配置里已经存了 game_dir，就以配置为准，绝不自行改道。
    """
    # 1) 显式指定的家目录（便携版 / 高级用户）
    override = os.environ.get("MC_LAUNCHER_HOME")
    if override:
        return Path(override)

    if sys.platform == "win32":
        chosen = _pick_best_secondary_volume()
        if chosen is not None:
            return chosen

    # 2) 没有合适的第二块盘 —— 只能用用户目录
    return _user_minecraft()


def default_game_dir() -> Path:
    """返回默认的 .minecraft 目录（自动避开空间紧张的系统盘）。"""
    return pick_game_dir()


def recommend_game_dir() -> Path:
    """给设置页的「自动选择」按钮用：重新挑一次落盘位置。

    与 default_game_dir() 的区别在于**不读 MC_LAUNCHER_HOME** ——
    用户点按钮就是要重挑，此时环境变量不该再压过手动操作。
    """
    if sys.platform == "win32":
        chosen = _pick_best_secondary_volume()
        if chosen is not None:
            return chosen
    return _user_minecraft()


def describe_free_space(path: str | os.PathLike[str]) -> str:
    """描述路径所在卷的剩余空间，供界面展示。

    给用户一个「够不够用」的直观判断依据 —— 宁可现在提示，
    也不要等下载到一半才发现空间不足。
    """
    target = Path(path)
    # 目录可能还不存在，往上找到第一个存在的祖先再查询
    probe = target
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent

    free = _free_bytes(probe)
    if free < 0:
        return "剩余空间：未知"

    free_gb = free / 1024**3
    total = -1
    try:
        import shutil

        total = shutil.disk_usage(str(probe)).total
    except OSError:
        pass

    if _is_system_volume(probe):
        prefix = "⚠ 位于系统盘（C 盘），"
        if free_gb < 20:
            return f"{prefix}仅剩 {free_gb:.1f} GB —— 建议换到其他盘"
        return f"{prefix}剩余 {free_gb:.1f} GB"

    if total > 0:
        return f"剩余空间：{free_gb:.1f} GB / 共 {total / 1024**3:.1f} GB"
    return f"剩余空间：{free_gb:.1f} GB"


def _is_system_volume(path: Path) -> bool:
    """判断路径是否位于系统盘。"""
    if sys.platform != "win32":
        return False
    drive = path.drive.rstrip(":\\/").upper()
    return bool(drive) and drive == _system_drive()



class GamePaths:
    """封装一个游戏根目录下的所有标准子路径。

    root 为 None 时走 default_game_dir() 的自动选址。此时会把结果记进
    ``picked_automatically``，让界面知道「这个路径是启动器自己挑的」，
    从而显示成占位提示而不是当成用户的选择 —— 否则用户回到设置页会看到
    一个并非自己填的路径，误以为改过配置。
    """

    def __init__(self, root: str | os.PathLike[str] | None = None) -> None:
        if root:
            self.root = Path(root)
            self.picked_automatically = False
        else:
            self.root = default_game_dir()
            self.picked_automatically = True

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return f"GamePaths(root={self.root})"

    # ---- 顶层目录 -----------------------------------------------------
    @property
    def versions_dir(self) -> Path:
        return self.root / "versions"

    @property
    def libraries_dir(self) -> Path:
        return self.root / "libraries"

    @property
    def assets_dir(self) -> Path:
        return self.root / "assets"

    @property
    def asset_objects_dir(self) -> Path:
        """.minecraft/assets/objects —— hash 寻址的原始资源文件。"""
        return self.assets_dir / "objects"

    @property
    def asset_indexes_dir(self) -> Path:
        """.minecraft/assets/indexes —— 资源索引 json。"""
        return self.assets_dir / "indexes"

    @property
    def asset_virtual_dir(self) -> Path:
        """老版本(1.7 之前)需要的虚拟资源目录，通过复制/链接生成。"""
        return self.assets_dir / "virtual"

    @property
    def runtime_dir(self) -> Path:
        """官方启动器自带的 Java 运行时存放处。"""
        return self.root / "runtime"

    @property
    def mods_dir(self) -> Path:
        return self.root / "mods"

    @property
    def saves_dir(self) -> Path:
        return self.root / "saves"

    @property
    def logs_dir(self) -> Path:
        return self.root / "logs"

    @property
    def resourcepacks_dir(self) -> Path:
        return self.root / "resourcepacks"

    @property
    def shaderpacks_dir(self) -> Path:
        return self.root / "shaderpacks"

    # ---- 版本相关 -----------------------------------------------------
    def version_dir(self, version_id: str) -> Path:
        return self.versions_dir / version_id

    def version_json(self, version_id: str) -> Path:
        return self.version_dir(version_id) / f"{version_id}.json"

    def version_jar(self, version_id: str) -> Path:
        return self.version_dir(version_id) / f"{version_id}.jar"

    def natives_dir(self, version_id: str) -> Path:
        """老版本需要把 natives 动态库解压到这个目录。"""
        return self.version_dir(version_id) / "natives"

    def is_installed(self, version_id: str) -> bool:
        """只判断版本描述文件是否存在，不保证依赖完整。"""
        return self.version_json(version_id).is_file()

    def installed_versions(self) -> list[str]:
        """列出本地所有已安装版本（含加载器版本的子目录）。"""
        if not self.versions_dir.is_dir():
            return []
        found: list[str] = []
        for entry in self.versions_dir.iterdir():
            if entry.is_dir() and (entry / f"{entry.name}.json").is_file():
                found.append(entry.name)
        return sorted(found)

    # ---- 初始化 -------------------------------------------------------
    def ensure_dirs(self) -> None:
        """创建启动器运行所需的基础目录。"""
        for path in (
            self.root,
            self.versions_dir,
            self.libraries_dir,
            self.assets_dir,
            self.asset_objects_dir,
            self.asset_indexes_dir,
            self.mods_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)
