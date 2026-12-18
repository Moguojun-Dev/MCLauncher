"""Minecraft 存档读取与解析。

设计目标：一套代码同时读懂**两种**存档布局 —— 任何只看 level.dat 的老代码，
在 26.x 上都会读出一片空白，因为 Mojang 把世界数据拆散了：

旧布局（≤1.21.x）
    level.dat            几乎所有世界信息（种子/时间/天气/出生点…）
    region/*.mca         主世界区块
    DIM-1/, DIM1/        下界与末地
    playerdata/<uuid>.dat  玩家数据

新布局（26.x 起）
    level.dat            只剩名字/版本/模式/是否允许命令（约 428 字节）
    data/minecraft/world_gen_settings.dat   种子与维度生成器
    data/minecraft/world_clocks.dat         世界时间
    data/minecraft/weather.dat              天气
    data/minecraft/game_rules.dat           游戏规则
    dimensions/minecraft/<dim>/region/*.mca 三维度区块
    players/data/<uuid>.dat                 玩家数据

本模块不依赖 Qt，可被命令行脚本与界面页面共同复用。
"""

from __future__ import annotations

import gzip
import json
import os
import struct
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

# ----------------------------------------------------------------------
# NBT 解析（gzip 压缩的 Named Binary Tag）
# ----------------------------------------------------------------------


def read_nbt(path: str | os.PathLike[str]) -> dict[str, Any]:
    """读取一个（gzip 压缩的）NBT 文件，返回顶层复合标签的字典。

    部分新版本文件可能不做压缩，这里做了兜底：gzip 解不开就按原始字节读。
    """
    raw = Path(path).read_bytes()
    try:
        data = gzip.decompress(raw)
    except OSError:
        data = raw
    pos = 0

    def u1() -> int:
        nonlocal pos
        v = data[pos]
        pos += 1
        return v

    def i1() -> int:
        nonlocal pos
        v = struct.unpack_from(">b", data, pos)[0]
        pos += 1
        return v

    def i2() -> int:
        nonlocal pos
        v = struct.unpack_from(">h", data, pos)[0]
        pos += 2
        return v

    def i4() -> int:
        nonlocal pos
        v = struct.unpack_from(">i", data, pos)[0]
        pos += 4
        return v

    def i8() -> int:
        nonlocal pos
        v = struct.unpack_from(">q", data, pos)[0]
        pos += 8
        return v

    def f4() -> float:
        nonlocal pos
        v = struct.unpack_from(">f", data, pos)[0]
        pos += 4
        return v

    def f8() -> float:
        nonlocal pos
        v = struct.unpack_from(">d", data, pos)[0]
        pos += 8
        return v

    def string() -> str:
        nonlocal pos
        n = struct.unpack_from(">H", data, pos)[0]
        pos += 2
        v = data[pos : pos + n].decode("utf-8", "replace")
        pos += n
        return v

    def payload(tag: int) -> Any:
        nonlocal pos
        if tag == 1:
            return i1()
        if tag == 2:
            return i2()
        if tag == 3:
            return i4()
        if tag == 4:
            return i8()
        if tag == 5:
            return f4()
        if tag == 6:
            return f8()
        if tag == 7:
            n = i4()
            v = data[pos : pos + n]
            pos += n
            return list(v)
        if tag == 8:
            return string()
        if tag == 9:
            et = u1()
            n = i4()
            return [payload(et) for _ in range(n)]
        if tag == 10:
            d: dict[str, Any] = {}
            while True:
                t = u1()
                if t == 0:
                    break
                # 注意：必须先读名字再解析值。写成 d[string()] = payload(t)
                # 会因 Python「先右后左」的赋值求值顺序导致字节错位。
                name = string()
                d[name] = payload(t)
            return d
        if tag == 11:
            n = i4()
            v = struct.unpack_from(f">{n}i", data, pos)
            pos += 4 * n
            return list(v)
        if tag == 12:
            n = i4()
            v = struct.unpack_from(f">{n}q", data, pos)
            pos += 8 * n
            return list(v)
        raise ValueError(f"未知 NBT 标签 {tag} @ {pos}")

    if u1() != 10:
        raise ValueError("NBT 顶层不是复合标签")
    string()
    return payload(10)


# ----------------------------------------------------------------------
# 常量映射
# ----------------------------------------------------------------------

GAME_TYPES = {0: "生存", 1: "创造", 2: "冒险", 3: "旁观"}
DIFFICULTIES = {0: "和平", 1: "简单", 2: "普通", 3: "困难"}
DIM_LABELS = {
    "overworld": "主世界",
    "the_nether": "下界",
    "the_end": "末地",
}

