"""诊断 Forge 启动失败：完整回放命令行并抓取全部输出。

用法：
    python scripts/diag_forge.py 1.20.1-forge-47.4.27
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import GamePaths, load_version, offline_session  # noqa: E402
from core.java import select_java, scan_bundled_runtimes, scan_java_runtimes  # noqa: E402
from core.launcher import GameLauncher, LaunchOptions  # noqa: E402

NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def main() -> int:
    version_id = sys.argv[1] if len(sys.argv) > 1 else "1.20.1-forge-47.4.27"

    paths = GamePaths()
    version = load_version(paths, version_id)

    runtimes = scan_bundled_runtimes(paths.runtime_dir) + scan_java_runtimes()
    runtime = select_java(runtimes, version.required_java())
    if runtime is None:
        print(f"[FAIL] 找不到 Java {version.required_java()}")
        return 1
    print(f"Java: {runtime}  ({runtime.path})")

    options = LaunchOptions(
        version_id=version_id,
        session=offline_session("ForgeTest"),
        java=runtime,
        game_dir=paths.root,
        max_memory_mb=2048,
    )

    launcher = GameLauncher(paths)
    command = launcher.launch(version, options, dry_run=True)
    print(f"\n命令行长度: {len(command)} 段\n")

    # 只打印非 classpath 的段落（classpath 太长）
    for i, part in enumerate(command):
        if len(part) > 400:
            print(f"  [{i}] <{len(part)} 字符> {part[:180]}…")
        else:
            print(f"  [{i}] {part}")

    print("\n" + "=" * 66)
    print("  实际执行（完整输出）")
    print("=" * 66)

    process = subprocess.Popen(
        command,
        cwd=str(paths.root),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        creationflags=NO_WINDOW,
    )

    lines: list[str] = []
    deadline = time.time() + 120
    assert process.stdout is not None
    for raw in iter(process.stdout.readline, ""):
        line = raw.rstrip("\r\n")
        lines.append(line)
        print(f"  | {line}")
        if process.poll() is not None:
            break
        if time.time() > deadline:
            process.kill()
            break

    code = process.wait(timeout=30)
    print(f"\n返回码: {code}")
    print(f"总输出行数: {len(lines)}")

    if code != 0:
        print("\n—— 疑似错误行 ——")
        for line in lines:
            low = line.lower()
            if any(k in low for k in ("error", "exception", "caused by", "fatal", "failed", "cannot", "unable", "no such")):
                print(f"  ! {line[:220]}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
