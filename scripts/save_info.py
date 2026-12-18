"""存档信息命令行工具（轻量档）。

用法：
    python scripts/save_info.py                 # 扫描启动器游戏目录下所有存档
    python scripts/save_info.py <路径>          # 查看指定 saves 目录或单个存档
    python scripts/save_info.py --json          # 以 JSON 输出，方便其他工具消费

示例：
    python scripts/save_info.py "D:/Games/.minecraft/saves"
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# 让脚本能直接从项目根导入 core 包。
# 注意：core/__init__.py 会连带导入 requests 等第三方依赖；
# 如果当前解释器没装，就退回「直接加载模块文件」的方式，
# 保证这个工具在任何裸 Python 上都能跑（它本身零依赖）。
def _load_core_saves():
    try:
        from core import saves as _saves
        from core.paths import default_game_dir as _dgd
        return _saves, _dgd
    except ImportError:
        import importlib.util

        root = Path(__file__).resolve().parents[1]

        def load(name: str, rel: str):
            spec = importlib.util.spec_from_file_location(name, root / rel)
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            return module

        paths = load("core_paths_standalone", "core/paths.py")
        saves = load("core_saves_standalone", "core/saves.py")
        return saves, paths.default_game_dir

_saves_mod, default_game_dir = _load_core_saves()
candidate_saves_roots = _saves_mod.candidate_saves_roots
item_label = _saves_mod.item_label
read_save = _saves_mod.read_save
scan_saves = _saves_mod.scan_saves


def _fmt_bytes(n: int) -> str:
    return f"{n / 1024**2:.1f} MB"


def _print_overview(saves: list, source: str) -> None:
    print(f"\n=== {source} · 共 {len(saves)} 个存档 ===")
    if not saves:
        print("  （没有找到存档）")
        return
    for i, s in enumerate(saves, 1):
        last = s.last_played.strftime("%Y-%m-%d %H:%M") if s.last_played else "未知"
        print(f"  [{i}] {s.name}  ({s.folder})")
        print(f"      版本 {s.version_name or '?'} · {s.game_type_label} · "
              f"{_fmt_bytes(s.size_bytes)} · 最后游玩 {last}")


def _print_detail(s) -> None:
    print(f"\n┌─ 存档档案：{s.name}（{s.folder}）")
    print(f"│  路径      : {s.path}")
    print(f"│  布局      : {'新版 26.x' if s.layout == 'modern' else '旧版'} · "
          f"版本 {s.version_name or '?'} (DataVersion {s.data_version})")
    print(f"│  模式      : {s.game_type_label} · 难度 {s.difficulty or '?'}")
    print(f"│  种子      : {s.seed if s.seed is not None else '未知'}")
    last = s.last_played.strftime("%Y-%m-%d %H:%M") if s.last_played else "未知"
    print(f"│  最后游玩  : {last}")
    if s.spawn:
        print(f"│  出生点    : {s.spawn[0]}, {s.spawn[1]}, {s.spawn[2]}")
    if s.player_pos:
        print(f"│  玩家位置  : {s.player_pos[0]}, {s.player_pos[1]}, {s.player_pos[2]}")
    if s.health is not None:
        print(f"│  玩家状态  : 生命 {s.health:.1f}/20 · 饥饿 {s.food} · "
              f"{s.xp_level} 级 · 分数 {s.score}")
    print(f"│  世界时间  : 第 {s.in_game_days:.1f} 天")
    print(f"│  体积      : {_fmt_bytes(s.size_bytes)}")
    if s.dim_bytes:
        names = {"overworld": "主世界", "the_nether": "下界", "the_end": "末地"}
        dims = " · ".join(
            f"{names.get(k, k)}:{_fmt_bytes(v)}"
            for k, v in sorted(s.dim_bytes.items(), key=lambda x: -x[1])
        )
        print(f"│  维度      : {dims}")
    print(f"│  游玩时长  : {s.play_hours:.2f} 小时 · 行走 {s.walk_km} km · 死亡 {s.deaths} 次")
    print(f"│  破坏/放置 : {s.mined} / {s.placed} · 击杀 {s.killed} · 进度 {s.advancements_done}")
    if s.top_killed:
        top = ", ".join(f"{k}×{v}" for k, v in s.top_killed[:4])
        print(f"│  击杀榜    : {top}")
    if s.top_mined:
        top = ", ".join(f"{k}×{v}" for k, v in s.top_mined[:4])
        print(f"│  挖掘榜    : {top}")
    if s.equipment:
        eq = " · ".join(f"{part} {item_label(item_id)}" for part, item_id in s.equipment)
        print(f"│  穿戴      : {eq}")
    if s.inventory:
        print("│  背包      :")
        for slot, item_id, count in s.inventory[:16]:
            print(f"│    [{slot:>2}] {item_label(item_id)} ×{count}")
        if len(s.inventory) > 16:
            print(f"│    … 共 {len(s.inventory)} 格")
    print("└" + "─" * 40)


def main() -> int:
    parser = argparse.ArgumentParser(description="Minecraft 存档信息查看工具")
    parser.add_argument("path", nargs="?", help="saves 目录或单个存档目录，默认扫描游戏目录")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出")
    parser.add_argument("--detail", action="store_true", help="输出完整详情")
    args = parser.parse_args()

    if args.path:
        target = Path(args.path)
        if (target / "level.dat").is_file():
            saves = [read_save(target)]
            source = str(target)
        else:
            saves = scan_saves(target)
            source = str(target)
    else:
        root = default_game_dir()
        saves = []
        for label, saves_dir in candidate_saves_roots(root):
            found = scan_saves(saves_dir)
            saves.extend(found)
            if not args.json:
                _print_overview(found, label)
        if args.json:
            print(json.dumps([s.to_dict() for s in saves], ensure_ascii=False, indent=2))
            return 0
        print(f"\n（扫描根目录：{root}）")
        return 0

    if args.json:
        print(json.dumps([s.to_dict() for s in saves], ensure_ascii=False, indent=2))
        return 0

    if args.detail:
        for s in saves:
            _print_detail(s)
    else:
        _print_overview(saves, source)
        if saves:
            print("\n（加 --detail 查看完整档案，--json 输出机器可读格式）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
