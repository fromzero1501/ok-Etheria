"""任务设定：左边选任务，右边直接改它的参数。

参照 YES-BD2 的任务设定页布局：
* 左侧每行 = 图标 + 名称 + （今天完成过就）绿勾与完成时刻；
* 右侧是**一整张**卡：名称与「单独跑一次」在顶部，下面是今天的完成情况
  （完成时刻 / 上次用时 / 最近 7 天），再下面才是「加入一键完成日常」开关，
  最后才是这个脚本自己的设定，底部是「恢复默认」与「改了马上生效」。

参数表和原生任务页是同一份 config，改完立即写回；参数的说明收进控件左侧那个
ⓘ 的悬浮提示里，不再单独占一行（标题已经说清的参数不挂 ⓘ）。
「加入一键完成日常」不是任务参数，它存在 ``configs/ui_prefs.json``，
首页「一键开始」按它挑任务（见 ``src/ui/prefs.py``）。
"""

from datetime import date, datetime, timedelta
import logging

from PySide6.QtCore import QMimeData, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ok import og
from ok.ui.qt.kit import Button, Label, Pill, Switch
from ok.ui.qt.kit.cards import Card as KitCard
from ok.ui.qt.kit.icons import icon as kit_icon
from ok.ui.qt.kit.popover import Popover
from ok.ui.qt.tasks.config_editors import config_editor
from ok.ui.qt.tasks.tasks_page import start_task, stop_task, task_active

from src.tasks import run_log
from src.ui import bd_theme, one_key, prefs
from src.ui.bd_widgets import Card, Text
from src.ui.page import EtheriaPage
from src.ui.widgets import DoneTick, IconBadge

logger = logging.getLogger(__name__)

LIST_WIDTH = 244
ROW_HEIGHT = 38
TASK_MIME = 'application/x-ethereia-task'      # 行拖动时带的任务名
TASK_ICONS = (('超异象', 'gamepad'), ('副本挑战', 'gamepad'), ('竞技', 'users'),
              ('小恰', 'grid'), ('纪行', 'calendar'), ('拼图', 'grid'), ('采样', 'camera'))
WEEK_DAYS = 7

# 参数不在这页的任务：设定区只放一个跳转按钮（对齐 YES-BD2 的「打开跑图页」）
PAGE_LINKS = {
    '副本挑战': ('设定在「副本挑战」页',
                 '跑哪些副本、每个打几次、起始/指定 boss 和难度都在那一页设定。',
                 '打开副本挑战页'),
}

# 参数名里带这些词的，标题本身已经说清楚了，不再挂说明
PLAIN_WORDS = ('名称', '超时', '页签', '难度', '角色', '属性', '账号', '密码')


def _executor():
    return getattr(og, 'executor', None)


def _tasks():
    executor = _executor()
    tasks = list(getattr(executor, 'onetime_tasks', None) or [])
    return [task for task in tasks if getattr(task, 'visible', True)]


def _task_icon(task) -> str:
    name = getattr(task, 'name', '') or ''
    for keyword, icon_name in TASK_ICONS:
        if keyword in name:
            return icon_name
    return 'tasks'


def _names(task_name):
    """这个任务在运行记录里可能出现的所有名字（改名前的旧名也算）。"""
    return prefs.history_names(task_name)


def _today_entry(task_name):
    """今天完成过就返回那条记录（只有 DONE 才算完成）。"""
    entry = run_log.latest_any(_names(task_name))
    if entry and entry.get('status') == run_log.DONE and run_log.is_today(entry.get('end')):
        return entry
    return None


def _last_spent(task_name):
    entry = run_log.latest_any(_names(task_name))
    if not entry:
        return None
    seconds = entry.get('seconds')
    return seconds if isinstance(seconds, (int, float)) and seconds > 0 else None


def _recent_days(task_name):
    """最近 7 天（左起 6 天前，最后一个是今天）每天是否完成过。"""
    names = set(_names(task_name))
    today = date.today()
    days = [today - timedelta(days=offset) for offset in range(WEEK_DAYS - 1, -1, -1)]
    done = {day: False for day in days}
    for entry in run_log.entries(WEEK_DAYS - 1):
        if entry.get('task') not in names or entry.get('status') != run_log.DONE:
            continue
        when = entry.get('end')
        if not when:
            continue
        try:
            day = datetime.fromtimestamp(when).date()
        except (OSError, ValueError, OverflowError):
            continue
        if day in done:
            done[day] = True
    return [done[day] for day in days], days


# --- 自绘零件 --------------------------------------------------------------------


class Insets(QFrame):
    """浅灰底的圆角块（完成情况条），不投影、不叠 Card 的阴影。"""

    def __init__(self, parent=None, radius=12):
        super().__init__(parent)
        self._radius = radius
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)

    def paintEvent(self, event):  # noqa: N802 - Qt 接口
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bd_theme.color('inset'))
        rect = self.rect().adjusted(0, 0, -1, -1)
        painter.drawRoundedRect(rect, self._radius, self._radius)
        painter.end()


