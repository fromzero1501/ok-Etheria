"""参照 YES-BD2 的基础控件：``Card`` / ``Text`` / 布局助手 / 属性驱动的重绘。

来源 ``YES-BD2-main/src/ui/shell/widgets.py``，只取**样式相关**的骨架：

* ``repolish`` / ``set_prop`` —— 用 widget 属性 (property) 驱动 QSS，改完重新
  polish，页面里就不需要写 ``setStyleSheet``；
* ``Card`` —— 卡片**自己画**：先叠 8 层渐扩圆角矩形当投影，再画本体。Qt 的
  QSS 不能给单个控件加阴影，所以原项目用 ``QPainter`` 逐层叠，本项目照搬；
* ``SHADOW_MARGINS`` —— 卡片四周留给投影的空隙（上 3 下 10 左右 6），布局间距
  小于它投影就会被裁；
* ``card_picture`` —— 按 (尺寸, 圆角, 描边色, 是否投影) 缓存成 QPixmap，重绘
  时不重复算，预算 64MB；
* ``Text`` —— 带 ``role`` 属性的 QLabel，支持自动省略号；
* ``vbox`` / ``hbox`` —— 建布局的一行助手。

没搬的部分：``motion``（动画）、``ui_text``（繁简转换）、任务/商店/地图等业务类。
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from src.ui import bd_theme as theme

# 卡片四周的投影空隙：投影从本体边缘再向外扩几像素。
# 控件四周留给投影的留白（左、上、右、下）。原版是 (6,3,6,10)，投影环太窄、
# 叠出来的影几乎看不见；这里加宽到左右各 10、上 6、下 16，让 8 层渐扩有地方铺。
SHADOW_MARGINS = (6, 0, 6, 8)

_PICTURES: dict = {}
_PICTURE_BYTES = 0
_PICTURE_BUDGET = 64 * 1024 * 1024


def repolish(widget: QWidget) -> None:
    """改过属性或主题后，让 Qt 重新算一遍样式。"""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def set_prop(widget: QWidget, name: str, value) -> None:
    """设一个供 QSS 选择器用的属性；值没变就不重绘。"""
    if widget.property(name) == value:
        return
    widget.setProperty(name, value)
    repolish(widget)


def card_body(whole: QRect) -> QRect:
    """从整块矩形里去掉投影空隙，得到卡片本体。"""
    left, top, right, bottom = SHADOW_MARGINS
    return whole.adjusted(left, top, -right, -bottom)


def vbox(widget: QWidget, margins=0, spacing: int = 0) -> QVBoxLayout:
    box = QVBoxLayout(widget)
    if isinstance(margins, int):
        margins = (margins, margins, margins, margins)
    box.setContentsMargins(*margins)
    box.setSpacing(spacing)
    return box


def hbox(widget: QWidget, margins=0, spacing: int = 0) -> QHBoxLayout:
    box = QHBoxLayout(widget)
    if isinstance(margins, int):
        margins = (margins, margins, margins, margins)
    box.setContentsMargins(*margins)
    box.setSpacing(spacing)
    return box


def card_picture(size: QSize, ratio: float, edge: QColor | None = None,
                 shadow: bool = True) -> QPixmap | None:
    """把一张卡片（投影 + 本体）画进 QPixmap，按参数缓存。"""
    global _PICTURE_BYTES
    if size.width() <= 0 or size.height() <= 0:
        return None
    key = (size.width(), size.height(), round(float(ratio), 2),
           edge.name() if edge is not None else "", shadow)
    cached = _PICTURES.get(key)
    if cached is not None:
        return cached

    picture = QPixmap(size)
    picture.fill(Qt.GlobalColor.transparent)
    painter = QPainter(picture)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    whole = QRect(0, 0, size.width(), size.height())
    body = card_body(whole)
    if body.width() <= 0 or body.height() <= 0:
        painter.end()
        return None

    if shadow:
        # 由外向内叠 8 层：越外层越大越淡，越内层越贴近本体越实。
        layers = 8
        base = theme.color("shadow")
        for index in range(layers):
            # 越贴本体越实、越外越淡：真实的接触阴影是紧边最深，而不是一整团均匀晕。
            fade = (1.0 - index / layers) ** 2
            grow = 0.6 + index * 0.85
            colour = QColor(base)
            colour.setAlphaF(min(1.0, theme.shape("shadow") * 0.46 * fade))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colour)
            rect = QRectF(body).adjusted(-grow, 0.0, grow, grow + 1.5)
            painter.drawRoundedRect(rect, ratio + grow * 0.5, ratio + grow * 0.5)

    painter.setBrush(QColor(theme.tokens()["card"]))
    if edge is not None:
        pen = painter.pen()
        pen.setColor(edge)
        pen.setWidthF(1.0)
        painter.setPen(pen)
    else:
        painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(QRectF(body).adjusted(0.5, 0.5, -0.5, -0.5), ratio, ratio)
    painter.end()

    used = picture.width() * picture.height() * 4
    if _PICTURE_BYTES + used <= _PICTURE_BUDGET:
        _PICTURES[key] = picture
        _PICTURE_BYTES += used
    return picture


class Card(QFrame):
    """浮起的卡片：自己画投影与圆角，内容放进 ``Card.body()``。

    投影走 ``card_picture()`` 预渲染的 8 层渐扩圆角图，而不是
    ``QGraphicsDropShadowEffect``：后者画在 QWidget 上时被限制在控件自身 rect 内，
    本体一铺满就一点影都露不出来（实测左右两侧完全没有渐变）。
    """

    def __init__(self, parent: QWidget | None = None, *, ratio: float | None = None,
                 shadow: bool = True, edge: QColor | None = None,
                 fill: QColor | None = None,
                 margins=None,
                 spacing: int = 8):
        super().__init__(parent)
        self.setProperty("card", True)
        # 本体由 paintEvent 自绘（圆角 + 投影），控件自身绝不能有底色：
        # 页面级主题样式表里有 QFrame 背景规则，一旦命中就会在圆角外侧露出一圈白边。
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet('QFrame[card="true"] { background: transparent; border: 0; }')
        self._ratio = theme.radius() if ratio is None else ratio
        self._shadow = shadow
        self._edge = edge
        self._fill = fill
        if margins is None:
            margins = (SHADOW_MARGINS[0] + 12, SHADOW_MARGINS[1] + 10,
                       SHADOW_MARGINS[2] + 12, SHADOW_MARGINS[3] + 10)
        self._box = vbox(self, margins, spacing)

    def body(self) -> QRect:
        return card_body(self.rect())

    def layout_box(self) -> QVBoxLayout:
        return self._box

    def set_fill(self, colour: QColor | None) -> None:
        """改卡片本体填充色（选中态、告警态用）；None 回到主题白。"""
        self._fill = colour
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 接口
        body = self.body()
        if body.width() <= 0 or body.height() <= 0:
            return
        picture = card_picture(self.size(), self._ratio, self._edge, self._shadow)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if picture is not None:
            painter.drawPixmap(0, 0, picture)
        if self._fill is not None:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._fill)
            painter.drawRoundedRect(QRectF(body).adjusted(0.5, 0.5, -0.5, -0.5),
                                    self._ratio, self._ratio)
        painter.end()


class Text(QLabel):
    """带 ``role`` 属性与自动省略号的文本块。

    ``role`` 取 ``h1 / h2 / h3 / sub / muted / eyebrow / big / huge / ok / bad /
    warn / pill / tag / guide`` 等，样式在 ``bd_theme.style_sheet()`` 里。
    """

    def __init__(self, text: str = "", parent: QWidget | None = None, *,
                 role: str = "", wrap: bool = False, elide: bool = False,
                 tone: str = ""):
        super().__init__(text, parent)
        self._full = text
        self._elide = elide
        if role:
            self.setProperty("role", role)
        if tone:
            self.setProperty("tone", tone)
        self.setWordWrap(wrap)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        if not wrap:
            self.setSizePolicy(self.sizePolicy().horizontalPolicy(),
                               self.sizePolicy().verticalPolicy())

    def set_role(self, role: str) -> None:
        set_prop(self, "role", role)

    def set_tone(self, tone: str) -> None:
        set_prop(self, "tone", tone)

    def set_text(self, text: str) -> None:
        self._full = text
        if not self._elide:
            self.setText(text)
            return
        self._apply_elide()

    def _apply_elide(self) -> None:
        width = max(24, self.width() - 2)
        self.setText(self.fontMetrics().elidedText(
            self._full, Qt.TextElideMode.ElideRight, width))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt 接口
        super().resizeEvent(event)
        if self._elide:
            self._apply_elide()


def apply_theme(root: QWidget) -> None:
    """换主题后把整棵树的属性样式重算一遍。"""
    for widget in [root, *root.findChildren(QWidget)]:
        repolish(widget)
