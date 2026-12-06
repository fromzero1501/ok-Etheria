"""把宿主窗口改造成「首页 / 今日报表 / 任务设定 / 副本挑战」四页 + 设置。

挂载入口是 ok-script 的 `config['my_app']`：框架建好 MainWindow 后会调用
`on_show_main_window(main_window)`（ok/__init__.py 里 `_create_main_window` 末尾），
我们在这里把自建页面加进侧栏、把不用的原生页面从侧栏摘掉并隐藏。

原生页面不删除、只摘栏 + 隐藏：它们的对象还在，框架内部（navigate_tab、show_task、
任务列表更新）偶尔仍会 switch_to 过去，所以另外挂一个 currentChanged 兜住，
一旦落到非白名单页面就弹回首页。这样既不留入口，也不会因为隐藏而炸掉框架逻辑。
"""

import logging

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QPainter

from ok import og

from src.ui import prefs

logger = logging.getLogger(__name__)

# 侧栏图标圆底。参照实现每个图标都垫一层白圆，选中项换成紫色圆底，
# 圆比图标本身大一圈（图标 18px，圆 30px），kit 只画单色线稿，所以垫在
# icon_label 的背景上。
_NAV_ON_CIRCLE = '#7467C4'
_NAV_WHITE_CIRCLE = '#FFFFFF'
_NAV_CIRCLE_SIZE = 30
_NAV_ROW_HEIGHT = 40          # 40 高配 30 圆的图标 → 上下各留 5px 白边
_NAV_CIRCLE_LEFT = (40 - 30) // 2   # 左白边与上下同宽（5px）
_NAV_ROW_SPACING = 2          # 行距 40+2=42，与参照实现的列表密度一致
_NAV_ICON = '#4F4B60'


def _install_nav_icon_colors() -> None:
    """让侧栏图标跟着选中态换色：未选中深灰线稿，选中纯白。

    ``NavItem._icon_pixmap`` 里颜色是 ``accent`` / ``text_secondary`` 二选一，
    kit 不对外暴露换色入口，所以替换一次该方法（幂等）。
    """
    from ok.ui.qt.kit import navigation as nav_kit

    if getattr(nav_kit.NavItem, '_etheria_colored', False):
        return

    def colored_pixmap(self, selected):
        source = self._icon_source
        color = '#FFFFFF' if selected else _NAV_ICON
        if isinstance(source, str):
            qicon = nav_kit.kit_icon(source, color, 1.7)
        elif self._tinted:
            qicon = nav_kit.tinted_icon(source, color)
        else:
            qicon = source
        return qicon.pixmap(nav_kit.QSize(18, 18), self.devicePixelRatioF())

    nav_kit.NavItem._icon_pixmap = colored_pixmap
    nav_kit.NavItem._etheria_colored = True


def _sync_nav_pills(nav) -> None:
    """每项图标垫圆底：平时白圆，选中换紫圆；圆比图标大一圈。"""
    from PySide6.QtCore import Qt

    _install_nav_icon_colors()
    radius = _NAV_CIRCLE_SIZE // 2
    for key in nav.keys():
        item = nav.item(key)
        label = getattr(item, 'icon_label', None)
        if label is None:
            continue
        if item.height() != _NAV_ROW_HEIGHT:
            item.setFixedHeight(_NAV_ROW_HEIGHT)
        if label.width() != _NAV_CIRCLE_SIZE:
            label.setFixedSize(_NAV_CIRCLE_SIZE, _NAV_CIRCLE_SIZE)
        # QLabel 默认左对齐，图标会贴在圆左侧；画画进圆必须居中对齐。
        if label.alignment() != Qt.AlignmentFlag.AlignCenter:
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout = item.layout()
        if layout is not None:
            margins = layout.contentsMargins()
            if margins.left() != _NAV_CIRCLE_LEFT:
                layout.setContentsMargins(_NAV_CIRCLE_LEFT, margins.top(),
                                          margins.right(), margins.bottom())
        if item.isChecked():
            label.setStyleSheet('background: {}; border-radius: {}px;'.format(
                _NAV_ON_CIRCLE, radius))
        else:
            label.setStyleSheet('background: {}; border-radius: {}px;'.format(
                _NAV_WHITE_CIRCLE, radius))
        item._refresh_icon()


