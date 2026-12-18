"""查询近期正式版所需的 Java 主版本，用于挑选本机可实测的版本。

本机只装了 JDK 21，所以需要找出 javaVersion.majorVersion <= 21 的版本。
"""

from __future__ import annotations

import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import MojangAPI, get_source, required_java_major  # noqa: E402


def main() -> int:
    api = MojangAPI(get_source("bmclapi"))
    manifest = api.fetch_manifest()
    releases = [v for v in manifest if v.type == "release"]

    print(f"{'版本':<14}{'所需 Java':<12}{'发布时间'}")
    print("-" * 46)

    candidates: list[str] = []
    for summary in releases[:18]:
        declared = None
        try:
            data = api.fetch_version_json(summary)
            declared = (data.get("javaVersion") or {}).get("majorVersion")
        except Exception:  # noqa: BLE001
            pass
        need = required_java_major(summary.id, declared)
        mark = ""
        if need <= 21:
            mark = "  <- 本机可运行"
            candidates.append(summary.id)
        print(f"{summary.id:<14}{need:<12}{summary.release_time[:10]}{mark}")

    print()
    if candidates:
        print(f"可实测版本（Java <= 21）：{', '.join(candidates[:6])}")
    else:
        print("近期版本都需要 Java 25，需要往前找更早的版本")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
