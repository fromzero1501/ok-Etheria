"""今日报表：按参照实现的版式，先四个数，再一条一条列出今天的每次运行。

版式与配色对着参照件量过：卡片里只有「小号灰标题 + 大号数字」两行，不再带
「今天的成功次数」这类说明；记录是**一张卡里逐行排列**，每行左边状态圈、
中间任务名与「时刻 · 状态」、右边耗时，行间用 1px 浅线分隔。

页面自己会挂一份样式表（style.install_extra），bd_theme 的 role 规则在页面子树
里不生效，所以这里所有文字都用控件级内联样式，颜色/字号直接取 bd_theme 令牌。
"""

import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from src.tasks import run_log
from src.ui import bd_theme
from src.ui.bd_widgets import Card, Text
from src.ui.page import EtheriaPage
from src.ui.widgets import StatusMark

WEEKDAYS = '一二三四五六日'

TOKENS = bd_theme.tokens()


def _style(size: int, colour: str = 'ink', weight: int = 400) -> str:
    return f'color: {TOKENS[colour]}; font-size: {size}px; font-weight: {weight};'


def _text(text: str, size: int, colour: str = 'ink', weight: int = 400,
          parent=None, elide: bool = False) -> Text:
    label = Text(text, parent, elide=elide)
    label.setStyleSheet(_style(size, colour, weight))
    return label


def _divider(parent) -> QWidget:
    line = QWidget(parent)
    line.setObjectName('log_divider')
    line.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    line.setFixedHeight(1)
    line.setStyleSheet(f'background: {TOKENS["line"]};')
    return line


