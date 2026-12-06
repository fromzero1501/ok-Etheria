"""副本挑战：按副本切换，下面铺这个副本自己能选的东西。

- 凶影追缉：13 张 boss 整卡（图来自 `assets/bosses/`），点卡再选难度 + 次数。
- 熔断禁区：4 档难度（地狱一 / 地狱二 / 地狱三 / 炼狱），点卡选次数。
- 秘闻调查：只有 INV-25 这一关，点卡选次数。
- 源点前哨：只有「地狱 3 · 碎裂气旋」，点卡选次数。
- 觉醒试炼 / 异格回响：还没采到关卡结构，先占位。

已在队列里的卡片会高亮；正在跑的那张换成「执行中」的强调色。
执行层目前只接了凶影追缉（GrimTask），其余副本入队后点开始会提示暂未支持。
"""

import json
import logging
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ok import og
from ok.ui.qt.kit import Button, Card, Label
from ok.ui.qt.kit.theme import theme
from ok.ui.qt.tasks.tasks_page import start_task, stop_task, task_active

from src.ui import bd_theme
from src.ui.bd_widgets import Card as BdCard

from src.ui.page import EtheriaPage

logger = logging.getLogger(__name__)

CARD_COLUMNS_MIN = 2
CARD_WIDTH = 140            # 基准卡宽：拉伸时卡片在这之上浮动，够一格就回落到基准并多排一张
CARD_WIDTH_MAX_EXTRA = 80
CARD_ASPECT = 382 / 277     # 卡图高 / 宽（裁图实测）
GRID_SPACING = 16
UNLIMITED = 0
DIFFICULTIES = ('噩梦', '地狱', '炼狱', '修罗')
MELTDOWN_DIFFICULTIES = ('地狱二', '地狱三', '地狱四', '炼狱')
AWAKEN_DIFFICULTIES = ('噩梦', '地狱', '炼狱')
# 与 GrimTask.CONF_BOSS_PREFIX 保持一致
BOSS_CONF_PREFIX = '指定boss@'

# key, boss 名称（顺序即游戏列表从左到右）
BOSSES = (
    ('yake', '亚克'),
    ('aduzhe', '暗渡者'),
    ('apate', '阿帕忒'),
    ('kululu', '库卢鲁'),
    ('feibian', '菲彼安'),
    ('huiteni', '惠特妮'),
    ('nike', '尼可娜娜'),
    ('shalang', '莎朗'),
    ('heyan', '猎焰者·赫妍'),
    ('lianyujin', '炼狱津'),
    ('keluoluo', '诡饲鸦主·柯洛罗'),
    ('herjide', '刺血大公·赫尔基德'),
    ('yeli', '巡夜星姬·夜离'),
)

