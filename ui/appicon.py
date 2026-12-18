"""应用图标绘制：一颗等距投影的草方块。

打包图标（scripts/make_icon.py）和窗口图标（main.py）共用这一份画法，
避免出现「exe 是方块、任务栏还是绿底 MC」的两张脸。

所有几何都按 size 归一化，16 px 到 256 px 用的是同一套坐标，
所以任务栏小图标和 exe 大图标是同一颗方块，只是分辨率不同。
"""

from __future__ import annotations

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)

# ---- 调色板 ---------------------------------------------------------
# 顶面：草绿，四个色阶用来做像素颗粒
TOP_VARIANTS = ("#8FD35D", "#7CC44B", "#71B840", "#9BDD69")
# 正对观众的右脸：日晒过的泥土
RIGHT_VARIANTS = ("#96683F", "#8A5C36", "#A07348", "#7E522E")
# 背光的左脸：暗一档
LEFT_VARIANTS = ("#754D2B", "#6A4423", "#7F5733", "#5E3B1C")
# 侧面上沿垂下来的草皮
GRASS_RIGHT = ("#6DB93E", "#63AC35", "#79C54A", "#59A02E")
GRASS_LEFT = ("#54912A", "#4C8624", "#5E9C31", "#44771E")

OUTLINE = QColor(29, 46, 18, 205)

UINT = 1.7320508075688772  # sqrt(3)，等距投影里 30° 斜边的比例


def _shade(color: QColor, factor: float) -> QColor:
    """整体提亮 / 压暗，保住 alpha。factor > 1 提亮。"""
    return QColor(
        max(0, min(255, round(color.red() * factor))),
        max(0, min(255, round(color.green() * factor))),
        max(0, min(255, round(color.blue() * factor))),
        color.alpha(),
    )


def _path(poly: QPolygonF) -> QPainterPath:
    path = QPainterPath()
    path.addPolygon(poly)
    path.closeSubpath()
    return path


def _fill_face(
    p: QPainter,
    poly: QPolygonF,
    variants: tuple[str, ...],
    seed: int,
    cell: float,
    *,
    top: float = 1.08,
    bottom: float = 0.90,
) -> None:
    """铺底色渐变，再叠一层像素颗粒。

    颗粒是画在裁剪区里的小方块，颜色从同一族的四个色阶里抽，
    这样近看有纹理、远看还是同一块面 —— MC 的 16×16 贴图差不多就是这个观感。
    """
    path = _path(poly)
    rect = path.boundingRect()

    grad = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
    base = QColor(variants[0])
    grad.setColorAt(0.0, _shade(base, top))
    grad.setColorAt(1.0, _shade(base, bottom))
    p.fillPath(path, QBrush(grad))

    # 4 px 以下再叠颗粒就糊成一团了，直接跳过
    if cell < 1.4:
        return

    p.save()
    p.setClipPath(path)
    rnd = random.Random(seed)
    gx = math.floor(rect.left() / cell) * cell
    while gx < rect.right():
        gy = math.floor(rect.top() / cell) * cell
        while gy < rect.bottom():
            speck = QColor(rnd.choice(variants))
            speck.setAlpha(rnd.randint(45, 125))
            p.fillRect(QRectF(gx, gy, cell + 0.3, cell + 0.3), speck)
            gy += cell
        gx += cell
    p.restore()


def _draw_grass_edge(
    p: QPainter,
    face: QPainterPath,
    ax: float,
    ay: float,
    bx: float,
    by: float,
    variants: tuple[str, ...],
    seed: int,
    depth: float,
    cell: float,
) -> None:
    """沿着侧面顶边往下挂一层草皮，底边是锯齿状的。

    逐列画矩形，每列高度按像素档位随机 —— 看上去像草皮边缘参差不齐地垂下来，
    而不是一条刀切似的直线。
    """
    p.save()
    p.setClipPath(face)
    rnd = random.Random(seed)
    steps = max(3, round(abs(bx - ax) / max(cell, 1.0)))
    for i in range(steps):
        x0 = ax + (bx - ax) * i / steps
        x1 = ax + (bx - ax) * (i + 1) / steps
        t = (i + 0.5) / steps
        y = ay + (by - ay) * t
        hang = depth * rnd.choice((0.70, 0.88, 1.0, 1.02, 1.18))
        pen = QColor(rnd.choice(variants))
        p.fillRect(QRectF(x0, y - depth * 0.03, x1 - x0 + 0.4, hang + depth * 0.03), pen)
    p.restore()