ITEM_ZH = {
    "diamond": "钻石", "iron_ingot": "铁锭", "gold_ingot": "金锭", "coal": "煤",
    "redstone": "红石", "lapis_lazuli": "青金石", "emerald": "绿宝石",
    "quartz": "石英", "netherite_scrap": "下界合金碎片", "netherite_ingot": "下界合金锭",
    "obsidian": "黑曜石", "crying_obsidian": "哭泣的黑曜石", "ancient_debris": "远古残骸",
    "diamond_pickaxe": "钻石镐", "diamond_sword": "钻石剑", "diamond_axe": "钻石斧",
    "diamond_shovel": "钻石锹", "diamond_hoe": "钻石锄",
    "netherite_pickaxe": "下界合金镐", "netherite_sword": "下界合金剑",
    "netherite_axe": "下界合金斧", "netherite_shovel": "下界合金锹",
    "netherite_hoe": "下界合金锄", "netherite_spear": "下界合金矛",
    "netherite_helmet": "下界合金头盔", "netherite_chestplate": "下界合金胸甲",
    "netherite_leggings": "下界合金护腿", "netherite_boots": "下界合金靴子",
    "diamond_helmet": "钻石头盔", "diamond_chestplate": "钻石胸甲",
    "diamond_leggings": "钻石护腿", "diamond_boots": "钻石靴子",
    "iron_helmet": "铁头盔", "iron_chestplate": "铁胸甲",
    "iron_leggings": "铁护腿", "iron_boots": "铁靴子",
    "golden_helmet": "金头盔", "golden_chestplate": "金胸甲",
    "golden_leggings": "金护腿", "golden_boots": "金靴子",
    "leather_helmet": "皮革头盔", "leather_chestplate": "皮革胸甲",
    "leather_leggings": "皮革护腿", "leather_boots": "皮革靴子",
    "chainmail_helmet": "锁链头盔", "chainmail_chestplate": "锁链胸甲",
    "chainmail_leggings": "锁链护腿", "chainmail_boots": "锁链靴子",
    "shield": "盾牌", "tnt": "TNT", "wind_charge": "旋风 charge",
    "wooden_sword": "木剑", "wooden_pickaxe": "木镐", "stick": "木棍",
    "oak_log": "橡木原木", "dirt": "泥土", "coarse_dirt": "砂土",
    "water_bucket": "水桶", "oak_boat": "橡木船", "lantern": "灯笼",
    "apple": "苹果", "golden_apple": "金苹果", "enchanted_golden_apple": "附魔金苹果",
    "glow_berries": "发光浆果", "melon_slice": "西瓜片", "chorus_fruit": "紫颂果",
    "oak_sapling": "橡木树苗", "leaf_litter": "落叶", "spruce_door": "云杉木门",
    "dark_oak_fence_gate": "深色橡木栅栏门", "moss_carpet": "苔藓地毯",
    "snowball": "雪球", "netherite_block": "下界合金块",
    "happy_ghast_spawn_egg": "快乐恶魂刷怪蛋", "harness": "挽具",
    "red_stained_glass": "红色染色玻璃", "short_grass": "短草",
    "iron_pickaxe": "铁镐", "iron_sword": "铁剑", "golden_sword": "金剑",
    "trident": "三叉戟", "mace": "重锤", "bow": "弓", "crossbow": "弩",
    "totem_of_undying": "不死图腾", "beacon": "信标", "conduit": "潮涌核心",
    "enchanting_table": "附魔台", "smithing_table": "锻造台", "bookshelf": "书架",
    "sea_lantern": "海晶灯", "ender_eye": "末影之眼", "elytra": "鞘翅",
    "torch": "火把", "flint_and_steel": "打火石", "furnace": "熔炉",
    "crafting_table": "工作台", "chest": "箱子", "sticky_piston": "黏性活塞",
    "piston": "活塞", "observer": "侦测器", "hopper": "漏斗",
    "slime_ball": "黏液球", "slime_spawn_egg": "黏液刷怪蛋",
    "cobblestone": "圆石", "stone": "石头", "oak_planks": "橡木木板",
    "netherrack": "下界岩", "glass": "玻璃", "kelp": "海带",
    "flint": "燧石", "gold_nugget": "金粒", "sponge": "海绵",
}


