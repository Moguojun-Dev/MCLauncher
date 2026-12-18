"""下载链路自检：源探测 → 302 跟随 → Range 续传 → 哈希校验。

跑法（项目根目录）：

    python scripts/diag_download.py            # 默认测 1.20.1
    python scripts/diag_download.py 1.21.1     # 指定版本

它做四件事：
  1. 实测各下载源的版本清单延迟，看此刻谁快；
  2. 通过镜像拉一次版本 JSON，验证 302 签名跳转能被正常跟随；
  3. 故意预置 1/3 的 .part 碎片，验证断点续传真的省掉了重下；
  4. 校验最终文件的 SHA1，确认续传拼出来的不是坏文件。
"""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402

from core.downloader import DownloadTask, Downloader  # noqa: E402
from core.mojang import DEFAULT_HEADERS, MojangAPI, get_source, probe_sources  # noqa: E402


def sha1_of(path: Path) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    version_id = sys.argv[1] if len(sys.argv) > 1 else "1.20.1"

    print("== 1. 下载源实测 ==")
    for key, cost in probe_sources():
        shown = "不可用" if cost is None else f"{cost * 1000:6.0f} ms"
        print(f"   {key:9s} {shown}")

    print(f"\n== 2. 镜像拉版本 JSON（{version_id}）==")
    api = MojangAPI(get_source("bmclapi"))
    summary = api.find_version(version_id)
    if summary is None:
        print(f"   版本清单里没有 {version_id}")
        return 1
    data = api.fetch_version_json(summary)
    client = data["downloads"]["client"]
    print(f"   client {client['size'] / 1e6:.1f} MB  sha1={client['sha1'][:12]}…")
    print(f"   清单真实地址 {client['url'][:72]}…")

    print("\n== 3. 预置 1/3 碎片，验证断点续传（单连接）==")
    workdir = Path(tempfile.gettempdir()) / "mc-launcher-diag" / version_id
    workdir.mkdir(parents=True, exist_ok=True)
    url = api.source.client_jar_url(version_id, client["url"])

    def seed_part(dest: Path, ratio: float) -> int:
        part = dest.with_name(dest.name + ".part")
        dest.unlink(missing_ok=True)
        part.unlink(missing_ok=True)
        want = max(1, int(client["size"] * ratio))
        session = requests.Session()
        session.headers.update(DEFAULT_HEADERS)
        session.headers["Range"] = f"bytes=0-{want - 1}"
        with session.get(url, stream=True, timeout=(10, 60)) as response:
            response.raise_for_status()
            got = 0
            with open(part, "wb") as fp:
                for chunk in response.iter_content(1 << 16):
                    fp.write(chunk)
                    got += len(chunk)
                    if got >= want:
                        break
        return got

    dest_resume = workdir / f"{version_id}-resume.jar"
    seeded = seed_part(dest_resume, 1 / 3)
    print(f"   已写入碎片 {seeded / 1e6:.1f} MB（占 {seeded / client['size']:.0%}）")

    def run_once(dest: Path, parallel: bool, keep_part: bool = False) -> tuple[bool, float, str]:
        if not keep_part:
            dest.parent.mkdir(parents=True, exist_ok=True)
            for stale in dest.parent.glob(f"{dest.name}*"):
                stale.unlink(missing_ok=True)
        task = DownloadTask(
            url=url,
            dest=dest,
            sha1=client["sha1"],
            size=client["size"],
            fallback_urls=[client["url"]],
            label=f"{version_id}.jar",
        )
        downloader = Downloader(workers=4, timeout=(10, 60), parallel=parallel)
        started = time.monotonic()
        result = downloader.run([task])
        elapsed = time.monotonic() - started
        if not result.ok:
            return False, elapsed, str(result.failed[0][1])[:120] if result.failed else "未知"
        return sha1_of(dest) == client["sha1"], elapsed, ""

    ok, elapsed, err = run_once(dest_resume, parallel=False, keep_part=True)
    speed = client["size"] / elapsed / 1e6 if elapsed else 0
    print(f"   完成 {client['size'] / 1e6:.1f} MB / {elapsed:.1f}s ≈ {speed:.2f} MB/s")
    print(f"   SHA1：{'✓ 一致' if ok else '✗ 不一致 ' + err}")

    print("\n== 4. 多段并行（全新下载，无碎片）==")
    dest_parallel = workdir / f"{version_id}-parallel.jar"
    ok2, elapsed2, err2 = run_once(dest_parallel, parallel=True)
    speed2 = client["size"] / elapsed2 / 1e6 if elapsed2 else 0
    print(f"   完成 {client['size'] / 1e6:.1f} MB / {elapsed2:.1f}s ≈ {speed2:.2f} MB/s")
    print(f"   SHA1：{'✓ 一致' if ok2 else '✗ 不一致 ' + err2}")
    if ok and ok2 and elapsed2 > 0:
        print(f"\n   提速：{elapsed / elapsed2:.2f}×（单连接 {elapsed:.1f}s → 并行 {elapsed2:.1f}s）")
    print(f"   落盘位置：{workdir}")
    return 0 if (ok and ok2) else 1


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    raise SystemExit(main())
