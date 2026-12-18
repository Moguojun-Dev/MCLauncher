"""诊断：打印某个版本最终生成的 classpath 关键条目。

用于排查 Forge 启动失败（缺少 srg 客户端 jar / bootstrap 等）。

用法：
    python scripts/cp_probe.py 1.20.1-forge-47.4.27
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import GamePaths, load_version  # noqa: E402
from core.launcher import build_classpath  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 1

    version_id = sys.argv[1]
    paths = GamePaths()
    version = load_version(paths, version_id)

    print(f"版本 ID     : {version.id}")
    print(f"继承自      : {version.inherits_from or '（无）'}")
    print(f"主类        : {version.main_class}")
    print(f"库声明数量  : {len(version.libraries)}")

    classpath = build_classpath(paths, version, {})
    names = [p.name for p in classpath]
    print(f"类路径条目  : {len(names)}")

    print()
    print("—— 关键条目检索 ——")
    buckets = {
        "asm": lambda n: n.startswith("asm"),
        "srg": lambda n: "srg" in n,
        "forge/fml": lambda n: "forge" in n or "fml" in n,
        "client": lambda n: "client" in n,
        "bootstrap": lambda n: "bootstrap" in n.lower(),
        "mixin": lambda n: "mixin" in n.lower(),
        "jopt": lambda n: "jopt" in n.lower(),
    }
    for label, pred in buckets.items():
        hits = [n for n in names if pred(n)]
        print(f"  {label:<12}: {len(hits)}  {hits[:4]}")

    print()
    print("  前 3 条:", names[:3])
    print("  后 3 条:", names[-3:])

    missing = [p for p in classpath if not p.is_file()]
    if missing:
        print()
        print(f"  [WARN] 类路径中有 {len(missing)} 个文件不存在：")
        for path in missing[:10]:
            print(f"      {path}")
    else:
        print()
        print("  [OK] 类路径所有文件均存在")

    # Forge 必须有 srg 客户端 jar
    if version.inherits_from and "forge" in (version.inherits_from or "").lower():
        pass
    if any("forge" in lib.name for lib in version.libraries):
        has_srg = any("srg" in n for n in names)
        print()
        print(f"  [{'OK' if has_srg else 'FAIL'}] Forge 需要 srg 客户端 jar：{'已包含' if has_srg else '缺失'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
