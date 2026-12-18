"""验证库冲突消解：同名构件只能保留一个版本。"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.version import _library_key, _merge_libraries


def main() -> int:
    print("=== 去重键（group:artifact，不含版本）===")
    notes = [
        "org.ow2.asm:asm:9.6",
        "org.ow2.asm:asm:9.10.1",
        "org.ow2.asm:asm-tree:9.10.1",
        "net.fabricmc:fabric-loader:0.19.5",
        "net.fabricmc:sponge-mixin:0.17.4+mixin.0.8.7",
        "com.example:lib:1.0:natives-windows",
        "com.example:lib:1.0:natives-linux",
        "a:b:1:c",
        "a:b",
    ]
    for name in notes:
        print(f"  {name:<42} -> {_library_key({'name': name})}")

    print()
    print("=== 合并：父版本 ASM 9.6，子版本 ASM 9.10.1 ===")
    parent = [
        {"name": "org.ow2.asm:asm:9.6"},
        {"name": "com.google.guava:guava:32.1.2"},
        {"name": "org.ow2.asm:asm:9.6"},
    ]
    child = [
        {"name": "org.ow2.asm:asm:9.10.1"},
        {"name": "net.fabricmc:fabric-loader:0.19.5"},
        {"name": "org.ow2.asm:asm:9.10.1"},
    ]
    merged = _merge_libraries(parent, child)
    for item in merged:
        print(f"  {item['name']}")

    print()
    failures: list[str] = []

    asm = [x["name"] for x in merged if x["name"].startswith("org.ow2.asm:asm:")]
    if len(asm) != 1:
        failures.append(f"ASM 应只保留 1 个版本，实际 {len(asm)}: {asm}")
    elif asm[0] != "org.ow2.asm:asm:9.10.1":
        failures.append(f"ASM 应保留子版本 9.10.1，实际 {asm[0]}")
    else:
        print("  [OK] ASM 只保留子版本的 9.10.1")

    if any(x["name"] == "com.google.guava:guava:32.1.2" for x in merged):
        print("  [OK] 父版本独有的库被保留")
    else:
        failures.append("父版本独有的库丢失")

    if any(x["name"] == "net.fabricmc:fabric-loader:0.19.5" for x in merged):
        print("  [OK] 子版本新增的库被保留")
    else:
        failures.append("子版本新增的库丢失")

    # 顺序：父版本库应排在子版本库之前
    pos_asm = next(i for i, x in enumerate(merged) if x["name"].startswith("org.ow2.asm:asm:"))
    pos_fab = next(i for i, x in enumerate(merged) if x["name"].startswith("net.fabricmc:"))
    if pos_asm < pos_fab:
        print("  [OK] 父版本库排在子版本库之前")
    else:
        failures.append("库顺序错误：子版本库不应排在父版本库之前")

    print()
    if failures:
        print("失败：")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("全部通过 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
