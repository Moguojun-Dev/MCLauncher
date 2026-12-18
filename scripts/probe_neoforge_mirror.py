"""探测 NeoForge installer 的 --mirror 参数语义。

installer 支持 --mirror <URL>，但它期望的是一个「镜像列表」地址
（返回 [{url: ...}] JSON），还是直接替换构件下载根地址？
本脚本通过反编译常量池 + 实际试跑来判断。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

INSTALLER = Path.home() / "AppData/Roaming/.minecraft/installers/neoforge-21.4.158-installer.jar"
JAVA = Path.home() / "AppData/Roaming/.minecraft/runtime/java-runtime-epsilon/bin/java.exe"


def dump_strings(jar: Path, cls: str, *keywords: str) -> list[str]:
    with zipfile.ZipFile(jar) as z:
        raw = z.read(cls)
    strings = [s.decode("ascii", errors="replace") for s in re.findall(rb"[\x20-\x7e]{3,}", raw)]
    out = []
    for s in strings:
        if any(k.lower() in s.lower() for k in keywords):
            out.append(s)
    return out


def main() -> int:
    print("=== DownloadUtils 中与 mirror 相关的方法名 ===")
    for s in dump_strings(INSTALLER, "net/minecraftforge/installer/DownloadUtils.class",
                          "mirror", "download", "load"):
        print("  ", repr(s))

    print()
    print("=== install_profile 的 mirrorList ===")
    with zipfile.ZipFile(INSTALLER) as z:
        profile = json.loads(z.read("install_profile.json").decode("utf-8"))
    print("  mirrorList:", profile.get("mirrorList"))
    print("  libraries 数:", len(profile.get("libraries", [])))

    print()
    print("=== 用 --offline 试跑：看它是否会跳过网络 ===")
    cmd = [
        str(JAVA), "-jar", str(INSTALLER),
        "--offline",
        "--installClient", str(Path.home() / "AppData/Roaming/.minecraft"),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=300,
                              cwd=str(Path.home() / "AppData/Roaming/.minecraft"))
        lines = (proc.stdout or "").splitlines()
        print(f"  返回码: {proc.returncode}  输出 {len(lines)} 行")
        for line in lines[:25]:
            print("   |", line[:160])
    except subprocess.TimeoutExpired:
        print("  超时")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
