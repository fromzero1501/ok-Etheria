"""首页：今天还剩几项、一键开始、任务磁贴。

版式对齐参考项目：顶部一行「今天 / 日期」，右侧连接状态；下面一张主卡
（进度环 + 剩余项 + 开始/暂停/停止），再一行三张指标卡，最后是任务磁贴
网格与一小块运行日志。磁贴即「是否参与本次运行」的开关，勾上就排队。
"""

import datetime
from collections import deque

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from ok import og
from ok.ui.qt.Communicate import communicate
from ok.ui.qt.kit import Button, Pill
from ok.ui.qt.tasks.tasks_page import start_task, stop_task, task_status

from src.tasks import run_log
from src.ui import one_key, prefs
from src.ui.bd_widgets import Card, Text
from src.ui.page import EtheriaPage
from src.ui.widgets import IconBadge, MetricCard, RingBlock, TaskTile

LOG_BUFFER = 160
LOG_LINES = 2
# 今日任务排成磁贴网格：每行 6 格，单格最宽 190（再宽就不是卡片而是横条了）。
TILE_COLUMNS = 6
TILE_MAX_WIDTH = 200
WEEKDAYS = '一二三四五六日'
TASK_ICONS = (('超异象', 'gamepad'), ('副本挑战', 'gamepad'), ('竞技', 'users'), ('小恰', 'grid'), ('纪行', 'calendar'), ('拼图', 'grid'), ('采样', 'camera'))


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


def _estimate_minutes(count: int) -> str:
    """按最近一次成功跑完的用时估算剩余耗时。"""
    if count <= 0:
        return ''
    seconds = 0.0
    samples = 0
    for task in _tasks():
        entry = run_log.latest_any(prefs.history_names(task.name))
        if entry and entry.get('status') == run_log.DONE and entry.get('seconds'):
            seconds += float(entry['seconds'])
            samples += 1
    if not samples:
        return ''
    per_task = seconds / samples
    return f'预计 {run_log.format_seconds(per_task * count)}（按上次用时估算）'