class EtheriaApp:
    """`config['my_app'] = ['src.ui.app', 'EtheriaApp']` 时框架实例化它。"""

    def __init__(self, *args, **kwargs):
        self.window = None
        self.home = None
        self.report = None
        self.task_settings = None
        self.dungeon = None
        self.abyss = None
        self._redirecting = False

    # --- 框架回调 -----------------------------------------------------------------

    def on_show_main_window(self, main_window):
        self.window = main_window
        try:
            self._install(main_window)
        except Exception:
            logger.exception('安装自建页面失败，保留原生界面')

    # --- 安装 ---------------------------------------------------------------------

    def _install(self, window):
        from PySide6.QtGui import QColor
        from ok.ui.qt.MainWindow import SECTION_RUN
        from ok.ui.qt.kit import theme

        from src.ui import style as ui_style
        from src.ui.abyss_page import AbyssPage
        from src.ui.dungeon_page import DungeonPage
        from src.ui.home import HomePage
        from src.ui.report import ReportPage
        from src.ui.task_settings import TaskSettingsPage

        if self.home is not None:
            return  # 语言切换会重建窗口，已装过就等一下次重建

        # 主色换成 YES-BD2 的紫；窗口级样式（底色/侧栏胶囊）只能挂应用级，
        # 挂页面里匹配不到 QMainWindow 与侧栏。
        theme.set_accent(QColor('#7467C4'))
        ui_style.install_global()
        self.home = HomePage(window)
        self.report = ReportPage(window)
        self.task_settings = TaskSettingsPage(window)
        self.dungeon = DungeonPage(window)
        self.abyss = AbyssPage(window)
        self.home.goto_report = lambda: window.switch_to(self.report)
        self.task_settings.goto_dungeon = lambda: window.switch_to(self.dungeon)

        window.add_page(self.home, 'tasks', '首页')
        window.add_page(self.report, 'history', '今日报表')
        window.add_page(self.task_settings, 'pen', '任务设定')
        window.add_page(self.dungeon, 'gamepad', '副本挑战')
        window.add_page(self.abyss, 'bolt', '超异象狂潮')

        self._hide_native_pages(window)
        self._float_sidebar(window)
        self._style_sidebar(window)
        self._fuse_title_bar(window)
        self._install_brand(window)
        self._strip_sidebar_extra(window)
        self._install_nav_badges(window)

        window.stack.currentChanged.connect(self._on_current_changed)
        window.switch_to(self.home)

    def _float_sidebar(self, window):
        """把侧栏从 body 里拎出来，改成贴顶的全高面板。

        YES-BD2 的做法是把侧栏插进窗口最外层水平布局（``install.py:134``
        ``window.hBoxLayout.insertWidget(0, self.sidebar)``），标题栏再
        ``raise_()`` 浮上去、只留按钮，于是侧栏天然占满窗口全高。
        3.x 的主窗口是「标题栏 + body」的垂直结构，没有那层水平布局，
        所以这里直接改父级 + 绝对定位，效果等价：侧栏从 y=0 贯通到底，
        body 让出宽度给内容区。
        """
        body = getattr(window, 'body', None)
        nav = getattr(window, 'navigation', None)
        if body is None or nav is None:
            return
        if getattr(nav, '_etheria_standalone', False):
            return
        side_width = nav.width() or 216

        nav.setParent(window)
        nav._etheria_standalone = True

        layout = body.layout()
        if layout is not None:
            # 左让开「10px 外边距 + 侧栏宽 + 10px 间隙」，上 0（侧栏已贴顶），
            # 右 0（滚动条自己贴边）。
            layout.setContentsMargins(side_width + 20, 0, 0, 0)

        inset = 10

        def _place():
            width = nav.width() or side_width
            # 侧栏是浮在底色上的圆角面板：四周各留 10px，四角 20px 圆角。
            nav.setGeometry(inset, inset, width,
                            max(0, window.height() - inset * 2))
            nav.raise_()

        _place()

        # MainWindow 没有可覆写的 resizeEvent（PySide 的虚函数只看类级定义，
        # 给实例塞一个同名属性不会被 C++ 回调到），所以用轻量定时器跟随窗口尺寸。
        follow = QTimer(window)
        follow.setInterval(120)

        def _follow():
            if (nav.height() != max(0, window.height() - inset * 2)
                    or nav.y() != inset):
                _place()

        follow.timeout.connect(_follow)
        follow.start()
        nav._etheria_follow = follow

    def _fuse_title_bar(self, window):
        """标题栏与底色融合。

        ``TitleBar`` 自己有 ``paintEvent``（内部用 ``theme.background('layer')``
        画圆角底板），改 QSS 背景对它无效，只能把这段绘制替掉：不再画底，
        露出窗口底色。三个窗口按钮与标题文字是子控件，各自照常绘制。
        """
        bar = getattr(window, 'title_bar', None)
        if bar is None:
            return
        # 标题栏里只留右侧三个窗口按钮：图标、标题、版本徽章都收掉。
        # 品牌信息挪到侧栏顶部（``_install_brand``），标题栏留给窗口拖动。
        for name in ('icon_label', 'title_label', 'badge_label'):
            child = getattr(bar, name, None)
            if child is not None:
                child.hide()
        from ok.ui.qt.kit import theme as kit_theme
        from ok.ui.qt.kit.window import TitleBar
        from src.ui import style as ui_style

        # 两条路一起走：换掉 paintEvent 之外，再让 ``theme.background('layer')``
        # 对标题栏返回全透明——paintEvent 里有 ``alpha()==0 就 return`` 的短路，
        # 这是唯一不依赖 PySide 运行时重绑虚函数的稳法。
        if not getattr(TitleBar, '_etheria_fused', False):

            def fused_paint(self, _event):
                """整条铺窗口底色（淡紫 #F4F3F9）。

                侧栏四周留的 10px 边距、以及左上角那块，露出的都应该是窗口
                底色本身。以前这里把左侧刷成侧栏色（#EEECF6），那块就比周围
                深一档，看起来像多刷了一块紫；整条统一成底色才对。
                """
                painter = QPainter(self)
                painter.fillRect(0, 0, self.width(), self.height(),
                                 QColor(ui_style.WINDOW_BG))
                painter.end()

            TitleBar.paintEvent = fused_paint
            TitleBar._etheria_fused = True
        if not getattr(kit_theme, '_etheria_flat_layer', False):
            original = kit_theme.background

            def background(name: str = 'window'):
                if name == 'layer':
                    return QColor(0, 0, 0, 0)
                if name == 'window':
                    # 右侧内容区的底色就是这一层：kit 的 token 是中性的
                    # ``#F7F7F8``，retint 只能改 QSS、改不到这个 QColor，
                    # 所以在这里按淡紫底返回。
                    return QColor(ui_style.WINDOW_BG)
                return original(name)

            kit_theme.background = background
            kit_theme._etheria_flat_layer = True
        bar.update()

    def _install_brand(self, window):
        """侧栏顶部的品牌位：应用名 + 一行副标题。

        参照实现侧栏第一块不是导航项而是产品标识，这里补上，并让它随侧栏
        一起收窄（收起时只留图标栏，品牌文字会被 ``set_compact`` 连带隐藏）。
        """
        nav = getattr(window, 'navigation', None)
        if nav is None or getattr(nav, '_etheria_brand', None) is not None:
            return
        from PySide6.QtWidgets import QVBoxLayout, QWidget

        from ok.ui.qt.kit import Label

        box = QWidget()
        box.setObjectName('brand_box')
        column = QVBoxLayout(box)
        column.setContentsMargins(10, 2, 10, 10)
        column.setSpacing(2)
        name = Label('伊瑟', 'title', box)
        name.setObjectName('brand_name')
        sub = Label('Etheria 自动化', 'caption', box)
        sub.setObjectName('brand_sub')
        column.addWidget(name)
        column.addWidget(sub)
        board = getattr(nav, '_sections_layout', None)
        if board is not None:
            board.insertWidget(0, box)
        nav._etheria_brand = box

    def _strip_sidebar_extra(self, window):
        """侧栏底部只留导航（对齐 YES-BD2）：启动按钮、收起按钮、状态卡都不摆。

        启动走 F9 热键与首页那颗按钮，侧栏不再重复一份。
        """
        nav = getattr(window, 'navigation', None)
        if nav is None:
            return
        bar = getattr(window, 'run_bar', None)
        button = getattr(bar, 'executor_button', None) if bar is not None else None
        if button is not None:
            button.hide()
        if bar is not None:
            bar.hide()
        collapse = getattr(nav, 'collapse_button', None)
        if collapse is not None:
            collapse.hide()
        status = getattr(nav, '_etheria_status', None)
        if status is not None:
            status.hide()

    def _install_nav_badges(self, window):
        """导航项右侧的数字角标。

        框架自带的 ``set_badge`` 只会亮一个 7px 圆点，不能显示数量；参照实现
        每项尾部带计数，这里自建一个 QLabel 挂在项内布局末尾。
        """
        nav = getattr(window, 'navigation', None)
        if nav is None:
            return
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QLabel

        for key in nav.keys():
            item = nav.item(key)
            if item is None or getattr(item, '_etheria_badge', None) is not None:
                continue
            label = QLabel('', item)
            label.setObjectName('nav_badge')
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.hide()
            layout = item.layout()
            if layout is not None:
                layout.addWidget(label, 0, Qt.AlignmentFlag.AlignVCenter)
            item._etheria_badge = label
        self._badge_timer = QTimer(window)
        self._badge_timer.timeout.connect(self._refresh_nav_badges)
        self._badge_timer.start(3000)
        self._refresh_nav_badges()

    @staticmethod
    def _nav_key(page):
        """侧栏 key 就是页面的 objectName —— ``MainWindow.add_page`` 第 296-299 行
        用它注册，不是调用时传的那个字符串。"""
        return page.objectName() if page is not None else ''

    def _badge_values(self):
        values = {}
        today = []
        try:
            from src.tasks import run_log
            today = run_log.entries(0)
            values[self._nav_key(self.report)] = len(today)
        except Exception:
            logger.debug('读取今日报表条数失败')
        from src.ui import one_key
        tasks = one_key.tasks()
        total = len(tasks)
        if total:
            values[self._nav_key(self.task_settings)] = '{}/{}'.format(
                self._one_key_done(tasks, today), total)
        try:
            values[self._nav_key(self.dungeon)] = len(getattr(self.dungeon, 'queue', []) or [])
        except Exception:
            logger.debug('读取副本队列条数失败')
        return values

    @staticmethod
    def _one_key_done(tasks, today):
        """今天已经跑完的一键任务数：按任务名去重，历史名也算（改名前的记录）。"""
        names = set()
        for task in tasks:
            name = getattr(task, 'name', '')
            if not name:
                continue
            names.add(name)
            try:
                names.update(prefs.history_names(name))
            except Exception:
                pass
        if not names:
            return 0
        try:
            from src.tasks import run_log
            status = getattr(run_log, 'DONE', 'done')
        except Exception:
            return 0
        return len({entry.get('task') for entry in today
                    if isinstance(entry, dict) and entry.get('status') == status
                    and entry.get('task') in names})

    def _refresh_nav_badges(self):
        nav = getattr(self.window, 'navigation', None)
        if nav is None:
            return
        values = self._badge_values()
        for key, label in list(getattr(nav, '_items', {}).items()):
            badge = getattr(label, '_etheria_badge', None)
            if badge is None:
                continue
            count = values.get(key)
            if not count:
                badge.hide()
                continue
            badge.setText(str(count))
            badge.show()

    def _style_sidebar(self, window):
        """侧栏自带一份样式表（框架 ``kit_theme.install`` 挂的），控件级样式表
        优先于应用级，所以窗口那段必须再挂一份到侧栏本身，白胶囊才盖得住。"""
        nav = getattr(window, 'navigation', None)
        if nav is None:
            return
        from ok.ui.qt.kit import theme

        from src.ui import style as ui_style

        def apply_sidebar(*_args):
            nav.setStyleSheet(ui_style.app_stylesheet() + ui_style.build_sidebar())
            _sync_nav_pills(nav)

        theme.changed.connect(apply_sidebar)
        apply_sidebar()

        for key in nav.keys():
            item = nav.item(key)
            if item is not None and not getattr(item, '_etheria_pill_bound', False):
                item.toggled.connect(lambda _checked, w=nav: _sync_nav_pills(w))
                item._etheria_pill_bound = True

    def _allowed(self, widget):
        return widget is not None and widget in (self.home, self.report, self.task_settings,
                                                self.dungeon, self.abyss,
                                                getattr(self.window, 'setting_tab', None))

    def _hide_native_pages(self, window):
        """摘掉除自建五页 + 设置以外的所有侧栏项，页面本体隐藏但保留。"""
        keep = {id(page) for page in (self.home, self.report, self.task_settings,
                                     self.dungeon, self.abyss)}
        setting = getattr(window, 'setting_tab', None)
        for key, page in list(window._pages.items()):
            if id(page) in keep or page is setting:
                continue
            try:
                window.navigation.remove_item(key)
            except Exception:
                logger.debug('remove nav item failed: %s', key)
            page.hide()

    def _on_current_changed(self, index):
        """框架自己 switch 到被隐藏的页面时，弹回首页。"""
        window = self.window
        if window is None or self._redirecting:
            return
        widget = window.stack.widget(index)
        if self._allowed(widget):
            return
        self._redirecting = True
        QTimer.singleShot(0, self._bounce_back)

    def _bounce_back(self):
        try:
            if self.window is not None and self.home is not None:
                self.window.switch_to(self.home)
        finally:
            self._redirecting = False
