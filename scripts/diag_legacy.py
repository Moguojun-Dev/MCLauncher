"""远古版本优化模块自检（对应 2026-11-19 的卡顿排查）。"""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, ".")
from core.legacy import is_legacy, system_ram_mb, build_memory_args, optimize_options

print("== is_legacy ==")
for v in ["b1.7.3", "a1.2.5", "1.7.10", "1.12.2", "1.13", "1.20.1", "24w14a", "26.1"]:
    print(f"  {v:8s} -> {is_legacy(v)}")

ram = system_ram_mb()
print(f"== 本机内存: {ram} MB ({(ram or 0)//1024} GB)")

print("== build_memory_args ==")
for v, mx in [("b1.7.3", 4096), ("1.7.10", 4096), ("1.20.1", 4096), ("1.20.1", 8192), ("26.1", 4096)]:
    args, notes = build_memory_args(v, mx, 512)
    print(f"  {v} max={mx}: {' '.join(args)}")
    for n in notes:
        print(f"    - {n}")

print("== optimize_options ==")
d = Path(tempfile.gettempdir()) / "mc-opts-test"
d.mkdir(exist_ok=True)
opts = d / "options.txt"
opts.write_text(
    "music:1.0\nrenderDistance:12\nfancyGraphics:true\nao:1\nsmoothLighting:true\nuseVbo:false\nunknownKey:whatever\nversion:2820\n",
    encoding="utf-8",
)
changes = optimize_options(d)
for c in changes:
    print(f"  - {c}")
print("  --- modified ---")
print("  " + opts.read_text(encoding="utf-8").replace("\n", "\n  ").rstrip())
print(f"  backup exists: {(d / 'options.txt.bak').exists()}")
print(f"  rerun (idempotent): {optimize_options(d)}")