def item_label(item_id: str) -> str:
    """把 minecraft:xxx 翻译成中文，翻不出就退回原名。"""
    short = item_id.removeprefix("minecraft:")
    return ITEM_ZH.get(short, short.replace("_", " "))


# ----------------------------------------------------------------------
# 存档信息
# ----------------------------------------------------------------------


@dataclass
class SaveInfo:
    """一个存档目录解析出的全部信息。"""

    folder: str
    path: str
    name: str = ""
    layout: str = "legacy"          # legacy / modern
    version_name: str = ""
    data_version: int = 0
    game_type: int = 0
    hardcore: bool = False
    allow_commands: bool = False
    difficulty: str = ""
    seed: int | None = None
    last_played: datetime | None = None
    spawn: tuple[int, int, int] | None = None
    day_ticks: int | None = None
    size_bytes: int = 0
    dim_bytes: dict[str, int] = field(default_factory=dict)
    play_time_ticks: int = 0
    deaths: int = 0
    mined: int = 0
    placed: int = 0
    killed: int = 0
    walk_km: float = 0.0
    top_killed: list[tuple[str, int]] = field(default_factory=list)
    top_mined: list[tuple[str, int]] = field(default_factory=list)
    player_pos: tuple[float, float, float] | None = None
    health: float | None = None
    food: int | None = None
    xp_level: int | None = None
    score: int | None = None
    inventory: list[tuple[int, str, int]] = field(default_factory=list)
    equipment: list[tuple[str, str]] = field(default_factory=list)
    advancements_done: int = 0

    # ---- 派生展示字段 ------------------------------------------------
    @property
    def game_type_label(self) -> str:
        base = GAME_TYPES.get(self.game_type, str(self.game_type))
        if self.hardcore:
            return f"{base} · 极限"
        if self.allow_commands:
            return f"{base} · 命令开启"
        return base

    @property
    def play_hours(self) -> float:
        return self.play_time_ticks / 20 / 3600

    @property
    def in_game_days(self) -> float:
        """世界内经过的天数（一天 24000 ticks）。"""
        return (self.day_ticks or 0) / 24000

    def to_dict(self) -> dict[str, Any]:
        return {
            "folder": self.folder,
            "name": self.name,
            "path": self.path,
            "layout": self.layout,
            "version": self.version_name,
            "data_version": self.data_version,
            "game_type": self.game_type_label,
            "hardcore": self.hardcore,
            "allow_commands": self.allow_commands,
            "difficulty": self.difficulty,
            "seed": self.seed,
            "last_played": self.last_played.isoformat() if self.last_played else None,
            "spawn": self.spawn,
            "day_ticks": self.day_ticks,
            "size_mb": round(self.size_bytes / 1024**2, 2),
            "dim_mb": {k: round(v / 1024**2, 2) for k, v in self.dim_bytes.items()},
            "play_hours": round(self.play_hours, 2),
            "in_game_days": round(self.in_game_days, 1),
            "deaths": self.deaths,
            "mined": self.mined,
            "placed": self.placed,
            "killed": self.killed,
            "walk_km": round(self.walk_km, 2),
            "top_killed": self.top_killed,
            "top_mined": self.top_mined,
            "player_pos": self.player_pos,
            "health": self.health,
            "food": self.food,
            "xp_level": self.xp_level,
            "score": self.score,
            "inventory": self.inventory,
            "equipment": self.equipment,
            "advancements_done": self.advancements_done,
        }


# ----------------------------------------------------------------------
# 内部解析
# ----------------------------------------------------------------------


