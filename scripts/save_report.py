"""存档 HTML 报告生成器（中量档）。

把存档解析结果渲染成一张自包含的 HTML「档案卡」，浅色扁平风、
与启动器界面同一套配色，可直接双击在浏览器里查看。

用法：
    python scripts/save_report.py                       # 报告启动器目录下全部存档
    python scripts/save_report.py <存档或saves目录>
    python scripts/save_report.py <目录> -o 报告.html    # 指定输出文件
"""

from __future__ import annotations

import argparse
import html
import sys
from datetime import datetime
from pathlib import Path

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
SaveInfo = _saves_mod.SaveInfo

# 与 ui/theme.py 保持一致的浅色配色
C = {
    "primary": "#2F7D32", "primary_soft": "#E8F3E9", "bg": "#F4F6F8",
    "panel": "#FFFFFF", "border": "#E3E7EB", "text": "#1F2328",
    "dim": "#6B737C", "faint": "#9AA2AB", "warn": "#B8860B",
    "danger": "#C23B3B", "blue": "#2C6E9B",
}


def _esc(v) -> str:
    return html.escape(str(v))


def _last(s: SaveInfo) -> str:
    return s.last_played.strftime("%Y-%m-%d %H:%M") if s.last_played else "未知"


def _fmt_mb(n: int) -> str:
    return f"{n / 1024**2:.1f} MB"


def _stat_cell(label: str, value: str, color: str = C["text"]) -> str:
    return (
        f'<div class="cell"><div class="lbl">{_esc(label)}</div>'
        f'<div class="val" style="color:{color}">{_esc(value)}</div></div>'
    )


def _seed_text(seed: int | None) -> str:
    return str(seed) if seed is not None else "未知"


def render_card(s: SaveInfo) -> str:
    """渲染单个存档的档案卡片段。"""
    pos = ""
    if s.player_pos:
        pos = f"{s.player_pos[0]}, {s.player_pos[1]}, {s.player_pos[2]}"
    health_color = C["text"]
    if s.health is not None:
        health_color = C["danger"] if s.health <= 10 else C["text"]

    dims = ""
    if s.dim_bytes:
        parts = []
        for key, size in sorted(s.dim_bytes.items(), key=lambda x: -x[1]):
            label = {"overworld": "主世界", "the_nether": "下界", "the_end": "末地"}.get(key, key)
            parts.append(f'<span class="dim">{_esc(label)} {_fmt_mb(size)}</span>')
        dims = '<div class="dims">' + "".join(parts) + "</div>"

    inv_items = ""
    for _slot, item_id, count in s.inventory[:18]:
        inv_items += (
            f'<span class="chip">{_esc(item_label(item_id))}'
            f'<b>×{count}</b></span>'
        )
    if len(s.inventory) > 18:
        inv_items += f'<span class="chip more">…共 {len(s.inventory)} 格</span>'

    kill_rank = ""
    if s.top_killed:
        kill_rank = " · ".join(f"{_esc(k)}×{v}" for k, v in s.top_killed[:4])
    mine_rank = ""
    if s.top_mined:
        mine_rank = " · ".join(f"{_esc(k)}×{v}" for k, v in s.top_mined[:4])

    return f"""
<section class="card">
  <header>
    <div>
      <h2>{_esc(s.name)}</h2>
      <div class="sub">{_esc(s.folder)} · 版本 {_esc(s.version_name or '?')}
        · {'新版 26.x' if s.layout == 'modern' else '旧版布局'}
        · {_fmt_mb(s.size_bytes)}</div>
    </div>
    <div class="pill">{_esc(s.game_type_label)}</div>
  </header>
  <div class="grid">
    {_stat_cell('世界种子', _seed_text(s.seed), C['blue'])}
    {_stat_cell('最后游玩', _last(s))}
    {_stat_cell('难度', s.difficulty or '未知')}
    {_stat_cell('进度完成', f'{s.advancements_done} 项')}
    {_stat_cell('游玩时长', f'{s.play_hours:.2f} 小时')}
    {_stat_cell('世界内天数', f'第 {s.in_game_days:.1f} 天')}
    {_stat_cell('行走 / 死亡', f'{s.walk_km} km / {s.deaths} 次')}
    {_stat_cell('破坏 / 放置', f'{s.mined} / {s.placed}')}
    {_stat_cell('击杀总数', str(s.killed))}
    {_stat_cell('玩家坐标', pos or '未知')}
    {_stat_cell('生命 / 饥饿', (
        f'{s.health:.1f}/20 · {s.food}/20' if s.health is not None else '未知'), health_color)}
    {_stat_cell('等级 / 分数', (
        f'{s.xp_level} 级 · {s.score} 分' if s.xp_level is not None else '未知'))}
  </div>
  {dims}
  {(f'<div class="rank">击杀榜：{kill_rank}</div>') if kill_rank else ''}
  {(f'<div class="rank">挖掘榜：{mine_rank}</div>') if mine_rank else ''}
  {(f'<div class="inv">{inv_items}</div>') if inv_items else ''}
  <div class="path">{_esc(s.path)}</div>
</section>"""


