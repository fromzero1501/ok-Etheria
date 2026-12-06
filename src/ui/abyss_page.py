"""超异象狂潮：每场打了哪个 boss、用了哪套配队、拿了多少战绩，一页看完。

数据来自任务自己写的 ``logs/battle_history.jsonl``（``DungeonTask.record_battle``
每场结束追一行：time / boss / boss_attrs / preset / score），页面只读不写。

顶部三个筛选参数与「任务设定」页共用同一份 ``task.config``：`config[键] = 值`
由框架的 ``Config.__setitem__`` 立刻落盘 ``configs/DungeonTask.json``，所以两边
天然同步，不需要额外的复制通道。

表格每行右键能把「boss=相性」直接写进「特殊排除」，写之前先按整行去重。
"""

import json
import logging
import os
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QMenu,
    QPlainTextEdit,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ok import og
from ok.ui.qt.kit import Button, Label, Table

from src.ui.bd_widgets import Card
from src.ui.page import EtheriaPage

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
HISTORY_FILE = ROOT / 'logs' / 'battle_history.jsonl'

TASK_NAME = '超异象狂潮'
CONF_SKIP_NAMES = '不打的boss名单'
CONF_ALLOWED_THREE = '允许的三属性组合'
CONF_EXCLUDES = '特殊排除'

MAX_ROWS = 200                    
COLUMNS = ('完成时间', 'Boss', '配队', '得分')
SCORE_COLUMN = 3
REFRESH_MS = 3000


# --- 纯逻辑（离屏探针直接调这些） ---------------------------------------------------


def load_records(path=HISTORY_FILE, limit: int = MAX_ROWS) -> list:
    """读战绩记录，返回最新在前的列表；坏行、非 dict、没有 boss 的行一律跳过。"""
    try:
        text = Path(path).read_text(encoding='utf-8')
    except FileNotFoundError:
        return []
    except Exception:
        logger.exception(f'读取战绩记录失败：{path}')
        return []
    items = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except Exception:
            continue
        if not isinstance(record, dict) or not str(record.get('boss') or '').strip():
            continue
        items.append(record)
    return list(reversed(items[-limit:]))


def exclude_line(record) -> str:
    """这一行该写进「特殊排除」的文本：``boss=相性``；没有名字或相性就返回空。"""
    boss = str((record or {}).get('boss') or '').strip()
    attrs = str((record or {}).get('boss_attrs') or '').strip()
    if not boss or not attrs:
        return ''
    return f'{boss}={attrs}'


def _squash(text: str) -> str:
    return ''.join(str(text or '').split())


def has_exclude(text: str, line: str) -> bool:
    """``text`` 里是否已经有一条与 ``line`` 逐字相同（忽略空白）的排除项。"""
    target = _squash(line)
    if not target:
        return False
    for raw in str(text or '').splitlines():
        item = raw.strip()
        if not item or item.startswith('#'):
            continue
        if _squash(item) == target:
            return True
    return False


def append_exclude(text: str, line: str) -> str:
    """把 ``line`` 追加成新的一行；已有则原样返回。"""
    line = str(line or '').strip()
    if not line:
        return str(text or '')
    text = str(text or '')
    if has_exclude(text, line):
        return text
    if not text.strip():
        return line + '\n'
    if not text.endswith('\n'):
        text += '\n'
    return text + line + '\n'


def _cell(value) -> str:
    if value is None:
        return ''
    return str(value)


# --- 多行参数框 ---------------------------------------------------------------------


class _TextEditor(QPlainTextEdit):
    """失焦或 Ctrl+Enter 时提交一次，避免每敲一个字就写一次配置。"""

    committed = Signal(str)

    def __init__(self, text: str = '', parent=None):
        super().__init__(parent)
        self.setPlainText(text or '')
        self.setTabChangesFocus(True)
        self.setFixedHeight(76)
        self._last = self.toPlainText()

    def focusOutEvent(self, event):  # noqa: N802 - Qt 接口
        super().focusOutEvent(event)
        self.commit()

    def keyPressEvent(self, event):  # noqa: N802 - Qt 接口
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
                event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.commit()
            event.accept()
            return
        super().keyPressEvent(event)

    def commit(self) -> str:
        text = self.toPlainText()
        if text != self._last:
            self._last = text
            self.committed.emit(text)
        return text

    def reset(self, text: str) -> None:
        text = text or ''
        self.setPlainText(text)
        self._last = self.toPlainText()