class HairLine(QFrame):
    """1px 分隔线。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(1)

    def paintEvent(self, event):  # noqa: N802 - Qt 接口
        painter = QPainter(self)
        painter.fillRect(self.rect(), bd_theme.color('line'))
        painter.end()


class WeekDots(QWidget):
    """最近 7 天的圆点：完成过就涂主题绿。"""

    def __init__(self, parent=None, dot=9, gap=5):
        super().__init__(parent)
        self._dot = dot
        self._gap = gap
        self._days = [False] * WEEK_DAYS
        self._dates = []
        self.setFixedSize(WEEK_DAYS * dot + (WEEK_DAYS - 1) * gap, dot)
        self.setToolTip('最近 7 天（左起 6 天前，最右是今天）')

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt 接口
        return QSize(self.width(), self._dot)

    def set_days(self, days, dates=None):
        self._days = list(days)
        self._dates = list(dates or [])
        self.update()
        if self._dates:
            marks = []
            for day, done in zip(self._dates, self._days):
                marks.append(f'{day:%m-%d}{"✓" if done else "—"}')
            self.setToolTip('最近 7 天：' + '  '.join(marks))

    def paintEvent(self, event):  # noqa: N802 - Qt 接口
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        on = bd_theme.color('ok')
        off = bd_theme.color('line2')
        radius = self._dot / 2
        for index, done in enumerate(self._days[:WEEK_DAYS]):
            x = index * (self._dot + self._gap)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(on if done else off)
            painter.drawEllipse(QRectF(x, 0, self._dot, self._dot))
        painter.end()


class TaskRow(QWidget):
    """左侧任务行：图标 + 名称 + 右侧状态；点一下选中。

    右侧只有三种样子（对齐 YES-BD2）：
    * 今天跑完了 → 绿勾 + 完成时刻；
    * 加入了一键但今天还没跑 → 「未完成」；
    * 没加入一键 → 「不跑」（历史上有过记录时仍显示勾与时刻）。
    """

    clicked = Signal(object)

    def __init__(self, task, parent=None):
        super().__init__(parent)
        self.task = task
        self._selected = False
        self._hover = False
        self._joined = None
        self._status = None
        self._press = None
        self._dragging = False
        self.setFixedHeight(ROW_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 0, 10, 0)
        row.setSpacing(8)
        row.addWidget(IconBadge(_task_icon(task), self, 22), 0)
        self.name = Label(task.name, 'strong', self)
        row.addWidget(self.name, 1)

        self.done = QWidget(self)
        done_row = QHBoxLayout(self.done)
        done_row.setContentsMargins(0, 0, 0, 0)
        done_row.setSpacing(6)
        self.tick = DoneTick(self.done, 14)
        self.clock = Text('', self.done, role='done_time')
        self.state = Text('', self.done, role='muted')
        done_row.addWidget(self.tick, 0)
        done_row.addWidget(self.clock, 0)
        done_row.addWidget(self.state, 0)
        self.done.setVisible(True)
        row.addWidget(self.done, 0)
        self.set_status('', True)

    def set_status(self, clock='', joined=True):
        """clock 有用就显示勾与时刻，否则按是否加入一键写「未完成 / 不跑」。

        每 1.5 秒会调一次，内容没变就不碰控件，免刷新时列表抖一下。
        """
        if self._status == (clock, joined):
            return
        self._status = (clock, joined)
        when = bool(clock)
        self.tick.setVisible(when)
        self.clock.setVisible(when)
        self.state.setVisible(not when)
        if when:
            self.clock.setText(clock)
        else:
            self.state.setText('未完成' if joined else '不跑')

    def joined(self) -> bool:
        return bool(self._joined)

    def set_joined(self, joined: bool):
        self._joined = joined

    def set_selected(self, value: bool):
        if self._selected != value:
            self._selected = value
            self.update()

    def enterEvent(self, event):  # noqa: N802 - Qt 接口
        self._hover = True
        self.update()

    def leaveEvent(self, event):  # noqa: N802 - Qt 接口
        self._hover = False
        self.update()

    def mousePressEvent(self, event):  # noqa: N802 - Qt 接口
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
            self._dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt 接口
        """在一键运行里的行可以拖着换位；没加入一键的行不动。"""
        if self._press is None or not self.joined():
            return
        spot = event.position().toPoint()
        if (spot - self._press).manhattanLength() < QApplication.startDragDistance():
            return
        hotspot = self._press
        self._press = None
        self._dragging = True
        drag = QDrag(self)
        payload = QMimeData()
        payload.setData(TASK_MIME, self.task.name.encode('utf-8'))
        drag.setMimeData(payload)
        drag.setPixmap(self._ghost())            # 拖着走的那张半透明卡片
        drag.setHotSpot(hotspot)                 # 光标落在卡片的按下点
        self._set_faded(True)                    # 原位变淡，看得出它离开这一格
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            self._set_faded(False)
            self._dragging = False

    def _ghost(self) -> QPixmap:
        """拖动时跟着光标走的那张卡片：浅紫圆角底 + 行内容。"""
        card = self.grab()
        ghost = QPixmap(card.size())
        ghost.fill(Qt.GlobalColor.transparent)
        painter = QPainter(ghost)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bd_theme.color('row_on'))
        painter.drawRoundedRect(QRectF(0, 0, card.width(), card.height()), 10, 10)
        painter.setOpacity(0.95)
        painter.drawPixmap(0, 0, card)
        painter.end()
        return ghost

    def _set_faded(self, value: bool):
        if value:
            effect = QGraphicsOpacityEffect(self)
            effect.setOpacity(0.3)
            self.setGraphicsEffect(effect)
        else:
            self.setGraphicsEffect(None)

    def mouseReleaseEvent(self, event):  # noqa: N802 - Qt 接口
        if event.button() == Qt.MouseButton.LeftButton:
            pressed = self._press is not None
            self._press = None
            if pressed and not self._dragging:      # 拖完松手不当成选中
                self.clicked.emit(self.task)

    def paintEvent(self, event):  # noqa: N802 - Qt 接口
        if not (self._selected or self._hover):
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bd_theme.color('row_on' if self._selected else 'line'))
        painter.drawRoundedRect(self.rect().adjusted(0, 1, -1, -1), 10, 10)
        painter.end()


class TodayCell(QWidget):
    """三天列里的第一列：今天的完成时刻，没完成就写「未完成」。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        box.addWidget(Label('今天', 'caption', self))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.tick = DoneTick(self, 14)
        self.clock = Text('', self, role='done_time')
        self.none = Text('未完成', self, role='muted')
        row.addWidget(self.tick, 0)
        row.addWidget(self.clock, 0)
        row.addWidget(self.none, 0)
        row.addStretch(1)
        box.addLayout(row)
        self.set_done('')

    def set_done(self, clock=''):
        done = bool(clock)
        self.tick.setVisible(done)
        self.clock.setVisible(done)
        self.none.setVisible(not done)
        if done:
            self.clock.setText(clock)


