"""Forge / NeoForge 安装器的共用辅助。

两个加载器的安装器都基于同一套 Forge 安装框架，
除了仓库地址不同之外，前置条件与执行方式完全一致。
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import requests

from ..mojang import request_headers

# Windows 下避免弹出黑框
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

# Forge 安装器要求游戏目录里存在启动器档案文件，
# 否则会直接报 "There is no Minecraft launcher profile" 并退出。
LAUNCHER_PROFILE_FILE = "launcher_profiles.json"

_MINIMAL_PROFILE = {
    "profiles": {},
    "settings": {
        "enableSnapshots": False,
        "enableAdvanced": False,
        "keepLauncherOpen": False,
        "showGameLog": False,
        "soundOn": False,
    },
    "version": 3,
}


def ensure_launcher_profile(game_dir: Path, on_line=None) -> Path:
    """确保游戏目录里存在 launcher_profiles.json。

    Forge / NeoForge 的安装器把「启动器档案文件存在」当作游戏目录
    已被初始化的标志。官方启动器会创建它，而全新的 .minecraft 没有，
    于是安装器会拒绝工作 —— 对玩家来说就是「装 Forge 老是失败」。

    这里写入一份最小可用档案，不覆盖已有文件。
    """
    target = Path(game_dir) / LAUNCHER_PROFILE_FILE
    if target.is_file():
        return target

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(_MINIMAL_PROFILE, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        if on_line:
            on_line(f"[加载器] 已创建启动器档案 {target.name}（安装器前置要求）")
    except OSError as exc:
        if on_line:
            on_line(f"[加载器] 无法创建 {target.name}：{exc}")
        raise

    return target


def run_installer(
    java_path: str,
    installer_jar: Path,
    game_dir: Path,
    label: str,
    on_phase=None,
    on_line=None,
) -> None:
    """执行 Forge / NeoForge 安装器。

    会在游戏目录下运行（安装器按工作目录解析相对路径），
    并自动补齐 launcher_profiles.json。
    """
    ensure_launcher_profile(game_dir, on_line=on_line)

    if on_phase:
        on_phase(f"正在运行 {label} 安装器")

    command = [str(java_path), "-jar", str(installer_jar), "--installClient", str(game_dir)]
    if on_line:
        on_line(f"[{label}] " + " ".join(command))

    try:
        process = subprocess.run(
            command,
            cwd=str(game_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=900,
            creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{label} 安装器执行超时（超过 15 分钟）") from exc
    except OSError as exc:
        raise RuntimeError(f"无法执行 {label} 安装器：{exc}") from exc

    if on_line:
        for line in ((process.stdout or "") + (process.stderr or "")).splitlines():
            if line.strip():
                on_line(f"[{label}] {line}")

    if process.returncode != 0:
        hint = ""
        combined = (process.stdout or "") + (process.stderr or "")
        if "launcher profile" in combined.lower():
            hint = "（启动器档案文件问题，请反馈此日志）"
        raise RuntimeError(f"{label} 安装器返回非零退出码：{process.returncode}{hint}")


def find_installed_version(
    installed: list[str],
    expected: str,
    game_version: str,
    keyword: str,
) -> str:
    """确认安装器实际生成的版本 ID。

    安装器生成的目录名不一定等于我们预期的形式，
    因此先看预期的那个，找不到再按关键字扫描。
    """
    if expected in installed:
        return expected

    candidates = [
        name for name in installed
        if keyword.lower() in name.lower() and game_version in name
    ]
    if not candidates:
        candidates = [name for name in installed if keyword.lower() in name.lower()]
    if not candidates:
        raise RuntimeError(f"安装器执行完毕，但没有找到 {keyword} 生成的版本目录")
    return sorted(candidates)[-1]


def download_with_retry(
    urls: list[str],
    dest: Path,
    label: str,
    on_line=None,
    timeout: tuple[int, int] = (10, 180),
    rounds: int = 4,
) -> Path:
    """从多个候选地址下载文件，对限流与临时故障做退避重试。

    背景：BMCLAPI 的 maven 会 302 到高校镜像（cernet → lzu），
    该镜像有两道门槛（实测见 core/mojang.py 的 USER_AGENT 注释）：
      - UA 拒绝名单：python-requests 默认 UA 稳定 403（已靠换 UA 解决）
      - IP 限流：短时间高频请求会让所有 UA 变 429，静置约一分钟才恢复

    加载器安装器有十几 MB，第二道门槛只能靠等待绕开。
    因此这里按「轮」重试：每轮把候选地址都试一遍，轮间做指数退避，
    给镜像留出足够的冷却时间。
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size > 0:
        return dest

    candidates = [u for u in urls if u]
    if not candidates:
        raise RuntimeError(f"{label} 没有任何可用的下载地址")

    last_error: Exception | None = None
    for round_index in range(rounds):
        for url in candidates:
            if on_line:
                on_line(f"[{label}] 正在下载：{url}")
            tmp = dest.with_suffix(dest.suffix + ".part")
            try:
                with requests.get(
                    url, headers=request_headers(), stream=True, timeout=timeout
                ) as response:
                    response.raise_for_status()
                    with open(tmp, "wb") as fp:
                        for chunk in response.iter_content(1 << 16):
                            if chunk:
                                fp.write(chunk)
                tmp.replace(dest)
                return dest
            except (requests.RequestException, OSError) as exc:
                last_error = exc
                tmp.unlink(missing_ok=True)
                status = getattr(getattr(exc, "response", None), "status_code", None)
                if status in (403, 429, 503) and on_line:
                    on_line(f"[{label}] 镜像限流或拒绝（HTTP {status}），稍后重试…")

        # 一轮都没成功：退避后再来。
        # IP 限流的冷却期实测约一分钟，因此起步就是 15s 并快速翻倍。
        if round_index < rounds - 1:
            delay = min(15.0 * (2**round_index), 60.0)
            if on_line:
                on_line(
                    f"[{label}] 全部地址失败，{delay:.0f}s 后重试"
                    f"（第 {round_index + 2}/{rounds} 轮）"
                )
            time.sleep(delay)

    raise RuntimeError(f"{label} 下载失败：{last_error}")
