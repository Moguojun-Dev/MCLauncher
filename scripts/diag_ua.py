"""诊断：确认镜像对 User-Agent 的白名单策略。

用法：
    python scripts/diag_ua.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests  # noqa: E402

URL = (
    "https://bmclapi2.bangbang93.com/maven/net/neoforged/neoforge/"
    "21.4.158/neoforge-21.4.158-installer.jar"
)

UAS: dict[str, str] = {
    "curl/8.4.0": "curl/8.4.0",
    "curl/7.68.0": "curl/7.68.0",
    "Wget/1.21": "Wget/1.21",
    "python-requests/2.32.3": "python-requests/2.32.3",
    "Mozilla/5.0 ... Chrome": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Mozilla/5.0 ... Firefox": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0"
    ),
    "Java/17.0.15": "Java/17.0.15",
    "（空）": "",
}


def probe(ua: str) -> str:
    headers = {"User-Agent": ua} if ua else {}
    try:
        response = requests.get(URL, headers=headers, stream=True, timeout=(10, 30))
        size = sum(len(chunk) for chunk in response.iter_content(1 << 16))
        return f"HTTP {response.status_code}  {size}B"
    except Exception as exc:  # noqa: BLE001
        return f"{type(exc).__name__}"


def main() -> int:
    rounds = 3
    results: dict[str, list[str]] = {name: [] for name in UAS}

    for round_index in range(rounds):
        print(f"—— 第 {round_index + 1} 轮 ——")
        for name, ua in UAS.items():
            outcome = probe(ua)
            results[name].append(outcome)
            print(f"  {name:<26}: {outcome}")
        print()

    print("—— 汇总（3 轮）——")
    for name, outcomes in results.items():
        ok = sum(1 for o in outcomes if o.startswith("HTTP 200"))
        mark = "[放行]" if ok == rounds else ("[限流]" if ok else "[拒绝]")
        print(f"  {mark} {name:<26} 成功 {ok}/{rounds}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