class ValueCell(QWidget):
    """一段标题 + 一个值的列（用时 / 7 天次数）。"""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        box.addWidget(Label(title, 'caption', self))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.value = Label('—', 'strong', self)
        row.addWidget(self.value, 0)
        row.addStretch(1)
        box.addLayout(row)

    def set_value(self, text):
        self.value.setText(text)


class WeekCell(QWidget):
    """最近 7 天：七个圆点 + 完成天数。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        box.addWidget(Label('最近 7 天', 'caption', self))
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.dots = WeekDots(self)
        self.count = Text('', self, role='muted')
        row.addWidget(self.dots, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.count, 0)
        row.addStretch(1)
        box.addLayout(row)

    def set_days(self, days, dates):
        self.dots.set_days(days, dates)
        total = sum(1 for day in days if day)
        self.count.setText(f'{total} 次' if total else '没跑过')


def _needs_desc(key: str, text: str) -> bool:
    """这个参数要不要挂说明：标题已经说清的不挂。"""
    if not text:
        return False
    return not any(word in key for word in PLAIN_WORDS)


class DropList(QWidget):
    """装「在一键运行里」那些行的容器：拖动时画插入线，松手报位置。"""

    moved = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self._drop_index = None
        self._drag_name = None

    # --- 拖放 ------------------------------------------------------------------

    def dragEnterEvent(self, event):  # noqa: N802 - Qt 接口
        if event.mimeData().hasFormat(TASK_MIME):
            self._drag_name = bytes(event.mimeData().data(TASK_MIME)).decode('utf-8')
            self._drop_index = self._index_at(event.position().y(), self._drag_name)
            self.update()
            event.acceptProposedAction()

    def dragMoveEvent(self, event):  # noqa: N802 - Qt 接口
        if not event.mimeData().hasFormat(TASK_MIME):
            return
        index = self._index_at(event.position().y(), self._drag_name)
        if index != self._drop_index:
            self._drop_index = index
            self.update()
        event.acceptProposedAction()

    def dragLeaveEvent(self, event):  # noqa: N802 - Qt 接口
        self._clear_guide()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):  # noqa: N802 - Qt 接口
        if not event.mimeData().hasFormat(TASK_MIME):
            return
        name = bytes(event.mimeData().data(TASK_MIME)).decode('utf-8')
        index = self._index_at(event.position().y(), name)
        self._clear_guide()
        self.moved.emit(name, index)
        event.acceptProposedAction()

    def _clear_guide(self):
        if self._drop_index is not None:
            self._drop_index = None
            self.update()
        self._drag_name = None

    def _index_at(self, y, skip_name=None) -> int:
        index = 0
        for row in self._rows():
            if skip_name and row.task.name == skip_name:    # 自己那行不参与计数
                continue
            if y > row.geometry().center().y():
                index += 1
        return index

    def _rows(self):
        rows = [widget for widget in self.findChildren(TaskRow) if not widget.isHidden()]
        return sorted(rows, key=lambda widget: widget.geometry().y())

    def _guide_y(self, index: int) -> int:
        rows = [row for row in self._rows() if row.task.name != self._drag_name]
        if not rows:
            return 0
        if index <= 0:
            return max(0, rows[0].geometry().top() - 2)
        if index >= len(rows):
            return rows[-1].geometry().bottom() + 2
        return (rows[index - 1].geometry().bottom() + rows[index].geometry().top()) // 2

    def paintEvent(self, event):  # noqa: N802 - Qt 接口
        if self._drop_index is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bd_theme.color('accent'))
        y = self._guide_y(self._drop_index)
        painter.drawRoundedRect(QRectF(4, y - 1.5, self.width() - 8, 3), 1.5, 1.5)
        painter.end()


class ConfigPanel(QWidget):
    """参数区：一行一个参数，说明收进右侧 ⓘ 的悬浮提示（对齐 YES-BD2）。

    框架的 ``ConfigForm`` 把说明直接铺在标题下面，每个参数占两行；这里复用它的
    单行编辑器（``config_editor`` 返回的就是 ``SettingRow``），把描述藏起来，
    改成控件左边一个小 ⓘ，鼠标悬浮才显示。
    """

    def __init__(self, task, parent=None):
        super().__init__(parent)
        self.task = task
        self.config = getattr(task, 'config', None)
        self.rows = {}
        self.card = KitCard(look='inset')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self.card)
        self.view = QVBoxLayout(self.card)
        self.view.setContentsMargins(0, 0, 0, 0)
        self.view.setSpacing(0)
        self.view.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.rebuild()

    def rebuild(self):
        """按当前 config 重新生成所有参数行。"""
        while self.view.count():
            item = self.view.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.rows.clear()

        task = self.task
        config = getattr(task, 'config', None)
        if config is None:
            self.view.addWidget(Label('这个任务没有可调参数。', 'secondary', self.card))
            return

        descriptions = getattr(task, 'config_description', None) or {}
        config_type = getattr(task, 'config_type', None)
        first = True
        for key, value in config.items():
            if key.startswith('_'):
                continue
            try:
                row = config_editor(config_type, descriptions, config, key, value, task)
            except Exception as exc:                      # 单个参数坏了不该拖垮整页
                logger.warning(f'参数 {key} 渲染失败：{exc}')
                continue
            self._attach_info(row, key, descriptions.get(key) or '')
            row.set_first(first)
            first = False
            self.rows[key] = row
            self.view.addWidget(row)

        if not self.rows:
            self.view.addWidget(Label('这个任务没有可调参数。', 'secondary', self.card))

    def _attach_info(self, row, key, text):
        label = getattr(row, 'description_label', None)
        if label is not None:
            label.setVisible(False)                       # 说明不再占第二行
        if not _needs_desc(key, text):
            return
        button = QToolButton(row)
        button.setIcon(kit_icon('info'))
        button.setIconSize(QSize(14, 14))
        button.setFixedSize(18, 18)
        button.setAutoRaise(True)
        button.setCursor(Qt.CursorShape.WhatsThisCursor)
        button.setToolTip(text)
        # ⓘ 紧跟标题（和 YES-BD2 一样在标题右边，不是贴着控件）
        title = getattr(row, 'title_label', None)
        layout = row.layout()
        text_item = layout.itemAt(0) if layout is not None else None
        text_layout = text_item.layout() if text_item is not None else None
        if title is None or text_layout is None:
            box = getattr(row, '_control_box', None)
            if box is not None:
                box.insertWidget(box.count() - 1, button)
            return
        head = QWidget(row)
        head_box = QHBoxLayout(head)
        head_box.setContentsMargins(0, 0, 0, 0)
        head_box.setSpacing(6)
        text_layout.removeWidget(title)
        head_box.addWidget(title, 0)
        head_box.addWidget(button, 0)
        head_box.addStretch(1)
        text_layout.insertWidget(0, head)

    def update_config(self):
        """参数改动后刷新（编辑器自己写回 config，这里只重建行）。"""
        self.rebuild()


# --- 页面 ------------------------------------------------------------------------


class TaskSettingsPage(EtheriaPage):

    def __init__(self, parent=None):
        super().__init__('任务设定', '这些参数与原生任务页共用同一份配置，改完立刻生效。', parent,
                         object_name='task_settings_page')
        self.rows = {}
        self.current = None
        self.form = None
        self._form_snapshot = None
        self.detail_layout = None
        self.empty_label = None
        self.today_cell = None
        self.spent_cell = None
        self.week_cell = None
        self.join_switch = None
        self.goto_dungeon = None
        self.run_switches = {}

    # --- 构建 ---------------------------------------------------------------------

    def build(self):
        self._built = True
        self._build_header_actions()
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(18)
        row.addWidget(self._build_list(), 0)
        row.addWidget(self._build_detail(), 1)
        self.column.addLayout(row)
        self.column.addStretch(1)
        tasks = _tasks()
        if tasks:
            self.select(tasks[0])
        else:
            self._show_empty()
        self.set_refresh_interval(1500)

    def _build_list(self) -> Card:
        card = Card(self, spacing=8)
        card.setFixedWidth(LIST_WIDTH)
        layout = card.layout_box()
        layout.setContentsMargins(12, 14, 12, 14)
        layout.setSpacing(2)
        layout.addWidget(Label('一键运行的顺序', 'section', card))

        self.joined_box = QVBoxLayout()
        self.joined_box.setContentsMargins(0, 8, 0, 0)
        self.joined_box.setSpacing(2)
        self.joined_host = DropList(card)
        self.joined_host.setLayout(self.joined_box)
        self.joined_host.moved.connect(self._reorder)
        layout.addWidget(self.joined_host)

        self.rest_head = QWidget(card)
        head = QVBoxLayout(self.rest_head)
        head.setContentsMargins(0, 12, 0, 0)
        head.setSpacing(8)
        head.addWidget(HairLine(self.rest_head))
        self.rest_label = Label('不在一键运行里', 'caption', self.rest_head)
        head.addWidget(self.rest_label)
        layout.addWidget(self.rest_head)

        self.rest_box = QVBoxLayout()
        self.rest_box.setContentsMargins(0, 6, 0, 0)
        self.rest_box.setSpacing(2)
        layout.addLayout(self.rest_box)

        for task in _tasks():
            widget = TaskRow(task, card)
            widget.clicked.connect(self.select)
            self.rows[task] = widget
        layout.addStretch(1)
        self._sync_rows()                    # 先把「加入/没加入」铺正，别等第一次定时刷新才分组
        return card

    def _regroup(self):
        """按拖出来的顺序把行排进「在一键运行里」，其余放进下面那段。"""
        for box in (self.joined_box, self.rest_box):
            while box.count():
                box.takeAt(0)
        rank = {name: index for index, name in enumerate(prefs.one_key_order())}
        joined = []
        rest = []
        for task in _tasks():
            row = self.rows.get(task)
            if row is None:
                continue
            (joined if row.joined() else rest).append(row)
        joined.sort(key=lambda row: rank.get(row.task.name, len(rank)))
        for row in joined:
            self.joined_box.addWidget(row)
        for row in rest:
            self.rest_box.addWidget(row)
        self.rest_head.setVisible(bool(rest))

    def _reorder(self, name, index):
        """拖完松手：把这行插到 index 位置并落盘，列表随即重排。"""
        names = [self.joined_box.itemAt(i).widget().task.name
                 for i in range(self.joined_box.count())
                 if self.joined_box.itemAt(i).widget().task.name != name]
        index = max(0, min(int(index), len(names)))
        names.insert(index, name)
        prefs.set_one_key_order(names)
        self._regroup()
        self._sync_subtitle()

    # --- 右上角：一键完成日常 + ⋯ 设定卡片 ------------------------------------------

    def _build_header_actions(self):
        self.one_key_button = Button('一键完成日常', icon='play', parent=self.header)
        self.one_key_button.clicked.connect(self._on_one_key)
        self.header_extra.addWidget(self.one_key_button, 0)

        self.run_menu = Button('⋯', variant='secondary', parent=self.header)
        self.run_menu.setToolTip('一键运行的设定')
        self.run_menu.setFixedWidth(44)
        self.header_extra.addWidget(self.run_menu, 0)

        self.run_card = self._build_run_card()
        self.run_menu.clicked.connect(lambda: self.run_card.toggle(self.run_menu, above=False))
        self._sync_run_card()

    def _info_dot(self, parent, text):
        dot = QToolButton(parent)
        dot.setIcon(kit_icon('info'))
        dot.setAutoRaise(True)
        dot.setFixedSize(18, 18)
        dot.setIconSize(QSize(14, 14))
        dot.setCursor(Qt.CursorShape.WhatsThisCursor)
        dot.setToolTip(text)
        return dot

    def _build_run_card(self):
        card = Popover(self)
        card.setFixedWidth(360)
        box = QVBoxLayout(card)
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(10)
        box.addWidget(Label('一键运行的设定', 'section', card))
        box.addLayout(self._run_switch_row(card, '一项失败后继续跑后面的',
                                          '关掉后，某一项失败就停下整轮', 'continue_on_fail'))
        box.addLayout(self._run_switch_row(card, '做完关闭游戏',
                                          '整轮跑完后把游戏窗口收掉；下次开始会自动重开', 'close_game'))

        when = QHBoxLayout()
        when.setContentsMargins(0, 0, 0, 0)
        when.setSpacing(6)
        when.addWidget(Label('什么时候关', 'strong', card), 0)
        when.addWidget(self._info_dot(card, '只在「做完关闭游戏」打开时生效'), 0)
        when.addStretch(1)
        self.close_success = Button('全部成功才关', size='small', parent=card)
        self.close_always = Button('跑失败也关', size='small', parent=card)
        for button, value in ((self.close_success, prefs.CLOSE_SUCCESS),
                              (self.close_always, prefs.CLOSE_ALWAYS)):
            button.clicked.connect(lambda _checked=False, v=value: self._set_close_when(v))
            when.addWidget(button, 0)
        box.addLayout(when)
        return card

    def _run_switch_row(self, card, title, tip, key):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(Label(title, 'strong', card), 0)
        row.addWidget(self._info_dot(card, tip), 0)
        row.addStretch(1)
        switch = Switch(bool(prefs.one_key_run()[key]), card)
        switch.toggled.connect(lambda value, k=key: self._set_run_flag(k, value))
        row.addWidget(switch, 0)
        self.run_switches[key] = switch
        return row

    def _set_run_flag(self, key, value):
        prefs.set_one_key_run(**{key: value})
        self._sync_run_card()

    def _set_close_when(self, value):
        # 点「什么时候关」就是决定了要关游戏，顺手把上面那项开上，免得多点一次。
        prefs.set_one_key_run(close_when=value, close_game=True)
        self._sync_run_card()

    def _sync_run_card(self):
        config = prefs.one_key_run()
        success = config['close_when'] == prefs.CLOSE_SUCCESS
        for button, on in ((self.close_success, success), (self.close_always, not success)):
            button.set_variant('primary' if on else 'secondary')
            button.setEnabled(True)
        switch = self.run_switches.get('close_game')
        if switch is not None and switch.isChecked() != config['close_game']:
            switch.blockSignals(True)      # 只是跟着设定回显，别触发一次回写
            switch.setChecked(config['close_game'])
            switch.blockSignals(False)

    def _sync_one_key_button(self):
        running = one_key.runner.running()
        text = '停止一键' if running else '一键完成日常'
        if self.one_key_button.text() == text:
            return
        self.one_key_button.setText(text)
        self.one_key_button.set_icon('stop' if running else 'play')
        self.one_key_button.set_variant('danger' if running else 'primary')
        # Button 把文字放在内部 QLabel 里，换文案后要自己重新量宽度。
        self.one_key_button.layout().invalidate()
        self.one_key_button.updateGeometry()
        self.one_key_button.adjustSize()

    def _on_one_key(self):
        if one_key.runner.running():
            one_key.runner.stop(self)
        else:
            one_key.runner.start(self)
        self._sync_one_key_button()
        self._sync_rows()

    def _sync_subtitle(self):
        items = one_key.tasks()
        done = sum(1 for task in items if _today_entry(task.name))
        self.set_subtitle(f'一键完成日常会按左侧顺序跑 {len(items)} 项 · 今天做完 {done} 项')

    def _build_detail(self) -> QWidget:
        host = QWidget(self)
        self.detail_layout = QVBoxLayout(host)
        self.detail_layout.setContentsMargins(0, 0, 0, 0)
        self.detail_layout.setSpacing(12)
        return host

    def _show_empty(self):
        if self.detail_layout is None:
            return
        card = Card(self, fill=bd_theme.color('inset'), spacing=8)
        layout = card.layout_box()
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(4)
        layout.addWidget(Label('没有可设定的任务。', 'strong', card))
        layout.addWidget(Label('检查 config 的 onetime_tasks 是否注册了任务。', 'secondary', card, word_wrap=True))
        self.detail_layout.addWidget(card)

    # --- 选择任务 -----------------------------------------------------------------

    def _clear_detail(self):
        while self.detail_layout.count():
            item = self.detail_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def select(self, task):
        if self.detail_layout is None or task is None:
            return
        self._clear_detail()

        for other, row in self.rows.items():
            row.set_selected(other is task)

        # 一张整卡：头部 / 完成情况 / 一键开关 / 设定 / 底部
        card = Card(self, spacing=10)
        card.setObjectName('task_detail_card')
        body = card.layout_box()
        body.setContentsMargins(20, 18, 20, 16)
        body.setSpacing(12)

        head = QWidget(card)
        head_row = QHBoxLayout(head)
        head_row.setContentsMargins(0, 0, 0, 0)
        head_row.setSpacing(12)
        head_row.addWidget(IconBadge(_task_icon(task), head, 34), 0)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(2)
        text.addWidget(Label(task.name, 'title', head))
        description = getattr(task, 'description', '') or ''
        text.addWidget(Label(description or '这个任务没有额外说明。', 'secondary', head, word_wrap=True))
        head_row.addLayout(text, 1)
        self._state_pill = Pill('', 'neutral', head)
        self._state_pill.setVisible(False)
        head_row.addWidget(self._state_pill, 0, Qt.AlignmentFlag.AlignTop)
        self.run_button = Button('单独跑一次', icon='play', variant='tonal', parent=head)
        self.run_button.clicked.connect(self._on_primary)
        head_row.addWidget(self.run_button, 0, Qt.AlignmentFlag.AlignTop)
        body.addWidget(head)

        body.addWidget(HairLine(card))

        # 完成情况：今天 / 上次用时 / 最近 7 天
        stats = Insets(card)
        stats_row = QHBoxLayout(stats)
        stats_row.setContentsMargins(16, 12, 16, 12)
        stats_row.setSpacing(16)
        self.today_cell = TodayCell(stats)
        self.spent_cell = ValueCell('上次用时', stats)
        self.week_cell = WeekCell(stats)
        stats_row.addWidget(self.today_cell, 1)
        stats_row.addWidget(self.spent_cell, 1)
        stats_row.addWidget(self.week_cell, 1)
        body.addWidget(stats)

        # 加入一键完成日常（整行浅底，和参数区一样自成一块）
        join = Insets(card)
        join_row = QHBoxLayout(join)
        join_row.setContentsMargins(16, 12, 16, 12)
        join_row.setSpacing(12)
        join_text = QVBoxLayout()
        join_text.setContentsMargins(0, 0, 0, 0)
        join_text.setSpacing(2)
        join_text.addWidget(Label('加入一键完成日常', 'strong', join))
        join_text.addWidget(Label('关掉后只能在任务设定页单独跑', 'secondary', join))
        join_row.addLayout(join_text, 1)
        self.join_switch = Switch(prefs.one_key(task.name), join)
        self.join_switch.toggled.connect(lambda value, name=task.name: self._on_join(name, value))
        join_row.addWidget(self.join_switch, 0)
        body.addWidget(join)

        body.addWidget(HairLine(card))

        # 设定：参数在别的页就只给一个跳转按钮，否则一行一个参数（说明收进 ⓘ 悬浮提示）
        body.addWidget(Label('设定', 'section', card))
        link = PAGE_LINKS.get(task.name)
        if link:
            self.form = None
            body.addWidget(self._build_page_link(card, *link))
        else:
            self.form = ConfigPanel(task, card)
            self._form_snapshot = dict(getattr(task, 'config', None) or {})
            body.addWidget(self.form)

        if self.form is not None:
            body.addWidget(HairLine(card))

            footer = QWidget(card)
            footer_row = QHBoxLayout(footer)
            footer_row.setContentsMargins(0, 0, 0, 0)
            footer_row.setSpacing(10)
            reset = Button('恢复默认', icon='reset', variant='tonal', parent=footer)
            reset.clicked.connect(self._on_reset)
            footer_row.addWidget(reset, 0)
            footer_row.addWidget(Label('改了马上生效', 'secondary', footer), 0)
            footer_row.addStretch(1)
            body.addWidget(footer)

        self.detail_layout.addWidget(card)
        self.detail_layout.addStretch(1)

        self.current = task
        self._sync_stats()
        self._sync_state()

    def _build_page_link(self, parent, title, hint, button_text) -> QWidget:
        """参数在别的页：一块浅底说明 + 右侧跳转按钮。"""
        block = Insets(parent)
        row = QHBoxLayout(block)
        row.setContentsMargins(16, 12, 16, 12)
        row.setSpacing(12)
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(2)
        text.addWidget(Label(title, 'strong', block))
        text.addWidget(Label(hint, 'secondary', block, word_wrap=True))
        row.addLayout(text, 1)
        button = Button(button_text, icon='gamepad', variant='tonal', parent=block)
        button.clicked.connect(self._goto_page)
        row.addWidget(button, 0, Qt.AlignmentFlag.AlignVCenter)
        return block

    def _goto_page(self):
        callback = self.goto_dungeon
        if callable(callback):
            callback()

    # --- 状态同步 -----------------------------------------------------------------

    def _sync_stats(self):
        task = self.current
        if task is None:
            return
        entry = _today_entry(task.name)
        clock = ''
        if entry:
            clock = run_log.format_clock(entry.get('end'))
            status = entry.get('status')
            if status != run_log.DONE:
                clock = ''
        if self.today_cell is not None:
            self.today_cell.set_done(clock)
        if self.spent_cell is not None:
            spent = _last_spent(task.name)
            self.spent_cell.set_value(run_log.format_seconds(spent) if spent else '—')
            latest = run_log.latest_any(_names(task.name))
            if latest:
                when = latest.get('end')
                name = latest.get('status')
                note = latest.get('note') or ''
                tip = f"{run_log.STATUS_TEXT.get(name, name or '')}"
                if when:
                    tip += f' · {run_log.format_clock(when)}'
                if note:
                    tip += f' · {note}'
                self.spent_cell.setToolTip(f'最近一次：{tip}')
        if self.week_cell is not None:
            days, dates = _recent_days(task.name)
            self.week_cell.set_days(days, dates)

    def _sync_rows(self):
        regroup = False
        for task, row in self.rows.items():
            entry = _today_entry(task.name)
            joined = prefs.one_key(task.name)
            row.set_status(run_log.format_clock(entry.get('end')) if entry else '', joined)
            if row.joined() != joined:
                row.set_joined(joined)
                regroup = True
        if regroup:
            self._regroup()

    def _sync_state(self):
        task = self.current
        if task is None:
            return
        running = bool(getattr(task, 'running', False))
        active = running or task_active(task)
        if running:
            text, tone = '运行中', 'accent'
        elif active:
            text, tone = '已打开', 'success'
        else:
            text, tone = '', 'neutral'
        pill = getattr(self, '_state_pill', None)
        if pill is not None:
            pill.setVisible(bool(text))
            if text:
                pill.setText(text)
                pill.set_tone(tone)
        form = getattr(self, 'form', None)
        if form is not None:                     # 参数在别的页时没有表单
            form.setEnabled(not active)
        if self.join_switch is not None:
            self.join_switch.setEnabled(not active)
        self._sync_action(active)

    def _sync_action(self, active):
        button = getattr(self, 'run_button', None)
        if button is None:
            return
        text = '停止' if active else '单独跑一次'
        if button.text() != text:
            button.setText(text)
            button.set_icon('stop' if active else 'play')
            button.set_variant('danger' if active else 'tonal')
            # 框架的 Button 把文字放在内部 QLabel 里，setText 不会通知外层重新量宽度，
            # 于是切换文案时按钮还是旧宽度，文字被裁掉。
            button.layout().invalidate()
            button.updateGeometry()
            button.adjustSize()
            button.setMinimumWidth(button.sizeHint().width() + 8)

    # --- 动作 ---------------------------------------------------------------------

    def _on_join(self, name, value):
        prefs.set_one_key(name, value)
        if value:
            prefs.move_one_key_last(name)          # 新加入的一律排到最后
        self.show_toast('已加入一键完成日常' if value else '已移出一键完成日常',
                        tone='success')
        self._sync_rows()
        self._sync_subtitle()

    def _on_reset(self):
        if self.form is None:
            return
        try:
            self.form.config.reset_to_default()
            self.form.update_config()
            self.show_toast('已恢复默认值', tone='success')
        except Exception as error:
            self.show_toast(f'恢复失败：{error}', tone='danger')

    def _on_primary(self):
        if self.current is None:
            return
        if bool(getattr(self.current, 'running', False)) or task_active(self.current):
            self._on_stop()
        else:
            self._on_run_once()

    def _on_stop(self):
        if one_key.runner.running():          # 页面上停 = 停整轮，不只是停当前这一项
            one_key.runner.stop(self)
            self._sync_state()
            self._sync_one_key_button()
            return
        task = self.current
        try:
            request = getattr(task, 'request_stop', None)
            if callable(request):
                request()
            stop_task(task)
            self.show_toast('已发送停止请求', tone='success')
        except Exception as error:
            self.show_toast(f'停止失败：{error}', tone='danger')
        self._sync_state()

    def _on_run_once(self):
        if self.current is None:
            return
        try:
            start_task(self.current, self)
        except Exception as error:
            self.show_toast(f'启动失败：{error}', tone='danger')
        self._sync_state()

    def _sync_form_values(self):
        """别的页面（「超异象狂潮」）改了同一份配置时，把参数行重建一次。

        参数行的编辑器只在用户动控件时写 config，别处写进去它不会自己跟着变，
        所以每轮 refresh 比一次快照，值变了才重建，避免白重建。
        """
        form = self.form
        config = getattr(form, 'config', None) if form is not None else None
        if config is None:
            self._form_snapshot = None
            return
        current = dict(config)
        if current == self._form_snapshot:
            return
        self._form_snapshot = current
        try:
            form.update_config()
        except Exception as error:
            self.log_warning(f'参数行重建失败：{error}')

    def refresh(self):
        if not self._built:
            return
        self._sync_subtitle()
        self._sync_one_key_button()
        if self.current is None:
            return
        self._sync_rows()
        self._sync_stats()
        self._sync_state()
        self._sync_form_values()