def _dir_size(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for dirpath, _dirnames, filenames in os.walk(path):
        for name in filenames:
            try:
                total += (Path(dirpath) / name).stat().st_size
            except OSError:
                pass
    return total


def _dim_regions(save: Path) -> dict[str, int]:
    """返回 {维度: region 目录字节数}，同时兼容新旧两种布局。"""
    out: dict[str, int] = {}
    modern = save / "dimensions" / "minecraft"
    if modern.is_dir():
        for dim in modern.iterdir():
            region = dim / "region"
            if region.is_dir():
                out[dim.name] = _dir_size(region)
        return out
    legacy = [("overworld", save / "region"), ("the_nether", save / "DIM-1" / "region"),
              ("the_end", save / "DIM1" / "region")]
    for key, region in legacy:
        if region.is_dir():
            out[key] = _dir_size(region)
    return out


def _mtime(ts: int | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromtimestamp(ts / 1000)
    except (OSError, OverflowError, ValueError):
        return None


def _read_player(save: Path, modern: bool) -> dict[str, Any]:
    pdir = save / "players" / "data" if modern else save / "playerdata"
    if not pdir.is_dir():
        return {}
    files = sorted(pdir.glob("*.dat"))
    if not files:
        return {}
    try:
        return read_nbt(files[0])  # type: ignore[return-value]
    except (OSError, ValueError, struct.error, IndexError, EOFError):
        return {}


def _read_stats(save: Path, modern: bool) -> dict[str, Any]:
    sdir = save / "players" / "stats" if modern else save / "stats"
    if not sdir.is_dir():
        return {}
    files = sorted(sdir.glob("*.json"))
    if not files:
        return {}
    try:
        return json.loads(files[0].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _read_advancements(save: Path, modern: bool) -> int:
    adir = save / "players" / "advancements" if modern else save / "advancements"
    if not adir.is_dir():
        return 0
    done = 0
    for f in adir.glob("*.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        done += sum(
            1 for v in data.values()
            if isinstance(v, dict) and v.get("done")
        )
    return done


def _inventory_items(player: dict[str, Any]) -> list[tuple[int, str, int]]:
    items: list[tuple[int, str, int]] = []
    raw = player.get("Inventory") or []
    if isinstance(raw, list):
        for it in raw:
            if not isinstance(it, dict):
                continue
            item_id = str(it.get("id", ""))
            if not item_id:
                continue
            count = int(it.get("count", it.get("Count", 1)) or 1)
            # 不要写 it.get("Slot", ...) or -1 —— Slot 为 0 时会被当成假值
            slot_val = it.get("Slot", it.get("slot", -1))
            slot = int(slot_val) if slot_val is not None else -1
            items.append((slot, item_id, count))
    return items


EQUIP_PARTS = {
    "mainhand": "主手", "offhand": "副手", "head": "头盔",
    "chest": "胸甲", "legs": "护腿", "feet": "靴子",
}


def _equipment_items(player: dict[str, Any]) -> list[tuple[str, str]]:
    """26.x 把穿戴装备单独放进 equipment 复合标签，按身体部位作键。"""
    out: list[tuple[str, str]] = []
    raw = player.get("equipment")
    if isinstance(raw, dict):
        for part, item in raw.items():
            if isinstance(item, dict) and item.get("id"):
                label = EQUIP_PARTS.get(str(part), str(part))
                out.append((label, str(item["id"])))
    return out


# ----------------------------------------------------------------------
# 对外接口
# ----------------------------------------------------------------------


def read_save(folder: str | os.PathLike[str]) -> SaveInfo:
    """解析单个存档目录，新旧布局自动识别。"""
    save = Path(folder)
    info = SaveInfo(folder=save.name, path=str(save))
    info.size_bytes = _dir_size(save)
    info.dim_bytes = _dim_regions(save)
    info.layout = "modern" if (save / "dimensions").is_dir() else "legacy"

    try:
        data = read_nbt(save / "level.dat").get("Data", {})  # type: ignore[union-attr]
    except (OSError, ValueError, struct.error, IndexError, EOFError):
        data = {}

    version = data.get("Version") or {}
    info.name = str(data.get("LevelName") or info.folder)
    info.version_name = str(version.get("Name", ""))
    info.data_version = int(version.get("Id", 0) or 0)
    info.game_type = int(data.get("GameType", 0) or 0)
    info.hardcore = bool(data.get("hardcore", 0))
    info.allow_commands = bool(data.get("allowCommands", 0))
    diff = data.get("Difficulty")
    if diff is None and isinstance(data.get("difficulty_settings"), dict):
        # 26.x：难度搬进了 difficulty_settings，且改用英文名
        names = {"peaceful": "和平", "easy": "简单", "normal": "普通", "hard": "困难"}
        raw = data["difficulty_settings"].get("difficulty")
        info.difficulty = names.get(str(raw), str(raw) if raw else "")
    else:
        info.difficulty = DIFFICULTIES.get(diff, "") if diff is not None else ""
    info.last_played = _mtime(data.get("LastPlayed"))
    sx, sy, sz = data.get("SpawnX"), data.get("SpawnY"), data.get("SpawnZ")
    if None not in (sx, sy, sz):
        info.spawn = (int(sx), int(sy), int(sz))
    elif isinstance(data.get("spawn"), dict):
        # 26.x：spawn = {pos: [x,y,z], dimension: ...}
        pos = data["spawn"].get("pos")
        if isinstance(pos, list) and len(pos) == 3:
            info.spawn = (int(pos[0]), int(pos[1]), int(pos[2]))

    if info.layout == "modern":
        # 26.x：世界数据被拆散到 data/minecraft/ 下的独立文件
        base = save / "data" / "minecraft"
        for fname in (
            "world_gen_settings.dat",
            "world_clocks.dat",
        ):
            p = base / fname
            if not p.is_file():
                continue
            try:
                payload = read_nbt(p).get("data", {})  # type: ignore[union-attr]
            except (OSError, ValueError, struct.error, IndexError, EOFError):
                continue
            if fname == "world_gen_settings.dat":
                info.seed = payload.get("seed")
                info.hardcore = info.hardcore or bool(payload.get("hardcore", 0))
            else:
                over = payload.get("minecraft:overworld") or {}
                info.day_ticks = int(over.get("total_ticks", 0) or 0)
    else:
        wgs = data.get("WorldGenSettings") or {}
        info.seed = wgs.get("seed", data.get("RandomSeed"))
        info.day_ticks = int(data.get("DayTime", 0) or 0)

    modern = info.layout == "modern"
    player = _read_player(save, modern)
    if player:
        pos = player.get("Pos")
        if isinstance(pos, list) and len(pos) == 3:
            info.player_pos = (round(pos[0], 1), round(pos[1], 1), round(pos[2], 1))
        info.health = float(player["Health"]) if "Health" in player else None
        info.food = int(player["foodLevel"]) if "foodLevel" in player else None
        info.xp_level = int(player["XpLevel"]) if "XpLevel" in player else None
        info.score = int(player["Score"]) if "Score" in player else None
        info.inventory = _inventory_items(player)
        info.equipment = _equipment_items(player)

    stats = _read_stats(save, modern).get("stats", {})
    custom = stats.get("minecraft:custom", {})
    info.play_time_ticks = int(custom.get("minecraft:play_time", 0) or 0)
    info.deaths = int(custom.get("minecraft:deaths", 0) or 0)
    info.walk_km = round(int(custom.get("minecraft:walk_one_cm", 0) or 0) / 100000, 2)
    info.mined = sum(stats.get("minecraft:mined", {}).values())
    info.placed = sum(stats.get("minecraft:used", {}).values())
    info.killed = sum(stats.get("minecraft:killed", {}).values())
    info.top_killed = [
        (k.removeprefix("minecraft:"), v)
        for k, v in sorted(stats.get("minecraft:killed", {}).items(), key=lambda x: -x[1])[:6]
    ]
    info.top_mined = [
        (k.removeprefix("minecraft:"), v)
        for k, v in sorted(stats.get("minecraft:mined", {}).items(), key=lambda x: -x[1])[:6]
    ]
    info.advancements_done = _read_advancements(save, modern)
    return info


def scan_saves(saves_dir: str | os.PathLike[str]) -> list[SaveInfo]:
    """扫描一个 saves 目录，返回按最后游玩时间倒序的存档列表。"""
    root = Path(saves_dir)
    if not root.is_dir():
        return []
    found: list[SaveInfo] = []
    for entry in sorted(root.iterdir()):
        if entry.is_dir() and (entry / "level.dat").is_file():
            try:
                found.append(read_save(entry))
            except Exception:  # noqa: BLE001 - 单个坏档不该拖垮整个列表
                found.append(SaveInfo(
                    folder=entry.name,
                    path=str(entry),
                    name=entry.name,
                    size_bytes=_dir_size(entry),
                ))
                found[-1].version_name = "（解析失败）"
    found.sort(key=lambda s: s.last_played or datetime.min, reverse=True)
    return found


def candidate_saves_roots(game_root: str | os.PathLike[str]) -> list[tuple[str, Path]]:
    """列出值得扫描的 saves 目录（带来源标签）。

    启动器自己的目录之外，还兼容两类常见情况：
      1. 版本隔离 / PCL 风格：saves 藏在 versions/<版本>/saves 下
      2. 官方启动器的 %APPDATA%/.minecraft/saves
    """
    root = Path(game_root)
    out: list[tuple[str, Path]] = []

    def add(label: str, path: Path) -> None:
        if path.is_dir() and path not in {p for _, p in out}:
            out.append((label, path))

    add("当前游戏目录", root / "saves")
    versions = root / "versions"
    if versions.is_dir():
        for v in sorted(versions.iterdir()):
            add(f"版本隔离 · {v.name}", v / "saves")

    appdata = os.environ.get("APPDATA")
    if appdata:
        add("官方启动器", Path(appdata) / ".minecraft" / "saves")
    return out