DUNGEONS = (
    {
        'key': 'grim',
        'name': '凶影追缉',
        'drop': '智壳掉落',
        'task': '副本挑战',
        'mode': 'boss',                 # 选项是 boss，入队时再选难度
        'difficulties': DIFFICULTIES,
        'aspect': CARD_ASPECT,
        'options': tuple((k, n, f'{k}.png') for k, n in BOSSES),
        'hint': '点 boss 卡设难度与次数，按加入的顺序依次执行。',
    },
    {
        'key': 'meltdown',
        'name': '熔断禁区',
        'drop': '源器掉落',
        'task': None,
        'mode': 'boss',                 # 也是 boss 卡，难度在弹框里改
        'difficulties': MELTDOWN_DIFFICULTIES,
        'aspect': 0.60,
        'options': (
            ('chonggou', '重构兵祸', 'melt_重构兵祸.png'),
            ('duoqi', '多琪', 'melt_多琪.png'),
            ('aoluola', '奥洛拉', 'melt_奥洛拉.png'),
            ('weisipaila', '维斯佩拉', 'melt_维斯佩拉.png'),
        ),
        'hint': '四张 boss 卡默认炼狱，点卡可改难度与次数。',
    },
    {
        'key': 'rumor',
        'name': '秘闻调查',
        'drop': '异格者经验',
        'task': None,
        'mode': 'stage',
        'difficulties': (),
        'aspect': CARD_ASPECT,
        'options': (('inv25', 'INV-25', None),),
        'hint': '没有难度可选，固定刷 INV-25。',
    },
    {
        'key': 'outpost',
        'name': '源点前哨',
        'drop': '潜能激活材料',
        'task': None,
        'mode': 'stage',
        'difficulties': (),
        'aspect': 367 / 217,
        'options': (
            ('shenli', '神理', 'outpost_神狸.png'),
            ('yaoyi', '妖异', 'outpost_妖异.png'),
            ('xukong', '虚空', 'outpost_虚空.png'),
            ('poxu', '破序', 'outpost_破序.png'),
            ('hengding', '恒定', 'outpost_恒定.png'),
        ),
        'hint': '五张属性卡都是地狱三，点卡选次数。',
    },
    {
        'key': 'awaken',
        'name': '觉醒试炼',
        'drop': '源格觉醒材料',
        'task': None,
        'mode': 'stage',
        'difficulties': AWAKEN_DIFFICULTIES,
        'aspect': 372 / 255,
        'options': (
            ('huanxiangqianming', '幻音千明', 'awaken_huanxiangqianming.png'),
            ('dulanduo', '杜兰铎', 'awaken_dulanduo.png'),
            ('rc77', 'RC77', 'awaken_rc77.png'),
            ('xiya', '善雅', 'awaken_xiya.png'),
            ('jiancao', '缬草', 'awaken_jiancao.png'),
            ('xushouchangqi', '戌守卡奇', 'awaken_xushouchangqi.png'),
            ('daina', '黛纳', 'awaken_daina.png'),
            ('tangshe', '蝰蛇', 'awaken_tangshe.png'),
            ('diting', '谛听', 'awaken_diting.png'),
        ),
        'hint': '九张觉醒角色卡，点卡选难度与次数。',
    },
)

ROOT = Path(__file__).resolve().parents[2]
QUEUE_FILE = ROOT / 'configs' / 'dungeon_queue.json'
IMAGE_DIR = ROOT / 'assets' / 'bosses'


def dungeon_of(key: str):
    for dungeon in DUNGEONS:
        if dungeon['key'] == key:
            return dungeon
    return None


def option_of(dungeon, key: str):
    for option in dungeon.get('options') or ():
        if option[0] == key:
            return option
    return None


def count_text(count: int) -> str:
    return '无限' if not count else f'×{count}'


def load_queue() -> list:
    try:
        data = json.loads(QUEUE_FILE.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return []
    except Exception:
        logger.exception('读取执行队列失败')
        return []
    if not isinstance(data, list):
        return []
    items = []
    for item in data:
        if not isinstance(item, dict):
            continue
        # 旧格式只有 boss 字段，属于凶影追缉
        key = item.get('dungeon') or ('grim' if item.get('boss') else None)
        option_key = item.get('option') or item.get('boss')
        dungeon = dungeon_of(key) if key else None
        if dungeon is None or option_of(dungeon, option_key) is None:
            continue
        items.append({
            'dungeon': key,
            'option': option_key,
            'name': item.get('name') or option_of(dungeon, option_key)[1],
            'difficulty': item.get('difficulty') or '',
            'count': int(item.get('count') or UNLIMITED),
        })
    return items


def save_queue(items: list) -> None:
    try:
        QUEUE_FILE.parent.mkdir(parents=True, exist_ok=True)
        QUEUE_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding='utf-8')
    except Exception:
        logger.exception('保存执行队列失败')


def _executor():
    return getattr(og, 'executor', None)


def find_task(name: str):
    for task in getattr(_executor(), 'onetime_tasks', None) or []:
        if getattr(task, 'name', '') == name:
            return task
    return None