def render_report(saves: list[SaveInfo], title: str) -> str:
    """渲染整份报告。"""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    body = "".join(render_card(s) for s in saves) or (
        '<section class="card"><h2>没有找到存档</h2></section>'
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{_esc(title)}</title>
<style>
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{
  font-family: "Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", sans-serif;
  background: {C['bg']}; color: {C['text']}; padding: 32px 20px; font-size: 13px;
}}
.wrap {{ max-width: 980px; margin: 0 auto; }}
h1 {{ font-size: 20px; color: {C['primary']}; margin-bottom: 4px; }}
.meta {{ color: {C['dim']}; margin-bottom: 24px; }}
.card {{
  background: {C['panel']}; border: 1px solid {C['border']};
  border-radius: 12px; padding: 20px; margin-bottom: 20px;
}}
.card header {{
  display: flex; justify-content: space-between; align-items: flex-start;
  gap: 12px; margin-bottom: 16px;
}}
.card h2 {{ font-size: 16px; margin-bottom: 4px; }}
.sub {{ color: {C['dim']}; }}
.pill {{
  background: {C['primary_soft']}; color: {C['primary']}; white-space: nowrap;
  border-radius: 10px; padding: 4px 12px; font-size: 12px; font-weight: 600;
}}
.grid {{
  display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 10px;
}}
.cell {{ background: {C['bg']}; border-radius: 8px; padding: 10px 12px; }}
.lbl {{ color: {C['faint']}; font-size: 11px; margin-bottom: 3px; }}
.val {{ font-size: 13px; font-weight: 600; word-break: break-all; }}
.dims {{ margin-top: 14px; display: flex; flex-wrap: wrap; gap: 8px; }}
.dim {{
  background: {C['primary_soft']}; color: {C['primary']};
  border-radius: 8px; padding: 4px 10px; font-size: 12px;
}}
.rank {{ margin-top: 12px; color: {C['dim']}; }}
.inv {{ margin-top: 12px; display: flex; flex-wrap: wrap; gap: 6px; }}
.chip {{
  background: {C['bg']}; border: 1px solid {C['border']};
  border-radius: 6px; padding: 3px 8px; font-size: 12px;
}}
.chip b {{ color: {C['primary']}; font-weight: 600; margin-left: 3px; }}
.chip.more {{ color: {C['dim']}; }}
.path {{ margin-top: 12px; color: {C['faint']}; font-size: 11px;
  font-family: Consolas, monospace; word-break: break-all; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>{_esc(title)}</h1>
  <div class="meta">共 {len(saves)} 个存档 · 生成于 {now}</div>
  {body}
</div>
</body>
</html>"""


def main() -> int:
    parser = argparse.ArgumentParser(description="生成存档 HTML 报告")
    parser.add_argument("path", nargs="?", help="saves 目录或单个存档目录")
    parser.add_argument("-o", "--out", help="输出 HTML 文件路径")
    args = parser.parse_args()

    saves: list[SaveInfo] = []
    if args.path:
        target = Path(args.path)
        if (target / "level.dat").is_file():
            saves = [read_save(target)]
        else:
            saves = scan_saves(target)
    else:
        for _label, saves_dir in candidate_saves_roots(default_game_dir()):
            saves.extend(scan_saves(saves_dir))
        saves.sort(key=lambda s: s.last_played or datetime.min, reverse=True)

    title = "Minecraft 存档档案"
    out = Path(args.out) if args.out else Path("save_report.html")
    out.write_text(render_report(saves, title), encoding="utf-8")
    print(f"已生成：{out.resolve()}（{len(saves)} 个存档）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
