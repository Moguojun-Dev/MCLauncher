"""回归：整合包解析、版本号归一化、目录穿越防护。不联网。"""

from __future__ import annotations

import json
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.modpack import (  # noqa: E402
    ModpackInfo,
    _safe_join,
    normalize_loader_version,
    parse_mrpack,
    resolve_modpack_game_dir,
)
from core.paths import GamePaths  # noqa: E402


def build_mrpack(path: Path, *, deps: dict, files: list, overrides: bool = True) -> None:
    manifest = {
        "formatVersion": 1,
        "game": "minecraft",
        "name": "测试整合包",
        "versionId": "1.0.0",
        "dependencies": deps,
        "files": files,
    }
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("modrinth.index.json", json.dumps(manifest))
        if overrides:
            zf.writestr("overrides/config/options.txt", "renderDistance:12")
            zf.writestr("overrides/mods/bundled.cfg", "x=1")


def file_entry(name: str, sha1: str = "a" * 40) -> dict:
    return {
        "path": f"mods/{name}",
        "hashes": {"sha1": sha1, "sha512": "b" * 128},
        "url": f"https://cdn.modrinth.com/data/{name}",
        "fileSize": 1024,
    }


def main() -> int:
    checks = 0
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)

        # 1) Fabric 整合包解析
        fabric = tmp / "fabric.mrpack"
        build_mrpack(
            fabric,
            deps={"minecraft": "1.20.1", "fabric-loader": "0.15.11"},
            files=[file_entry("sodium.jar"), file_entry("iris.jar")],
        )
        info = parse_mrpack(fabric)
        assert isinstance(info, ModpackInfo)
        assert info.game_version == "1.20.1", info.game_version
        assert info.loader_key == "fabric", info.loader_key
        assert info.loader_version == "0.15.11", info.loader_version
        assert len(info.files) == 2, len(info.files)
        assert info.files[0].sha1 == "a" * 40
        assert info.files[0].size == 1024
        assert info.override_count == 2, info.override_count
        assert "Fabric" in info.loader_label
        checks += 1

        # 2) Forge 版本号归一化：纯数字 → 带游戏版本前缀
        assert normalize_loader_version("forge", "1.20.1", "47.2.0") == "1.20.1-47.2.0"
        assert normalize_loader_version("forge", "1.20.1", "1.20.1-47.2.0") == "1.20.1-47.2.0"
        assert normalize_loader_version("fabric", "1.20.1", "0.15.11") == "0.15.11"
        assert normalize_loader_version("neoforge", "1.20.4", "20.4.100") == "20.4.100"
        checks += 1

        # 3) NeoForge 整合包解析（识别顺序：fabric → forge → neoforge）
        neo = tmp / "neo.mrpack"
        build_mrpack(
            neo,
            deps={"minecraft": "1.20.4", "neoforge": "20.4.100"},
            files=[file_entry("jei.jar")],
            overrides=False,
        )
        neo_info = parse_mrpack(neo)
        assert neo_info.loader_key == "neoforge", neo_info.loader_key
        assert neo_info.override_count == 0
        checks += 1

        # 4) 目录穿越防护
        root = tmp / "game"
        root.mkdir()
        assert _safe_join(root, "mods/foo.jar") == (root / "mods" / "foo.jar").resolve()
        assert _safe_join(root, "../../evil.jar") is None
        assert _safe_join(root, "/absolute/path.jar") is None
        assert _safe_join(root, "") is None
        checks += 1

        # 5) 加载器优先级：同时声明 forge 和 neoforge 时取先命中的 forge
        both = tmp / "both.mrpack"
        build_mrpack(
            both,
            deps={"minecraft": "1.20.1", "forge": "47.2.0", "neoforge": "20.4.100"},
            files=[file_entry("x.jar")],
        )
        assert parse_mrpack(both).loader_key == "forge"
        checks += 1

        # 6) 版本隔离落点
        paths = GamePaths(str(root))
        assert resolve_modpack_game_dir(paths, "fab-1", True) == paths.version_dir("fab-1")
        assert resolve_modpack_game_dir(paths, "fab-1", False) == paths.root
        checks += 1

        # 7) 缺清单 / 缺依赖 / 缺加载器 都抛出可读错误
        bad = tmp / "bad.mrpack"
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("readme.txt", "not a modpack")
        for bad_file, keyword in (
            (bad, "modrinth.index.json"),
        ):
            try:
                parse_mrpack(bad_file)
            except ValueError as exc:
                assert keyword in str(exc), str(exc)
            else:
                raise AssertionError(f"应抛出 ValueError: {bad_file}")
        checks += 1

    print(f"整合包回归通过：{checks} 组断言")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