class OptionCard(QFrame):
    """一个可选项。有整卡图就图 + 名称，没有就纯文字卡（难度、关卡号用这种）。"""

    clicked = Signal(object)

    def __init__(self, option, parent=None, has_image=True, aspect=CARD_ASPECT):
        super().__init__(parent)
        self.option = option
        # 每个副本的卡面比例不同：横卡按 0.60、竖卡按素材实际比例，避免图被塞进统一框里空一大片
        self.aspect = aspect
        self.setObjectName('option_card')
        self.setProperty('queued', False)
        self.setProperty('running', False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # option = (key, 名称, 图片文件名或 None)：没有卡面素材的用纯文字卡
        image_name = option[2] if len(option) > 2 else None
        self._source = QPixmap(str(IMAGE_DIR / image_name)) if (has_image and image_name) else QPixmap()

        # 参照 BD2 跑图页的卡带：不画阴影、不铺白底，只用一块浅色圆角托住卡面，
        # 名称与状态放在块外下方。这样卡面自带的边框不会被再套一层，看着就干净了。
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setStyleSheet('QFrame#option_card { background: transparent; border: 0; }')

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(6)

        self.image = QLabel(self)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setObjectName('option_image')
        self.image.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.image)

        self.state_label = Label('未加入', 'caption', self)
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        layout.addWidget(self.state_label)

        self._paint_image(False)
        self.set_width(CARD_WIDTH)

    IMAGE_PAD = 6

    def _paint_image(self, queued: bool) -> None:
        """图片块：浅色圆角托底；选中/运行态的描边画在块本身，不会被卡面盖住。"""
        accent = bd_theme.color('accent').name()
        edge = '2px solid {}'.format(accent) if queued else '0 solid transparent'
        self.image.setStyleSheet(
            'background-color: {};'
            'border: {};'
            'border-radius: 12px;'.format(bd_theme.color('well').name(), edge)
        )

    def set_width(self, width: int) -> None:
        """卡片宽度跟随窗口变化：图与容器一起缩放，高度按卡图比例算。"""
        width = max(80, int(width))
        height = max(60, int(round(width * self.aspect)))
        pad = self.IMAGE_PAD
        inner_w = max(24, width - pad * 2)
        inner_h = max(24, height - pad * 2)
        self.setFixedWidth(width)
        self.image.setFixedSize(width, height)
        if self._source.isNull():
            self._paint_image(bool(self.property('queued')))
            self.image.setText(self.option[1])
            self.image.setWordWrap(True)
            self.image.setStyleSheet(
                self.image.styleSheet()
                + 'font-size: {}px; font-weight: 600;'.format(max(12, int(width / 8)))
            )
            return
        self.image.setText('')
        self.image.setPixmap(self._rounded(self._source, inner_w, inner_h, 12))

    @staticmethod
    def _rounded(source: QPixmap, width: int, height: int, radius: int = 20) -> QPixmap:
        """把卡面按容器尺寸填充后裁成圆角，和卡片的 20px 圆角对齐。"""
        out = QPixmap(width, height)
        out.fill(Qt.GlobalColor.transparent)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        path = QPainterPath()
        path.addRoundedRect(0, 0, width, height, radius, radius)
        painter.setClipPath(path)
        scaled = source.scaled(
            width, height,
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation,
        )
        painter.drawPixmap((width - scaled.width()) // 2, (height - scaled.height()) // 2, scaled)
        painter.end()
        return out

    def set_state(self, text: str, tone: str, running: bool = False) -> None:
        self.state_label.setText(text)
        self.state_label.setProperty('tone', tone)
        self.state_label.style().unpolish(self.state_label)
        self.state_label.style().polish(self.state_label)
        queued = tone in ('active', 'running')
        self.setProperty('queued', queued)
        self.setProperty('running', bool(running))
        self.style().unpolish(self)
        self.style().polish(self)
        self._paint_image(queued)
        self.update()

    def mousePressEvent(self, event):
        # 自己接管左键：QFrame 默认 ignore 会把事件甩给父控件，
        # 松开事件也就跟着跑到别处，卡片就点不动了。
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        # 事件可能由内部 QLabel 冒泡上来，position() 是相对该子控件的，
        # 所以用全局坐标映射回自己身上判断，避免坐标错位导致点了没反应。
        if event.button() == Qt.MouseButton.LeftButton:
            local = self.mapFromGlobal(event.globalPosition().toPoint())
            if self.rect().contains(local):
                self.clicked.emit(self.option)
        super().mouseReleaseEvent(event)


class OptionDialog(QDialog):
    """入队设置：凶影追缉多一档难度，其余副本只选次数。"""

    def __init__(self, dungeon, option, parent=None, difficulty: str = '', count: int = UNLIMITED):
        super().__init__(parent)
        self.option = option
        self.picked = None
        self.setWindowTitle(option[1])
        self.setObjectName('option_dialog')
        self.setModal(True)
        self.setMinimumWidth(340)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)

        layout.addWidget(Label(option[1], 'title', self))
        layout.addWidget(Label(dungeon['name'], 'caption', self))

        self.difficulty_buttons = {}
        self.difficulty = ''
        levels = dungeon.get('difficulties') or ()
        if levels:
            layout.addWidget(Label('难度', 'section', self))
            self.difficulty = difficulty if difficulty in levels else levels[-1]
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            for name in levels:
                button = Button(name, variant='subtle', parent=self)
                button.setCheckable(True)
                button.setMinimumHeight(32)
                button.clicked.connect(lambda _checked=False, n=name: self._pick_difficulty(n))
                row.addWidget(button)
                self.difficulty_buttons[name] = button
            row.addStretch(1)
            layout.addLayout(row)
            self._pick_difficulty(self.difficulty)

        layout.addWidget(Label('次数', 'section', self))
        count_row = QHBoxLayout()
        count_row.setContentsMargins(0, 0, 0, 0)
        count_row.setSpacing(10)
        self.count_box = QSpinBox(self)
        self.count_box.setRange(1, 99)
        self.count_box.setValue(count or 10)
        count_row.addWidget(self.count_box)
        self.unlimited_box = QCheckBox('无限（打到体力耗尽）', self)
        self.unlimited_box.setChecked(not count)
        self.unlimited_box.toggled.connect(lambda checked: self.count_box.setEnabled(not checked))
        count_row.addWidget(self.unlimited_box)
        count_row.addStretch(1)
        layout.addLayout(count_row)
        self.count_box.setEnabled(bool(count))

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel = Button('取消', variant='subtle', parent=self)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        confirm = Button('加入队列', icon='check', variant='primary', parent=self)
        confirm.clicked.connect(self._confirm)
        buttons.addWidget(confirm)
        layout.addLayout(buttons)

        theme.install(self)

    def _pick_difficulty(self, name: str) -> None:
        self.difficulty = name
        for key, button in self.difficulty_buttons.items():
            checked = key == name
            button.setChecked(checked)
            button.set_variant('tonal' if checked else 'subtle')

    def _confirm(self) -> None:
        count = UNLIMITED if self.unlimited_box.isChecked() else int(self.count_box.value())
        self.picked = {'difficulty': self.difficulty, 'count': count}
        self.accept()


