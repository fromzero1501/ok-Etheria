"""三页共用的小控件：图标徽章、指标卡、任务磁贴、进度环块。"""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ok.ui.qt.kit import ProgressRing, icon, theme

from src.ui import bd_theme
from src.ui.bd_widgets import Card, Text

BADGE_SIZE = 30
CHECK_SIZE = 22


def _pixmap(name: str, size: int, color=None):
    return icon(name, color or theme.accent()).pixmap(QSize(size, size))


class IconBadge(QLabel):
    """浅色圆角底 + 强调色图标。"""

    def __init__(self, name: str, parent=None, size: int = BADGE_SIZE):
        super().__init__(parent)
        self._name = name
        self._icon_size = int(size * 0.55)
        self.setObjectName('icon_badge')
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        theme.changed.connect(self._refresh)
        self._refresh()

    def _refresh(self, *_args):
        self.setPixmap(_pixmap(self._name, self._icon_size))


class RingBlock(QWidget):
    """进度环，中间叠一行文字。"""

    def __init__(self, size: int = 96, text: str = '', parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.ring = ProgressRing(size, parent=self)
        self.label = QLabel(text, self)
        self.label.setObjectName('ring_value')
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(self.ring, 0, 0)
        grid.addWidget(self.label, 0, 0)

    def set_value(self, percent) -> None:
        self.ring.set_value(percent)

    def set_text(self, text: str) -> None:
        self.label.setText(text)


class MetricCard(Card):
    """标题 + 大数字 + 补充说明，可选一条细进度条。"""

    def __init__(self, title: str, icon_name: str, parent=None):
        super().__init__(parent, margins=(18, 15, 18, 18), spacing=8)
        self.setObjectName('metric_card')
        layout = self.layout_box()

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.badge = IconBadge(icon_name, self, 24)
        head.addWidget(self.badge)
        head.addWidget(Text(title, role='muted'))
        head.addStretch(1)
        layout.addLayout(head)

        self.value_label = Text('—', role='big')
        layout.addWidget(self.value_label)

        self.meter = QProgressBar(self)
        self.meter.setObjectName('meter')
        self.meter.setTextVisible(False)
        self.meter.setRange(0, 100)
        self.meter.setValue(0)
        self.meter.setVisible(False)
        layout.addWidget(self.meter)

        self.sub_label = Text('', role='muted')
        layout.addWidget(self.sub_label)

    def set_content(self, value: str, sub: str = '', ratio=None) -> None:
        self.value_label.setText(value)
        self.sub_label.setText(sub)
        if ratio is None:
            self.meter.setVisible(False)
        else:
            self.meter.setVisible(True)
            self.meter.setValue(int(max(0.0, min(1.0, ratio)) * 100))


_TILE_ICONS = (
    ('超异象', 'bolt'), ('副本挑战', 'gamepad'),
    ('竞技', 'users'),
    ('协会', 'tasks'),
    ('小恰', 'grid'),
    ('拼图', 'grid'),
    ('采样', 'camera'),
)


def _tile_icon(task) -> str:
    """按任务名挑图标。没有 ``ui_icon`` 时按关键词回落，别再全用同一个。"""
    name = getattr(task, 'name', '') or ''
    for keyword, icon in _TILE_ICONS:
        if keyword in name:
            return icon
    return getattr(task, 'ui_icon', None) or 'tasks'


class CheckMark(QWidget):
    """勾选标记：圆角方形方块，勾中时填主色、里面画一个白色细勾。

    之前用 ``QLabel('✓')`` 有两个问题：字符字形不受控（勾太粗、位置偏高），
    而且给它写内联样式会整条覆盖 ``#tile_check`` 的圆角，方块就退回成直角。
    改成自绘后形状、线宽、颜色都按令牌走。
    """

    RADIUS = 7.0
    EDGE = 1.4

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(CHECK_SIZE, CHECK_SIZE)
        self._checked = False

    def setChecked(self, checked: bool) -> None:  # noqa: N802 - Qt 命名
        checked = bool(checked)
        if checked != self._checked:
            self._checked = checked
            self.update()

    def isChecked(self) -> bool:  # noqa: N802 - Qt 命名
        return self._checked

    def _edge_color(self) -> QColor:
        return QColor('#C9C6D6')

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 接口
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        size = float(CHECK_SIZE)
        half = self.EDGE / 2.0
        rect = QRectF(half, half, size - self.EDGE, size - self.EDGE)
        if self._checked:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(theme.accent())
            painter.drawRoundedRect(rect, self.RADIUS, self.RADIUS)
            pen = QPen(QColor('#FFFFFF'), 1.9)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            path = QPainterPath()
            path.moveTo(size * 0.29, size * 0.53)
            path.lineTo(size * 0.44, size * 0.67)
            path.lineTo(size * 0.72, size * 0.35)
            painter.drawPath(path)
        else:
            painter.setPen(QPen(self._edge_color(), self.EDGE))
            painter.setBrush(QColor('#FFFFFF'))
            painter.drawRoundedRect(rect, self.RADIUS, self.RADIUS)


class DoneTick(QWidget):
    """「已完成」标记：绿色圆环里一个勾。

    参照实现用的不是裸勾，而是一圈细环里面嵌个勾（外面那一圈是它和
    「运行中」的区别）。kit 里只有裸勾图标，这里按令牌自绘，环宽、勾形
    都能跟着主题走。
    """

    def __init__(self, parent=None, size: int = 15):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 接口
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        green = bd_theme.color('ok')
        width, height = float(self.width()), float(self.height())

        ring = QPen(green, 1.3)
        ring.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(ring)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        inset = 1.1
        painter.drawEllipse(QRectF(inset, inset,
                                   width - inset * 2, height - inset * 2))

        check = QPen(green, 1.5)
        check.setCapStyle(Qt.PenCapStyle.RoundCap)
        check.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(check)
        path = QPainterPath()
        path.moveTo(width * 0.30, height * 0.52)
        path.lineTo(width * 0.45, height * 0.67)
        path.lineTo(width * 0.72, height * 0.35)
        painter.drawPath(path)


class StatusMark(QWidget):
    """报表行首的状态圈：细环里一个勾 / 叹号 / 短横。

    和 ``DoneTick`` 是同一套画法，只是颜色与内芯跟着状态走——完成绿环带勾、
    失败红环带叹号、跳过灰环一条短横。参照实现的报表行首就是这个形状。
    """

    def __init__(self, parent=None, size: int = 17, tone: str = 'ok',
                 kind: str = 'check'):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._colour = bd_theme.color(tone)
        self._kind = kind if kind in ('check', 'alert', 'dash') else 'dash'

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 接口
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        colour = self._colour
        width, height = float(self.width()), float(self.height())

        ring = QPen(colour, 1.3)
        ring.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(ring)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        inset = 1.0
        painter.drawEllipse(QRectF(inset, inset, width - inset * 2, height - inset * 2))

        pen = QPen(colour, 1.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        if self._kind == 'check':
            path = QPainterPath()
            path.moveTo(width * 0.31, height * 0.52)
            path.lineTo(width * 0.45, height * 0.66)
            path.lineTo(width * 0.71, height * 0.37)
            painter.drawPath(path)
        elif self._kind == 'alert':
            painter.drawLine(QPointF(width * 0.5, height * 0.30),
                             QPointF(width * 0.5, height * 0.56))
            painter.setBrush(colour)
            painter.drawEllipse(QPointF(width * 0.5, height * 0.70), 1.0, 1.0)
        else:
            painter.drawLine(QPointF(width * 0.33, height * 0.5),
                             QPointF(width * 0.67, height * 0.5))


class TaskTile(Card):
    """任务卡：左上图标、右上勾选圈、底部名称与状态。

    参照实现里「今日任务」是一格一格的卡片墙，点整张卡切换是否参与本次运行；
    勾中的卡勾选圈填紫、右下角状态变「已加入」。
    """

    clicked = Signal()

    def __init__(self, task, parent=None):
        super().__init__(parent, margins=(20, 16, 20, 16), spacing=6)
        self.task = task
        self.setObjectName('task_tile')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(124, 100)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setProperty('state', 'off')

        layout = self.layout_box()

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(6)
        self.badge = IconBadge(_tile_icon(task), self, 28)
        head.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        head.addStretch(1)
        self.check = CheckMark(self)
        head.addWidget(self.check, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(head)

        layout.addStretch(1)
        self.name_label = Text(task.name, role='h3', elide=True)
        self.state_label = Text('', role='muted', elide=True)
        layout.addWidget(self.name_label)
        layout.addWidget(self.state_label)

        # 今天跑完的任务：参照实现里那一行是「绿色圆环勾 + 绿色完成时刻」，
        # 比「今天已完成 · 23:02」短，也更容易一眼扫出哪些还没跑。
        self.done_row = QWidget(self)
        self.done_row.setObjectName('tile_done_row')
        done_layout = QHBoxLayout(self.done_row)
        done_layout.setContentsMargins(0, 0, 0, 0)
        done_layout.setSpacing(4)
        self.done_tick = DoneTick(self.done_row, 12)
        self.done_time = Text('', role='done_time', elide=True)
        self.done_time.setObjectName('tile_done_time')
        # 页面上挂了自己的样式表（style.install_extra），按 Qt 的规则它会压过
        # app 层那份，bd_theme 的 role 规则在页面子树里整层失效——实测这个时刻
        # 在真机上是墨色。所以颜色直接写在控件自己身上，不走 role。
        self.done_time.setStyleSheet(
            f'color: {bd_theme.tokens()["ok"]}; font-size: 14px; font-weight: 500;')
        done_layout.addWidget(self.done_tick, 0, Qt.AlignmentFlag.AlignVCenter)
        done_layout.addWidget(self.done_time, 1)
        self.done_row.setVisible(False)
        layout.addWidget(self.done_row)

    def set_done(self, clock: str = '', note: str = '') -> None:
        """已经跑完时显示对号与完成时刻；``clock`` 为空就退回状态文字。"""
        done = bool(clock)
        self.done_row.setVisible(done)
        self.state_label.setVisible(not done)
        if not done:
            return
        self.done_time.set_text(clock)
        self.done_row.setToolTip(f'今天已完成 · {clock}' + (f'\n{note}' if note else ''))

    def set_state(self, state: str, text: str) -> None:
        from ok.ui.qt.kit.theme import set_style_property
        set_style_property(self, 'state', state)
        self.state_label.set_text(text)
        self.check.setChecked(state in ('on', 'running'))
        # 勾中不额外给底色，避免卡片上多出一圈高亮；只有真正运行中的那一张
        # 用淡紫底提示。
        if state == 'running':
            tint = QColor(theme.accent())
            tint.setAlpha(38)
            self.set_fill(tint)
        else:
            self.set_fill(None)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # 任务名可能很长（例如「界面采样(截图+点击/拖拽记录)」），卡片只有
        # 一百多像素宽，必须按当前宽度省略，否则会被硬裁成半截字。
        self.name_label.set_text(self.task.name)
        self.name_label.setToolTip(self.task.name)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


def muted(color_name: str = 'text_tertiary') -> QColor:
    return theme.color(color_name)