def draw_grass_block(p: QPainter, size: float, ox: float = 0.0, oy: float = 0.0) -> None:
    """在 (ox, oy) 为左上角的 size×size 方框里画一颗草方块。"""
    s = float(size)
    cx = ox + s * 0.5

    half_w = s * 0.372          # 六边形左右半宽
    dv = half_w / UINT          # 顶面菱形的半高
    side_h = s * 0.352          # 侧面高度
    y0 = oy + s * 0.082         # 顶端顶点

    top_pt = QPointF(cx, y0)
    right_pt = QPointF(cx + half_w, y0 + dv)
    bottom_pt = QPointF(cx, y0 + 2 * dv)
    left_pt = QPointF(cx - half_w, y0 + dv)
    fall = QPointF(0.0, side_h)

    top_face = QPolygonF([top_pt, right_pt, bottom_pt, left_pt])
    right_face = QPolygonF([right_pt, bottom_pt, bottom_pt + fall, right_pt + fall])
    left_face = QPolygonF([left_pt, bottom_pt, bottom_pt + fall, left_pt + fall])

    cell = s / 19.0             # 近似 MC 的 16×16 贴图颗粒
    base_y = y0 + 2 * dv + side_h

    # ---- 落地阴影：两层椭圆，外淡内深，假装有一点柔化
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(0, 0, 0, 38))
    p.drawEllipse(QRectF(cx - half_w * 1.02, base_y - s * 0.018, half_w * 2.04, s * 0.062))
    p.setBrush(QColor(0, 0, 0, 46))
    p.drawEllipse(QRectF(cx - half_w * 0.80, base_y - s * 0.010, half_w * 1.60, s * 0.044))

    # ---- 三个面：先两侧，最后顶（顶面压住接缝）
    _fill_face(p, left_face, LEFT_VARIANTS, seed=17, cell=cell, top=1.02, bottom=0.86)
    _draw_grass_edge(
        p, _path(left_face),
        left_pt.x(), left_pt.y(), bottom_pt.x(), bottom_pt.y(),
        GRASS_LEFT, seed=23, depth=side_h * 0.30, cell=cell,
    )
    _fill_face(p, right_face, RIGHT_VARIANTS, seed=31, cell=cell, top=1.06, bottom=0.90)
    _draw_grass_edge(
        p, _path(right_face),
        bottom_pt.x(), bottom_pt.y(), right_pt.x(), right_pt.y(),
        GRASS_RIGHT, seed=41, depth=side_h * 0.30, cell=cell,
    )
    _fill_face(p, top_face, TOP_VARIANTS, seed=7, cell=cell, top=1.10, bottom=0.94)

    # ---- 轮廓：只描外沿和三条可见棱，给方块一点硬边
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(OUTLINE, max(0.7, s * 0.0055)))
    p.drawPolygon(top_face)
    p.drawPolygon(right_face)
    p.drawPolygon(left_face)

    # ---- 顶面左上棱的高光，让它看起来是"被光照着"的
    p.setPen(QPen(QColor(255, 255, 255, 78), max(0.6, s * 0.006)))
    p.drawLine(top_pt, left_pt)


def render_image(size: int) -> QImage:
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    draw_grass_block(p, float(size))
    p.end()
    return img


def build_app_icon() -> QIcon:
    """窗口 / 任务栏图标：一次给足各档尺寸，让系统自己挑。"""
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(QPixmap.fromImage(render_image(s)))
    return icon
