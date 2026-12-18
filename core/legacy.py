"""远古版本（1.12 及更早）的启动优化。

为什么需要单独一套：老版本和现代版本在资源画像上几乎相反——

  渲染   单线程固定管线，一个核干活，其余围观
  内存   1~2GB 堆绰绰有余；给到 4GB 反而拉长单次 GC 停顿
  GC     堆又小又固定，SerialGC（单线程收集）停顿最短，
         多线程收集器（G1/Parallel）的反而不停地打扰渲染线程
  主机   8GB 内存 + 核显的机器极常见：核显没有独立显存，
         和系统共用同一池内存 —— 游戏堆给太大，系统就进换页地狱，
         表现为「移动一下卡成 PPT」

另外本模块提供 options.txt 的画质钳制：只改「已存在的键」，
只往省资源的方向改，绝不往高了调；键不存在就跳过（老版本
的 options.txt 键位跨时代差异很大，乱写键有风险）。
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path
from typing import Callable

# 远古判定线：1.13 之前都是「单线程渲染 + 旧管线」时代
LEGACY_THRESHOLD = (1, 13)


def parse_version(version_id: str) -> tuple[int, ...] | None:
    """宽松解析版本号，兼容 Alpha/Beta 的前缀。

    "1.20.4" -> (1, 20, 4)   "b1.7.3" -> (1, 7, 3)   "a1.2.5" -> (1, 2, 5)
    快照（24w14a）解析不出 -> None
    """
    m = re.match(r"^[a-zA-Z]*\s*(\d+(?:\.\d+)*)", version_id)
    if not m:
        return None
    try:
        return tuple(int(x) for x in m.group(1).split("."))
    except ValueError:
        return None


def is_legacy(version_id: str) -> bool:
    """1.12 及更早（含 b1.x / a1.x）返回 True。"""
    parsed = parse_version(version_id)
    if parsed is None:
        return False
    return parsed < LEGACY_THRESHOLD


def system_ram_mb() -> int | None:
    """物理内存总量（MB）。拿不到就返回 None，调用方自行忽略。"""
    try:
        if sys.platform == "win32":
            import ctypes

            class _MemStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _MemStatus()
            status.dwLength = ctypes.sizeof(_MemStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.ullTotalPhys // (1024 * 1024))
        else:
            text = Path("/proc/meminfo").read_text(encoding="utf-8")
            m = re.search(r"MemTotal:\s+(\d+)\s+kB", text)
            if m:
                return int(m.group(1)) // 1024
    except Exception:  # noqa: BLE001 - 探测失败不该影响启动
        pass
    return None


# 低内存机器的阈值：总量不超过这么多 MB 时，现代版本也建议收窄堆
LOW_RAM_MB = 8 * 1024


def build_memory_args(
    version_id: str,
    max_mb: int,
    min_mb: int,
) -> tuple[list[str], list[str]]:
    """按版本年代与本机内存，算出该用的内存/GC 参数。

    返回 (jvm 参数列表, 给用户看的说明列表)。
    """
    legacy = is_legacy(version_id)
    ram = system_ram_mb()
    notes: list[str] = []
    xmx = max(512, int(max_mb))

    if legacy:
        # 远古版本：堆给大只会让 GC 停顿更长。2048MB 是舒适上限。
        cap = 2048
        if xmx > cap:
            notes.append(
                f"远古版本用不到 {xmx}MB 内存，已自动调整为 {cap}MB"
                "（堆越大 GC 停顿越长，反而更卡）"
            )
            xmx = cap
        notes.append(
            f"远古版本预设：固定堆 {xmx}MB + SerialGC"
            "（单线程收集器，对单线程渲染的老版本停顿最短）"
        )
        args = [
            f"-Xmx{xmx}M",
            f"-Xms{xmx}M",
            "-XX:+UseSerialGC",
            "-XX:+DisableExplicitGC",
        ]
        return args, notes

    # 现代版本：小内存机器上收窄堆，避免把系统推进换页
    if ram is not None and ram <= LOW_RAM_MB and xmx > 4096:
        notes.append(
            f"本机物理内存 {ram // 1024}GB，堆上限从 {xmx}MB 收窄到 4096MB，"
            "给系统和其他程序留出余量，避免换页卡顿"
        )
        xmx = 4096

    xms = max(256, min(int(min_mb), xmx))
    args = [f"-Xmx{xmx}M", f"-Xms{xms}M"]
    if xmx >= 4096:
        args.extend(["-XX:+UseG1GC", "-XX:MaxGCPauseMillis=50"])
    return args, notes


# ---------------------------------------------------------------------------
# options.txt 画质钳制
# ---------------------------------------------------------------------------

_TRUEISH = {"true", "1", "2"}


def _clamp_int(limit: int) -> Callable[[str], str | None]:
    def rule(value: str) -> str | None:
        v = value.strip()
        return str(limit) if v.isdigit() and int(v) > limit else None

    return rule


def _force_false(value: str) -> str | None:
    return "false" if value.strip().lower() in _TRUEISH else None


def _force_true(value: str) -> str | None:
    return "true" if value.strip().lower() == "false" else None


# 只处理这些键：跨时代的 options.txt 键位差异很大，
# 不认识的键一律不碰。每个规则都只往「省资源」的方向改。
OPTION_RULES: dict[str, Callable[[str], str | None]] = {
    # 渲染距离：核显跑 6 区块已经是舒适区，8+ 会把 GPU 拉满
    "renderDistance": _clamp_int(6),
    "viewDistance": _clamp_int(6),  # 个别老版本用这个名字
    # 平滑光照 / 画质：固定管线下这两项是帧数杀手
    "fancyGraphics": _force_false,
    "smoothLighting": _force_false,
    "ao": _force_false,
    # VBO：让老版本走显存缓冲而不是每帧上传顶点，核显收益巨大
    "useVbo": _force_true,
}


def optimize_options(game_dir: Path) -> list[str]:
    """钳制 options.txt 里的画质键。

    - 只改已存在的键，键不存在直接跳过
    - 首次修改前备份为 options.txt.bak（备份只保留最初一份）
    - 返回修改说明列表，例如 "renderDistance 12 -> 6"
    """
    path = Path(game_dir) / "options.txt"
    if not path.is_file():
        return []

    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    changes: list[str] = []
    dirty = False

    for i, line in enumerate(lines):
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        rule = OPTION_RULES.get(key.strip())
        if rule is None:
            continue
        new_value = rule(value)
        if new_value is not None and new_value != value.strip():
            changes.append(f"{key.strip()} {value.strip()} -> {new_value}")
            lines[i] = f"{key}:{new_value}"
            dirty = True

    if dirty:
        backup = path.with_name("options.txt.bak")
        if not backup.exists():
            shutil.copy2(path, backup)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return changes