class HomePage(EtheriaPage):

    def __init__(self, parent=None):
        super().__init__('今天', '', parent, object_name='home_page')
        self.tiles = {}
        self._log_lines = deque(maxlen=LOG_BUFFER)
        self._listening = False
        self.goto_report = None

    # --- 构建 ---------------------------------------------------------------------

    def build(self):
        self._built = True
        self._build_header()
        self.column.addWidget(self._build_hero())
        self.column.addLayout(self._build_metrics())
        self.column.addLayout(self._build_section_header())
        self.column.addWidget(self._build_grid())
        self.column.addStretch(1)
        self._start_listening()
        self.set_refresh_interval(800)

    def _build_header(self):
        today = datetime.date.today()
        self.set_subtitle(f'{today.month}月{today.day}日 周{WEEKDAYS[today.weekday()]} · 打开的任务会依次执行')
        self.conn_pill = Pill('未连接游戏', 'neutral', self)
        self.header_extra.addWidget(self.conn_pill, 0, Qt.AlignmentFlag.AlignVCenter)

    def _build_hero(self) -> Card:
        card = Card(self, margins=(26, 20, 24, 22), spacing=0)
        card.setObjectName('hero_card')
        layout = QHBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(26)
        card.layout_box().addLayout(layout)

        self.ring = RingBlock(104, '0/0', card)
        layout.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignVCenter)

        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(6)
        self.hero_title = Text('还没有任务', role='h1', parent=card)
        self.hero_title.setObjectName('hero_title')
        self.hero_meta = Text('', role='sub', wrap=True, parent=card)
        self.hero_meta.setObjectName('hero_meta')
        text.addWidget(self.hero_title)
        text.addWidget(self.hero_meta)
        # 这里原本还有一行运行状态（空闲 / 排队中（n 个）），已去掉：它把
        # 「看今日报表」从「预计用时」下面推开了十几像素，而运行状态在别处看得到。
        # 按钮行紧跟着 meta，间距只留布局自身的 6px。
        self.report_button = Button('看今日报表', icon='history', variant='tonal', size='small', parent=card)
        self.report_button.clicked.connect(self._on_report)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.report_button)
        row.addStretch(1)
        text.addLayout(row)
        layout.addLayout(text, 1)

        actions = QVBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        self.start_button = Button('开始', icon='play', variant='primary', parent=card)
        self.start_button.clicked.connect(self._on_start)
        self.pause_button = Button('暂停', icon='pause', parent=card)
        self.pause_button.clicked.connect(self._on_pause)
        self.stop_button = Button('停止', icon='stop', variant='tonal', parent=card)
        self.stop_button.clicked.connect(self._on_stop)
        for button in (self.start_button, self.pause_button, self.stop_button):
            button.setMinimumWidth(120)
            actions.addWidget(button)
        layout.addLayout(actions, 0)
        return card

    def _build_metrics(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)
        self.metric_week = MetricCard('近 7 天运行', 'calendar', self)
        self.metric_today = MetricCard('今日报表', 'history', self)
        self.metric_conn = MetricCard('游戏连接', 'bolt', self)
        for card in (self.metric_week, self.metric_today, self.metric_conn):
            row.addWidget(card, 1)
        return row

    def _build_section_header(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setContentsMargins(0, 6, 0, 0)
        row.setSpacing(14)
        row.addWidget(Text('今日任务', role='h2', parent=self))
        row.addStretch(1)
        for text in ('○ 未选择', '● 未完成', '✓ 已完成'):
            legend = Text(text, role='muted', parent=self)
            legend.setObjectName('legend_text')
            row.addWidget(legend)
        return row

    def _build_grid(self) -> QWidget:
        host = QWidget(self)
        self.grid = QGridLayout(host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(16)
        self.grid.setVerticalSpacing(16)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        for index, task in enumerate(_tasks()):
            tile = TaskTile(task, host)
            tile.setMaximumWidth(TILE_MAX_WIDTH)
            tile.clicked.connect(lambda t=task: self._toggle(t))
            self.tiles[task] = tile
            row, column = divmod(index, TILE_COLUMNS)
            self.grid.addWidget(tile, row, column)
        for column in range(TILE_COLUMNS):
            self.grid.setColumnStretch(column, 1)
        return host

    def _build_log_card(self) -> Card:
        """首页不再放执行说明卡，保留方法只为别处复用时不炸。"""
        card = Card(self, margins=(18, 14, 18, 18), spacing=8)
        card.setObjectName('log_card')
        layout = card.layout_box()
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        head.addWidget(IconBadge('info', card, 24))
        head.addWidget(Text('执行说明', role='muted', parent=card))
        head.addStretch(1)
        layout.addLayout(head)
        note = Text('任务按上面的顺序依次执行；没有勾选任何任务时不会开始。',
                    role='sub', wrap=True, parent=card)
        note.setObjectName('log_note')
        layout.addWidget(note)
        return card

    # --- 事件 ---------------------------------------------------------------------

    def _on_report(self):
        if callable(self.goto_report):
            self.goto_report()

    def _one_key_tasks(self):
        """参与「一键开始」的任务：按任务设定里的开关挑，不看 task.enabled。

        task.enabled 是运行态（enable 会入队、跑完自己复位），不能当持久偏好用。
        """
        return one_key.tasks()

    def _toggle(self, task):
        if getattr(task, 'running', False):
            self.show_toast('任务正在运行，先停止再改动', tone='warning')
            return
        enabled = prefs.toggle_one_key(task.name)
        self.show_toast('已加入一键完成日常' if enabled else '已移出一键完成日常', tone='success')
        self.refresh()

    def _on_start(self):
        one_key.runner.start(self)
        self.refresh()

    def _on_pause(self):
        executor = _executor()
        current = getattr(executor, 'current_task', None) if executor is not None else None
        if current is None:
            self.show_toast('当前没有运行中的任务', tone='neutral')
            return
        try:
            if getattr(executor, 'paused', False):
                executor.unpause()
            else:
                executor.pause(current)
        except Exception as error:
            self.show_toast(f'暂停失败：{error}', tone='danger')
        self.refresh()

    def _on_stop(self):
        one_key.runner.stop(self)
        self.refresh()

    # --- 日志与队列 ---------------------------------------------------------------

    def _start_listening(self):
        if self._listening:
            return
        communicate.log.connect(self._on_log)
        communicate.task.connect(self._on_task_changed)
        self._listening = True

    def _on_log(self, level, message):
        self._log_lines.append(str(message))
        label = getattr(self, 'log_label', None)
        if label is not None:
            label.setText('\n'.join(list(self._log_lines)[-LOG_LINES:]))

    def _on_task_changed(self, _task=None):
        # 一键链由 src/ui/one_key.py 推，这里只跟着刷一次界面。
        if self._built:
            self.refresh()

    def _executor_busy(self) -> bool:
        executor = _executor()
        if executor is None:
            return False
        return getattr(executor, 'current_task', None) is not None

    # --- 刷新 ---------------------------------------------------------------------

    def refresh(self):
        if not self._built:
            return
        tasks = _tasks()
        today = run_log.entries(0)
        done_names = {entry.get('task') for entry in today if entry.get('status') == run_log.DONE}
        remaining = sum(1 for task in tasks if task.name not in done_names)

        total = len(tasks)
        self.ring.set_text(f'{total - remaining}/{total}')
        self.ring.set_value(0 if not total else (total - remaining) / total * 100)
        if not total:
            self.hero_title.setText('还没有任务')
            self.hero_meta.setText('检查 config 的 onetime_tasks')
        elif remaining == 0:
            self.hero_title.setText('今天都跑完了')
            self.hero_meta.setText(f'共 {total} 项，明天 08:00 刷新')
        else:
            self.hero_title.setText(f'还剩 {remaining} 项')
            self.hero_meta.setText(_estimate_minutes(remaining) or '勾选要跑的任务，点开始就会依次执行')

        executor = _executor()
        running = getattr(executor, 'current_task', None) if executor is not None else None
        queued = [task for task in tasks if prefs.one_key(task.name) and task is not running]

        connected = bool(executor is not None and getattr(executor, 'connected', lambda: False)())
        self.conn_pill.setText('已连接' if connected else '未连接游戏')
        self.conn_pill.set_tone('success' if connected else 'neutral')

        for task, tile in self.tiles.items():
            entry = run_log.latest_any(prefs.history_names(task.name))
            done_today = bool(entry and entry.get('status') == run_log.DONE
                              and run_log.is_today(entry.get('end')))
            clock = ''
            done_note = ''
            if done_today:
                clock = run_log.format_clock(entry.get('end'))
                spent = run_log.format_seconds(entry.get('seconds')) if entry.get('seconds') else ''
                status_text = f'今天已完成 · {clock}'
                done_note = f'用时 {spent}' if spent else ''
            elif entry:
                status_text = f'上次{run_log.STATUS_TEXT.get(entry.get("status"), "—")} · ' \
                              f'{run_log.format_clock(entry.get("end"))}'
            else:
                status_text = '还没有运行记录'
            if task is running:
                tile.set_state('running', '运行中')
            elif prefs.one_key(task.name):
                tile.set_state('on', status_text)
            else:
                tile.set_state('off', status_text)
            # 运行中的那张卡优先说「运行中」，别的按今天是否跑完切对号。
            tile.set_done('' if task is running else clock, done_note)

        week = run_log.summary(run_log.entries(6))
        week_total = week[run_log.DONE] + week[run_log.FAIL] + week[run_log.SKIP]
        self.metric_week.set_content(
            f'{week_total} 次',
            f'成功 {week[run_log.DONE]} · 失败 {week[run_log.FAIL]} · 跳过 {week[run_log.SKIP]}',
            None if not week_total else week[run_log.DONE] / week_total)

        today_total = len(today)
        last = today[-1] if today else None
        self.metric_today.set_content(
            f'{today_total} 项',
            f'最后 {run_log.format_clock(last.get("end"))}' if last else '今天还没有记录')

        self.metric_conn.set_content(
            '已连接' if connected else '未连接',
            '开始任务时会自动连接' if not connected else '可以随时开始')

        has_running = running is not None
        self.start_button.setEnabled(not has_running)
        self.pause_button.setEnabled(has_running)
        self.stop_button.setEnabled(bool(queued) or has_running)
        if has_running:
            self.start_button.set_variant('secondary')
        else:
            self.start_button.set_variant('primary')
