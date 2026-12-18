"""配置与账户的本地持久化。"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .auth.microsoft import DEFAULT_CLIENT_ID


def config_dir() -> Path:
    """返回启动器配置目录。"""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        if base:
            return Path(base) / "MCLauncher"
        return Path.home() / ".mc-launcher"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "MCLauncher"
    base = os.environ.get("XDG_CONFIG_HOME")
    if base:
        return Path(base) / "mc-launcher"
    return Path.home() / ".config" / "mc-launcher"


@dataclass
class LauncherConfig:
    """启动器的全部可配置项。"""

    # 游戏目录。留空表示「由启动器自动选址」—— 会自动挑一个空间充裕的
    # 非系统盘（见 core/paths.py::pick_game_dir），而不是往 C 盘塞。
    # 用户一旦在这里填了值，就以这个值为准，启动器不再自行改道。
    game_dir: str = ""
    # 是否已经就自动选出的目录征求过用户意见。
    # 用于「首次运行只问一次」，之后尊重用户当下的选择（含坚持放 C 盘）。
    game_dir_confirmed: bool = False
    download_source: str = "bmclapi"
    java_path: str = ""
    java_per_version: dict[str, str] = field(default_factory=dict)

    max_memory_mb: int = 4096
    min_memory_mb: int = 512
    window_width: int = 854
    window_height: int = 480
    version_isolation: bool = False

    download_workers: int = 16
    ms_client_id: str = DEFAULT_CLIENT_ID

    # 远古版本（1.12 及更早）启动优化：自动收紧内存/GC、
    # 钳制 options.txt 画质键（只降不升，首次修改前有备份）。
    legacy_optimize: bool = True

    # 本机缺少所需 Java 时，自动从官方下载运行时到游戏目录。
    # 关掉它就会出现「找不到 Java」——这正是绝大多数启动器劝退新手的根源。
    auto_download_java: bool = True

    accounts: list[dict[str, Any]] = field(default_factory=list)
    current_account: int = -1

    # 上次选择的版本，用于下次启动时回填
    last_version: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LauncherConfig":
        allowed = set(cls.__dataclass_fields__)
        filtered = {k: v for k, v in data.items() if k in allowed}
        return cls(**filtered)


class ConfigStore:
    """负责读写配置文件。"""

    def __init__(self, directory: Path | None = None) -> None:
        self.directory = Path(directory) if directory else config_dir()
        self.path = self.directory / "config.json"
        self.cache_dir = self.directory / "cache"

    def load(self) -> LauncherConfig:
        self.directory.mkdir(parents=True, exist_ok=True)
        if not self.path.is_file():
            return LauncherConfig()
        try:
            with open(self.path, "r", encoding="utf-8") as fp:
                data = json.load(fp)
            return LauncherConfig.from_dict(data)
        except (OSError, json.JSONDecodeError, TypeError):
            # 配置损坏时退回默认值，避免启动器直接打不开
            return LauncherConfig()

    def save(self, config: LauncherConfig) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(config.to_dict(), fp, indent=2, ensure_ascii=False)
        tmp.replace(self.path)
        # 配置文件里含登录令牌，尽量收紧权限
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass


def new_account_record(
    kind: str,
    name: str,
    uuid: str = "",
    refresh_token: str = "",
) -> dict[str, Any]:
    """构造一条账户记录。"""
    return {
        "kind": kind,
        "name": name,
        "uuid": uuid,
        "refresh_token": refresh_token,
        "added_at": time.time(),
    }