# --- 页面 ---------------------------------------------------------------------------


class AbyssPage(EtheriaPage):
    """超异象狂潮的战绩页。"""

    def __init__(self, parent=None):
        super().__init__('超异象狂潮', '一场一行：哪个 boss、哪套配队、拿了多少战绩。',
                         parent, object_name='abyss_page')
        self._records = []
        self._signature = None
        self._editors = {}
        self._empty = None
        self._count_label = None
        self.table = None

    # --- 构建 -----------------------------------------------------------------

    def build(self) -> None:
        self._built = True

        board = Card(self, margins=(22, 18, 22, 20), spacing=12)
        box = board.layout_box()

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        head.addWidget(Label('筛选参数', 'section'))
        head.addWidget(Label('和「任务设定」页是同一份配置，失焦即保存', 'caption'))
        head.addStretch(1)
        save = Button('保存', variant='subtle', parent=self)
        save.clicked.connect(self._save_all)
        head.addWidget(save)
        box.addLayout(head)

        self._add_editor(box, CONF_SKIP_NAMES, '排除 Boss', '多个用逗号或空格隔开')
        self._add_editor(box, CONF_ALLOWED_THREE, '允许的三属性组合', '一行一个，顺序随意')
        self._add_editor(box, CONF_EXCLUDES, '特殊排除', '一行一条「boss名=相性」，表格右键可直接加')
        self.column.addWidget(board)

        # 战绩表也放进一张卡：和上面的设定卡同款，页面上就是两张卡
        records = Card(self, margins=(22, 18, 22, 20), spacing=12)
        rbox = records.layout_box()

        table_head = QHBoxLayout()
        table_head.setContentsMargins(0, 0, 0, 0)
        table_head.setSpacing(10)
        table_head.addWidget(Label('战绩记录', 'section'))
        self._count_label = Label('', 'caption')
        table_head.addWidget(self._count_label)
        table_head.addStretch(1)
        reload_button = Button('刷新', icon='refresh', variant='subtle', parent=self)
        reload_button.clicked.connect(self._force_reload)
        table_head.addWidget(reload_button)
        rbox.addLayout(table_head)

        self.table = Table(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(list(COLUMNS))
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setMinimumHeight(300)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._on_menu)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(SCORE_COLUMN, QHeaderView.ResizeMode.ResizeToContents)
        rbox.addWidget(self.table)

        self._empty = Label('还没有战绩记录。任务打一场就会在这里出现一行。', 'caption',
                            word_wrap=True)
        rbox.addWidget(self._empty)
        self.column.addWidget(records)
        self.column.addStretch(1)

        self._sync_editors()
        self._reload(force=True)
        self.set_refresh_interval(REFRESH_MS)

    def _add_editor(self, box, key: str, title: str, hint: str) -> None:
        block = QWidget(self)
        layout = QVBoxLayout(block)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        caption = QHBoxLayout()
        caption.setContentsMargins(0, 0, 0, 0)
        caption.setSpacing(8)
        caption.addWidget(Label(title, 'body'))
        caption.addWidget(Label(hint, 'caption'))
        caption.addStretch(1)
        layout.addLayout(caption)
        editor = _TextEditor('', block)
        editor.committed.connect(lambda text, k=key: self._save_key(k, text))
        layout.addWidget(editor)
        self._editors[key] = editor
        box.addWidget(block)

    # --- 配置同步 -------------------------------------------------------------

    @staticmethod
    def task():
        executor = getattr(og, 'executor', None)
        for item in getattr(executor, 'onetime_tasks', None) or []:
            if getattr(item, 'name', '') == TASK_NAME:
                return item
        return None

    def _config(self):
        item = self.task()
        return getattr(item, 'config', None) if item is not None else None

    def _sync_editors(self) -> None:
        """把配置里的当前值灌进三个框；正在编辑（有焦点）的框不动。"""
        config = self._config()
        for key, editor in self._editors.items():
            if editor.hasFocus():
                continue
            if config is None:
                editor.setReadOnly(True)
                continue
            editor.setReadOnly(False)
            value = _cell(config.get(key) if hasattr(config, 'get') else None)
            if editor.toPlainText() != value:
                editor.reset(value)

    def _save_key(self, key: str, text: str) -> None:
        config = self._config()
        if config is None:
            self.show_toast('「超异象狂潮」任务还没加载，改不了配置')
            return
        try:
            config[key] = text
        except Exception as error:                       # 校验不过时框架会抛/回绝
            self.log_warning(f'保存 {key} 失败：{error}')
            self.show_toast(f'{key} 没保存成功')
            return
        self.show_toast(f'{key} 已保存')

    def _save_all(self) -> None:
        saved = 0
        for key, editor in self._editors.items():
            text = editor.commit()
            config = self._config()
            if config is None:
                continue
            try:
                config[key] = text
                saved += 1
            except Exception as error:
                self.log_warning(f'保存 {key} 失败：{error}')
        if not self._editors:
            return
        if saved:
            self.show_toast('筛选参数已保存')
        else:
            self.show_toast('「超异象狂潮」任务还没加载，改不了配置')

    # --- 记录 -----------------------------------------------------------------

    def refresh(self) -> None:
        self._sync_editors()
        self._reload()

    def _force_reload(self) -> None:
        self._reload(force=True)
        self.show_toast('战绩记录已刷新')

    def _reload(self, force: bool = False) -> None:
        try:
            stat = os.stat(HISTORY_FILE)
            signature = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            signature = None
        if not force and signature == self._signature:
            return
        self._signature = signature
        self._records = load_records(HISTORY_FILE)
        self._fill()

    def _fill(self) -> None:
        if self.table is None:
            return
        records = self._records
        self.table.setRowCount(len(records))
        for row, record in enumerate(records):
            values = (
                _cell(record.get('time')),
                _cell(record.get('boss')),
                _cell(record.get('preset')),
                _cell(record.get('score')),
            )
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                if column == SCORE_COLUMN:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                          | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, column, item)
        if self._empty is not None:
            self._empty.setVisible(not records)
        if self._count_label is not None:
            self._count_label.setText(f'最近 {len(records)} 场' if records else '')

    # --- 右键加入特殊排除 -------------------------------------------------------

    def _record_at(self, row: int):
        if 0 <= row < len(self._records):
            return self._records[row]
        return None

    def _on_menu(self, pos) -> None:
        index = self.table.indexAt(pos)
        record = self._record_at(index.row()) if index.isValid() else None
        if record is None:
            return
        line = exclude_line(record)
        menu = QMenu(self)
        if not line:
            action = menu.addAction('这一行没有相性记录，加不了特殊排除')
            action.setEnabled(False)
        else:
            action = menu.addAction(f'加入特殊排除（{line}）')
            config = self._config()
            if config is None:
                action.setEnabled(False)
                action.setText('「超异象狂潮」任务还没加载，加不了')
            elif has_exclude(config.get(CONF_EXCLUDES) or '', line):
                action.setEnabled(False)
                action.setText(f'已在特殊排除里（{line}）')
        chosen = menu.exec(self.table.viewport().mapToGlobal(pos))
        menu.deleteLater()
        if action is not None and chosen is action and line:
            self.add_exclude(line)

    def add_exclude(self, line: str) -> bool:
        """把 ``line`` 写进「特殊排除」；已存在返回 False。"""
        line = str(line or '').strip()
        config = self._config()
        if config is None or not line:
            return False
        text = config.get(CONF_EXCLUDES) or ''
        if has_exclude(text, line):
            return False
        try:
            config[CONF_EXCLUDES] = append_exclude(text, line)
        except Exception as error:
            self.log_warning(f'写入特殊排除失败：{error}')
            return False
        self._sync_editors()
        self.show_toast(f'已加入特殊排除：{line}')
        return True
