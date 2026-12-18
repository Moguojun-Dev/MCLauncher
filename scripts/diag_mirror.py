"""诊断：对比 curl 与 requests 在镜像下载上的差异。

用于排查 BMCLAPI → 高校镜像链路上的 403/429 问题。

用法：
    python scripts/diag_mirror.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

URL = (
    "https://bmclapi2.bangbang93.com/maven/net/neoforged/neoforge/"
    "21.4.158/neoforge-21.4.158-installer.jar"
)


def curl(label: str, extra: list[str]) -> None:
    cmd = ["curl", "-sL", "-o", "/dev/null", "-w", "%{http_code} %{size_download}",
           "--max-time", "30", *extra, URL]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        print(f"  {label:<34}: HTTP {out.stdout.strip()}")
    except Exception as exc:  # noqa: BLE001
        print(f"  {label:<34}: {type(exc).__name__}")


def py(label: str, use_proxy: bool, ua: str | None = None) -> None:
    import requests

    session = requests.Session()
    if not use_proxy:
        session.proxies = {"http": None, "https": None}
    headers = {"User-Agent": ua} if ua else {}
    try:
        response = session.get(URL, headers=headers, stream=True, timeout=(10, 30))
        size = sum(len(chunk) for chunk in response.iter_content(1 << 16))
        print(f"  {label:<34}: HTTP {response.status_code}  {size}B")
    except Exception as exc:  # noqa: BLE001
        print(f"  {label:<34}: {type(exc).__name__}: {str(exc)[:70]}")


def main() -> int:
    import urllib.request

    print("环境代理:", urllib.request.getproxies())
    print()
    print("—— curl ——")
    curl("curl 走代理", [])
    curl("curl 不走代理", ["--noproxy", "*"])

    print()
    print("—— requests ——")
    py("requests 走代理（默认 UA）", True)
    py("requests 不走代理（默认 UA）", False)
    py("requests 走代理（curl UA）", True, "curl/8.4.0")
    py("requests 走代理（浏览器 UA）", True,
       "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
    py("requests 不走代理（浏览器 UA）", False,
       "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