class DungeonPage(EtheriaPage):

    def __init__(self, parent=None):
        super().__init__('副本挑战', '先选副本，再点下面的卡片设次数，按加入的顺序依次执行。', parent,
                         object_name='dungeon_page')
        self.cards = {}
        self.queue = load_queue()
        self.current = DUNGEONS[0]['key']
        self.head_label = None
        self.drop_label = None
        self.hint_label = None
        self.tab_buttons = {}
        self.grid_host = None
        self.queue_layout = None
        self.start_button = None
        self.grid = None
        self._columns_now = 0
        self._card_width_now = 0
        self._running_task = None

    # --- 构建 ---------------------------------------------------------------------

    def build(self) -> None:
        self._built = True

        # 一整块白卡把页签、副本信息与 boss 网格托起来，形成「底色 → 白卡 → 浅色小卡」三层。
        board = BdCard(self, margins=(22, 18, 22, 20), spacing=14)
        box = board.layout_box()

        tabs = QHBoxLayout()
        tabs.setContentsMargins(0, 0, 0, 0)
        tabs.setSpacing(6)
        for dungeon in DUNGEONS:
            button = Button(dungeon['name'], variant='subtle', parent=self)
            button.setMinimumHeight(30)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, k=dungeon['key']: self._select(k))
            tabs.addWidget(button)
            self.tab_buttons[dungeon['key']] = button
        tabs.addStretch(1)
        box.addLayout(tabs)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(10)
        self.head_label = Label('凶影追缉', 'section')
        self.drop_label = Label('智壳掉落', 'caption')
        head.addWidget(self.head_label)
        head.addWidget(self.drop_label)
        head.addStretch(1)
        box.addLayout(head)

        self.hint_label = Label('', 'caption', word_wrap=True)
        box.addWidget(self.hint_label)

        self.grid_host = QWidget(self)
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(GRID_SPACING)
        self.grid.setVerticalSpacing(14)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        box.addWidget(self.grid_host)
        self.column.addWidget(board)

        queue_head = QHBoxLayout()
        queue_head.setContentsMargins(0, 0, 0, 0)
        queue_head.setSpacing(10)
        queue_head.addWidget(Label('执行队列', 'section'))
        queue_head.addStretch(1)
        self.start_button = Button('开始执行', icon='play', variant='primary', parent=self)
        self.start_button.clicked.connect(self._on_start_clicked)
        queue_head.addWidget(self.start_button)
        self.column.addLayout(queue_head)

        queue_card = Card(look='inset')
        self.queue_layout = QVBoxLayout(queue_card)
        self.queue_layout.setContentsMargins(14, 10, 14, 10)
        self.queue_layout.setSpacing(6)
        self.column.addWidget(queue_card)
        self.column.addStretch(1)

        self._build_cards()
        self._rebuild_queue()
        self.set_refresh_interval(1500)

    def _build_cards(self) -> None:
        """按当前副本重建卡片；切副本时把旧卡删掉。"""
        for card in self.cards.values():
            self.grid.removeWidget(card)
            card.setParent(None)
            card.deleteLater()
        self.cards.clear()
        self._columns_now = 0
        self._card_width_now = 0

        dungeon = dungeon_of(self.current)
        self.head_label.setText(dungeon['name'])
        self.drop_label.setText(dungeon['drop'])
        self.hint_label.setText(dungeon['hint'])
        for key, button in self.tab_buttons.items():
            checked = key == self.current
            button.setChecked(checked)
            button.set_variant('tonal' if checked else 'subtle')

        options = dungeon.get('options') or ()
        if not options:
            self.cards.clear()
            self._refresh_cards()
            return
        columns, card_width = self._layout_plan()
        self._columns_now = columns
        self._card_width_now = card_width
        for option in options:
            card = OptionCard(option, self.grid_host, aspect=dungeon.get('aspect', CARD_ASPECT))
            card.set_width(card_width)
            card.clicked.connect(self._on_card_clicked)
            self.cards[option[0]] = card
        self._place_cards(columns)

    def _select(self, key: str) -> None:
        if key == self.current:
            return
        self.current = key
        self._build_cards()
        self._rebuild_queue()

    # --- 网格自适应 -----------------------------------------------------------------

    def _layout_plan(self) -> tuple:
        """算出当前宽度下该排几列、每张卡多宽。

        规则仿 YES-BD2：窗口变宽时卡片先跟着变宽；宽到正好能多塞一张时，
        卡片回落到基准宽度并把列数 +1 —— 所以右侧不会留下一条空白。
        """
        width = max(360, self.total_width() - 60)
        columns = max(CARD_COLUMNS_MIN, int((width + GRID_SPACING) // (CARD_WIDTH + GRID_SPACING)))
        card_width = int((width - (columns - 1) * GRID_SPACING) / columns)
        card_width = max(CARD_WIDTH, min(card_width, CARD_WIDTH + CARD_WIDTH_MAX_EXTRA))
        return columns, card_width

    def _place_cards(self, columns: int) -> None:
        for card in self.cards.values():
            self.grid.removeWidget(card)
        for index, option in enumerate(self.cards):
            self.grid.addWidget(self.cards[option], index // columns, index % columns)

    def _apply_layout(self) -> None:
        if self.grid is None:
            return
        columns, card_width = self._layout_plan()
        if (columns, card_width) == (self._columns_now, self._card_width_now):
            return
        self._columns_now = columns
        self._card_width_now = card_width
        for card in self.cards.values():
            card.set_width(card_width)
        self._place_cards(columns)

    def _maybe_relayout(self) -> None:
        self._apply_layout()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.grid is not None:
            QTimer.singleShot(0, self._apply_layout)

    # --- 队列 ---------------------------------------------------------------------

    def _clear_queue_layout(self) -> None:
        while self.queue_layout.count():
            item = self.queue_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _rebuild_queue(self) -> None:
        if self.queue_layout is None:
            return
        self._clear_queue_layout()
        if not self.queue:
            self.queue_layout.addWidget(
                Label('队列是空的：点上面的卡片加入。', 'secondary', self, word_wrap=True))
            self._refresh_cards()
            return

        for index, item in enumerate(self.queue):
            dungeon = dungeon_of(item.get('dungeon')) or {}
            row = QFrame(self)
            row.setObjectName('queue_row')
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 2, 0, 2)
            layout.setSpacing(8)

            layout.addWidget(Label(f'{index + 1}', 'caption', row))
            layout.addWidget(Label(item.get('name') or '?', 'strong', row))
            if dungeon.get('name'):
                layout.addWidget(Label(dungeon['name'], 'caption', row))
            if item.get('difficulty'):
                layout.addWidget(Label(item['difficulty'], 'caption', row))
            layout.addWidget(Label(count_text(item.get('count', 0)), 'caption', row))
            if not dungeon.get('task'):
                layout.addWidget(Label('暂未接入执行', 'caption', row))
            else:
                layout.addWidget(Label('次数暂未驱动循环', 'caption', row))
            layout.addStretch(1)

            # 用内置矢量图标，别用 ↑↓× 这类字符：主题字体不带时真机上就是三个空方块
            for icon_name, tip, handler in (
                    ('chevron-up', '上移', lambda _c=False, i=index: self._move(i, -1)),
                    ('chevron-down', '下移', lambda _c=False, i=index: self._move(i, 1)),
                    ('x', '移出队列', lambda _c=False, i=index: self._remove(i))):
                button = Button('', icon=icon_name, variant='subtle', parent=row)
                button.setFixedSize(28, 28)
                button.setToolTip(tip)
                button.clicked.connect(handler)
                layout.addWidget(button)
            self.queue_layout.addWidget(row)
        self._refresh_cards()

    def _refresh_cards(self) -> None:
        marks = {}
        for index, item in enumerate(self.queue):
            if item.get('dungeon') != self.current:
                continue
            marks[item.get('option')] = (index + 1, item)
        running = self._active_task() is not None
        head = self.queue[0] if self.queue else None

        for key, card in self.cards.items():
            mark = marks.get(key)
            if mark is None:
                card.set_state('未加入', 'normal')
                continue
            order, item = mark
            is_running = bool(running and head is item and item.get('dungeon') == self.current)
            label = '执行中' if is_running else f'队列 {order}'
            if item.get('difficulty'):
                label += f' · {item["difficulty"]}'
            card.set_state(f'{label} · {count_text(item.get("count", 0))}',
                           'running' if is_running else 'active', running=is_running)

    def _on_card_clicked(self, option) -> None:
        dungeon = dungeon_of(self.current)
        existing = next((item for item in self.queue
                         if item.get('dungeon') == self.current and item.get('option') == option[0]), None)
        dialog = OptionDialog(
            dungeon, option, self,
            difficulty=(existing or {}).get('difficulty', ''),
            count=(existing or {}).get('count', UNLIMITED),
        )
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.picked:
            return
        if existing is None:
            self.queue.append({
                'dungeon': self.current,
                'option': option[0],
                'name': option[1],
                **dialog.picked,
            })
        else:
            existing.update(dialog.picked)
        self._commit_queue()

    def _move(self, index: int, delta: int) -> None:
        target = index + delta
        if 0 <= target < len(self.queue):
            self.queue[index], self.queue[target] = self.queue[target], self.queue[index]
            self._commit_queue()

    def _remove(self, index: int) -> None:
        if 0 <= index < len(self.queue):
            self.queue.pop(index)
            self._commit_queue()

    def _commit_queue(self) -> None:
        save_queue(self.queue)
        self._rebuild_queue()

    # --- 执行 ---------------------------------------------------------------------

    def _on_start_clicked(self) -> None:
        running = self._active_task()
        if running is not None:
            self._stop(running)
            return
        if not self.queue:
            self.show_toast('队列是空的，先点卡片加入', tone='warning')
            return
        head = self.queue[0]
        dungeon = dungeon_of(head.get('dungeon'))
        option = option_of(dungeon, head.get('option')) if dungeon else None
        if dungeon is None or option is None:
            self.show_toast('队列首项已失效，先移出队列', tone='warning')
            return
        if not dungeon.get('task'):
            self.show_toast(f'「{dungeon["name"]}」的执行层还没接，先只做了界面', tone='warning')
            return
        task = find_task(dungeon['task'])
        if task is None:
            self.show_toast(f'没找到任务「{dungeon["task"]}」，检查 onetime_tasks 注册', tone='warning')
            return
        try:
            task.config['起始boss'] = option[1]
            task.config[BOSS_CONF_PREFIX + option[1]] = option[1]
            if head.get('difficulty'):
                task.config['难度'] = head['difficulty']
        except Exception:
            logger.exception('写入 boss/难度配置失败')
        self._running_task = task
        start_task(task, self)
        suffix = f'（{head["difficulty"]}）' if head.get('difficulty') else ''
        self.show_toast(f'已启动 {option[1]}{suffix}', tone='success')
        self._sync_start_button()

    def _stop(self, task) -> None:
        try:
            request_stop = getattr(task, 'request_stop', None)
            if callable(request_stop):
                request_stop()
            stop_task(task)
        except Exception:
            logger.exception('停止任务失败')
        self.show_toast('已发送停止请求，本轮收尾后结束', tone='neutral')
        self._sync_start_button()

    def _active_task(self):
        for dungeon in DUNGEONS:
            name = dungeon.get('task')
            if not name:
                continue
            task = find_task(name)
            if task is not None and task_active(task):
                return task
        return None

    def _sync_start_button(self) -> None:
        if self.start_button is None:
            return
        running = self._active_task() is not None
        text = '停止执行' if running else '开始执行'
        if self.start_button.text() != text:
            self.start_button.setText(text)
            self.start_button.set_icon('stop' if running else 'play')
            self.start_button.set_variant('danger' if running else 'primary')

    # --- 刷新 ---------------------------------------------------------------------

    def refresh(self) -> None:
        self._maybe_relayout()
        self._sync_start_button()
        self._refresh_cards()
