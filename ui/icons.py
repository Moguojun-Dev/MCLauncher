"""界面图标：用 QPainter 画的一组简约线性图标。

不用 emoji / Unicode 符号凑数 —— 那些在不同字体下渲染不一致，
一眼看上去也像随手敲的占位符。这里统一走 24×24 网格、1.7px 线宽，
颜色跟随主题文字色，选中态由按钮整体高亮负责，图标本身保持中性。
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPen, QPixmap

GRID = 24.0
WIDTH = 1.7


def _stroke(p: QPainter, color: QColor) -> None:
    p.setPen(QPen(color, WIDTH, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)


def _icon(draw) -> QIcon:
    """每种尺寸单独渲染，保证高分屏下线条锐利。"""
    icon = QIcon()
    for s in (20, 24, 32, 48):
        img = QImage(s, s, QImage.Format.Format_ARGB32)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.scale(s / GRID, s / GRID)
        _stroke(p, QColor("#9AA6AE"))
        draw(p)
        p.end()
        icon.addPixmap(QPixmap.fromImage(img))
    return icon


def _home(p: QPainter) -> None:
    """首页：屋顶 + 房身 + 门。"""
    p.drawLine(QPointF(3.5, 11.5), QPointF(12, 4.0))
    p.drawLine(QPointF(12, 4.0), QPointF(20.5, 11.5))
    p.drawLine(QPointF(6.0, 10.5), QPointF(6.0, 19.5))
    p.drawLine(QPointF(6.0, 19.5), QPointF(18.0, 19.5))
    p.drawLine(QPointF(18.0, 19.5), QPointF(18.0, 10.5))
    p.drawLine(QPointF(10.5, 19.5), QPointF(10.5, 14.5))
    p.drawLine(QPointF(10.5, 14.5), QPointF(13.5, 14.5))
    p.drawLine(QPointF(13.5, 14.5), QPointF(13.5, 19.5))


def _versions(p: QPainter) -> None:
    """版本管理：三条带项目符号的列表线。"""
    for y in (6.5, 12.0, 17.5):
        p.drawEllipse(QPointF(4.5, y), 1.1, 1.1)
        p.drawLine(QPointF(8, y), QPointF(19, y))


def _worlds(p: QPainter) -> None:
    """存档管理：文件夹轮廓。"""
    p.drawRoundedRect(QRectF(3, 6, 18, 13), 2, 2)
    p.drawLine(QPointF(3, 10), QPointF(21, 10))
    p.drawLine(QPointF(9, 6), QPointF(10.5, 3.5))
    p.drawLine(QPointF(10.5, 3.5), QPointF(15, 3.5))
    p.drawLine(QPointF(15, 3.5), QPointF(16.5, 6))


def _downloads(p: QPainter) -> None:
    """下载中心：托盘 + 落下的箭头。"""
    p.drawLine(QPointF(4, 17), QPointF(4, 19))
    p.drawLine(QPointF(4, 19), QPointF(20, 19))
    p.drawLine(QPointF(20, 19), QPointF(20, 17))
    p.drawLine(QPointF(12, 3), QPointF(12, 14))
    p.drawLine(QPointF(8, 10), QPointF(12, 14))
    p.drawLine(QPointF(16, 10), QPointF(12, 14))


def _accounts(p: QPainter) -> None:
    """账户管理：头像 + 肩部轮廓。"""
    p.drawEllipse(QPointF(12, 8), 3.4, 3.4)
    p.drawArc(QRectF(5, 13, 14, 10), 0, -180 * 16)


def _settings(p: QPainter) -> None:
    """设置：齿轮（外圆 + 内圆 + 8 根辐条）。"""
    cx = cy = 12.0
    r_in, r_out = 6.0, 8.6
    p.drawEllipse(QPointF(cx, cy), r_in, r_in)
    p.drawEllipse(QPointF(cx, cy), r_out, r_out)
    for i in range(8):
        ang = math.pi * 2 * i / 8
        p.drawLine(
            QPointF(cx + r_in * math.cos(ang), cy + r_in * math.sin(ang)),
            QPointF(cx + (r_out + 1.4) * math.cos(ang), cy + (r_out + 1.4) * math.sin(ang)),
        )


NAV_ICONS = (_home, _versions, _worlds, _downloads, _accounts, _settings)


def navigation_icons() -> list[QIcon]:
    return [_icon(draw) for draw in NAV_ICONS]