def _human_time(seconds) -> str:
    seconds = float(seconds or 0)
    if seconds >= 3600:
        hours = int(seconds // 3600)
        minutes = int(seconds % 3600 // 60)
        return f'{hours} 时 {minutes} 分'
    return run_log.format_seconds(seconds) or '0 秒'


STATUS_COLOUR = {
    run_log.DONE: 'ok',
    run_log.FAIL: 'bad',
    run_log.SKIP: 'ink3',
}

STATUS_MARK = {
    run_log.DONE: ('ok', 'check'),
    run_log.FAIL: ('bad', 'alert'),
    run_log.SKIP: ('ink3', 'dash'),
}


class StatCard(Card):
    """参照件的指标卡：上面一行小号灰标题，下面一行大号数字，没有别的说明。"""

    def __init__(self, title: str, parent=None):
        super().__init__(parent, margins=(18, 16, 18, 18), spacing=8)
        self.setObjectName('stat_card')
        layout = self.layout_box()
        layout.setSpacing(8)
        self.title_label = _text(title, 13, 'ink3')
        self.value_label = _text('—', 26, 'ink', 600)
        layout.addWidget(self.title_label)
        layout.addWidget(self.value_label)

    def set_content(self, value: str, colour: str = 'ink') -> None:
        if self.value_label.text() == value and self.property('tone') == colour:
            return
        self.value_label.setText(value)
        self.value_label.setStyleSheet(_style(26, colour, 600))
        self.setProperty('tone', colour)


class ReportPage(EtheriaPage):

    def __init__(self, parent=None):
        super().__init__('今日报表', '', parent, object_name='report_page')
        self.timeline_holder = None
        # 上次画出来的那份记录。列表是整片重建的（几十行、每行好几个控件），
        # 切页时数据没变就不该重来一遍——那正是切页卡一下的来源。
        self._signature = None
        # 标题与副标题是页面自己的头部，也要贴参照件的字号与颜色。
        self.title_label.setStyleSheet(_style(22, 'ink', 600))
        self.subtitle_label.setStyleSheet(_style(13, 'ink2'))

    @staticmethod
    def _signature_of(entries):
        return tuple(
            (item.get('task'), item.get('status'), item.get('end'), item.get('seconds'),
             (item.get('note') or '').strip())
            for item in entries
        )

    def build(self):
        self._built = True
        today = datetime.date.today()
        self.set_subtitle(f'{today.month}月{today.day}日 周{WEEKDAYS[today.weekday()]}')

        self.column.addLayout(self._build_metrics())
        self.timeline_holder = QVBoxLayout()
        self.timeline_holder.setContentsMargins(0, 0, 0, 0)
        self.timeline_holder.setSpacing(0)
        self.column.addLayout(self.timeline_holder)
        self.column.addStretch(1)
        self.set_refresh_interval(3000)

    def _build_metrics(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)
        self.metric_ran = StatCard('跑过的项目', self)
        self.metric_done = StatCard('完成', self)
        self.metric_fail = StatCard('失败', self)
        self.metric_runs = StatCard('执行次数', self)
        for card in (self.metric_ran, self.metric_done, self.metric_fail, self.metric_runs):
            row.addWidget(card, 1)
        return row

    def refresh(self):
        if not self._built or self.timeline_holder is None:
            return
        entries = run_log.entries(0)
        signature = self._signature_of(entries)
        if signature == self._signature:
            # 记录一模一样：整片重建列表只会白卡一下，直接跳过。
            return
        self._signature = signature
        stats = run_log.summary(entries)
        total = stats[run_log.DONE] + stats[run_log.FAIL] + stats[run_log.SKIP]
        projects = len({item.get('task') for item in entries if item.get('task')})
        today = datetime.date.today()
        spent = _human_time(stats['seconds'])
        self.set_subtitle(f'{today.month}月{today.day}日 周{WEEKDAYS[today.weekday()]}'
                          f' · 今天跑过 {projects} 个项目 · 共 {total} 次 · 累计 {spent}')

        self.metric_ran.set_content(str(projects), 'ink')
        self.metric_done.set_content(str(stats[run_log.DONE]), 'ok')
        self.metric_fail.set_content(str(stats[run_log.FAIL]), 'bad')
        self.metric_runs.set_content(str(total), 'ink')

        # 几十行逐个 addWidget 会让中间态反复重排，关掉更新一次性铺完再开。
        self.setUpdatesEnabled(False)
        try:
            while self.timeline_holder.count():
                item = self.timeline_holder.takeAt(0)
                widget = item.widget()
                if widget is not None:
                    widget.setParent(None)
                    widget.deleteLater()

            if not entries:
                empty = Card(self, fill=bd_theme.color('inset'), spacing=10)
                layout = empty.layout_box()
                layout.setContentsMargins(20, 18, 20, 18)
                layout.setSpacing(6)
                layout.addWidget(_text('今天还没有运行记录。', 14, 'ink', 500))
                layout.addWidget(_text('去首页勾选任务并点开始，跑完一次就会出现在这里。', 13, 'ink3'))
                self.timeline_holder.addWidget(empty)
                return

            self.timeline_holder.addWidget(self._build_list(sorted(
                entries, key=lambda item: float(item.get('end') or 0))))
        finally:
            self.setUpdatesEnabled(True)
            self.update()

    def _build_list(self, items) -> Card:
        card = Card(self, margins=(20, 6, 20, 6), spacing=0)
        card.setObjectName('log_card')
        layout = card.layout_box()
        layout.setSpacing(0)
        for index, item in enumerate(items):
            if index:
                layout.addWidget(_divider(card))
            layout.addWidget(self._build_row(item, card))
        return card

    def _build_row(self, item, parent) -> QWidget:
        status = item.get('status')
        row = QWidget(parent)
        row.setObjectName('log_row')
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 10, 0, 10)
        line.setSpacing(10)

        tone, kind = STATUS_MARK.get(status, ('ink3', 'dash'))
        line.addWidget(StatusMark(row, 17, tone, kind), 0, Qt.AlignmentFlag.AlignTop)

        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(3)
        text.addWidget(_text(item.get('task') or '未知任务', 14, 'ink', 500, row, elide=True))

        meta = QHBoxLayout()
        meta.setContentsMargins(0, 0, 0, 0)
        meta.setSpacing(5)
        meta.addWidget(_text(run_log.format_clock(item.get('end')), 12, 'ink3', parent=row))
        meta.addWidget(_text('·', 12, 'ink3', parent=row))
        meta.addWidget(_text(run_log.STATUS_TEXT.get(status, '—'), 12,
                             STATUS_COLOUR.get(status, 'ink3'), 500, row))
        note = (item.get('note') or '').strip()
        if note:
            meta.addWidget(_text('·', 12, 'ink3', parent=row))
            meta.addWidget(_text(note, 12, 'ink3', parent=row, elide=True), 1)
        meta.addStretch(1)
        text.addLayout(meta)
        line.addLayout(text, 1)

        spent = run_log.format_seconds(item.get('seconds'))
        line.addWidget(_text(spent or '—', 12, 'ink3', parent=row), 0,
                       Qt.AlignmentFlag.AlignTop)
        return row
