"""生成应用图标 assets/app.ico。

画法在 ui/appicon.py —— 与窗口图标共用同一份代码，
所以 exe、任务栏、标题栏看到的是同一颗草方块。

用法：
    <venv>/python scripts/make_icon.py
"""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

# 生成位图不需要窗口
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT_DIR = ROOT / "assets"
PNG_PATH = OUT_DIR / "app_256.png"
ICO_PATH = OUT_DIR / "app.ico"

# 每一档单独渲染，而不是把 256 缩下去 —— 小尺寸单独画才不会糊成一团
SIZES = (16, 24, 32, 48, 64, 128, 256)


def _png_bytes(size: int) -> bytes:
    from PySide6.QtCore import QBuffer, QIODevice

    from ui.appicon import render_image

    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    render_image(size).save(buf, "PNG")
    buf.close()
    return bytes(buf.data())


def render_png() -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    PNG_PATH.write_bytes(_png_bytes(256))
    return PNG_PATH


def png_to_ico() -> Path:
    """手写 ICO 容器：头 + 目录表 + 各档 PNG 数据。

    Vista 之后 Windows 支持 ICO 里塞 PNG，所以可以把每一档单独渲染的结果
    原样放进去，不用缩图。目录项宽高各一字节，256 用 0 表示。
    """
    frames = [(size, _png_bytes(size)) for size in SIZES]

    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = 6 + 16 * len(frames)
    entries = bytearray()
    payload = bytearray()
    for size, data in frames:
        dim = 0 if size >= 256 else size
        entries += struct.pack(
            "<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset
        )
        payload += data
        offset += len(data)

    ICO_PATH.write_bytes(header + bytes(entries) + bytes(payload))
    return ICO_PATH


def main() -> int:
    png = render_png()
    ico = png_to_ico()
    print(f"PNG -> {png} ({png.stat().st_size} B)")
    print(f"ICO -> {ico} ({ico.stat().st_size} B, {len(SIZES)} 档)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
