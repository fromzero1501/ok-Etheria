"""页面级样式补充。

ok-script 的 kit 只给控件上基础样式，页面想要更大圆角、卡片阴影占位、
进度条与勾选圆这种细节，就只能在它生成的样式表后面再叠一段。
叠上去的必须跟着主题一起重建，否则切深浅色时会被 kit 覆写掉，
所以这里接 ``theme.changed``，每次都重新拼一遍。

几何口径参照 YES-BD2 的 ``src/ui/shell/theme.py``：

* 卡片圆角 20（``SHAPES['card']``），内嵌容器 14（``SHAPES['inset']``）；
* 卡片不画重描边，只用一条 6% 的 hairline 勾边（原版靠阴影浮起，
  QSS 画不了阴影，用 hairline 代替，阴影留给控件层）；
* 中文 20px 以下不加粗（``BOLD_MIN_PX = 20``），所以小字一律 400/500；
* 间距走 4 的倍数：4 / 8 / 12 / 16。
"""

import weakref

from PySide6.QtGui import QColor

from ok.ui.qt.kit import theme

# 原版 SHAPES / SIZES 里与本项目相关的部分。
CORNER_CARD = 20
CORNER_INSET = 14
CORNER_SMALL = 8

# 参照实现（YES-BD2）的窗口底色与侧栏底色。kit 的 LIGHT_TOKENS 里 window 是
# 中性灰 #F7F7F8，比这版淡紫底低一档色相，整页看上去就"发白"。
WINDOW_BG = "#F4F3F9"
SIDEBAR_BG = "#EEECF6"

_TEMPLATE = """
/* 卡片本体（白底 + 圆角 + 投影）由 bd_widgets.Card 在 paintEvent 里自绘。
   这里再写 background 会让矩形白底从圆角外侧露出，形成一圈「白边」，
   所以卡片相关的 QSS 背景一律留空——谁绘制谁负责。 */
QFrame#hero_card, QFrame#metric_card, QFrame#task_tile, QFrame#log_card {{
    background: transparent;
    border: 0;
}}
QFrame#inset_panel {{
    background: {inset_fill};
    border: 0;
    border-radius: {corner_inset}px;
}}
QLabel#icon_badge {{
    background: {accent_soft};
    border-radius: {corner_small}px;
}}
QLabel#tile_check {{
    background: transparent;
    border: 1.5px solid {border_strong};
    border-radius: 11px;
    color: transparent;
    font-size: 11px;
    font-weight: 500;
}}
QFrame#task_tile[state="on"] QLabel#tile_check,
QFrame#task_tile[state="running"] QLabel#tile_check {{
    background: {accent};
    border-color: {accent};
    color: #FFFFFF;
}}
QLabel#ring_value {{
    color: {text};
    font-size: 21px;
    font-weight: 700;
}}
QProgressBar#meter {{
    background: {control_hover};
    border: 0;
    border-radius: 3px;
    min-height: 6px;
    max-height: 6px;
}}
QProgressBar#meter::chunk {{
    background: {accent};
    border-radius: 3px;
}}
QLabel#hero_title {{
    color: {text};
    font-size: 30px;
    font-weight: 700;
}}
QLabel#hero_meta {{
    color: {text_secondary};
    font-size: 13px;
    font-weight: 400;
}}
QLabel#log_text {{
    color: {text_tertiary};
    font-size: 12px;
    font-weight: 400;
}}
QLabel#legend_text {{
    color: {text_tertiary};
    font-size: 12px;
    font-weight: 400;
}}
QLabel#log_note {{
    color: {text_secondary};
    font-size: 12px;
    font-weight: 400;
}}
/* 页面滚动区透明，窗口底色才透得上来。只在这里写：侧栏内部也有 QScrollArea，
   同一条规则放应用级会把侧栏项一起刷透明，白胶囊就再也看不见。 */
QScrollArea {{
    background: transparent;
    border: 0;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}
/* kit 给按钮的上下 padding 与固定行高叠加时会切掉中文字的下沿（「开始」的
   「始」少了半截），这里把纵向 padding 归零，垂直居中交给布局。 */
QPushButton {{
    padding-top: 0px;
    padding-bottom: 0px;
}}
/* 滚动条：参照实现用的是 qfluentwidgets 的 ScrollArea，滚动条是一条 3px 的
   浮条贴在右缘（内容边距 28px 让开它）。QScrollArea 做不到 overlay，就把
   条本身压到 4px、去掉两端箭头与轨道，贴边后视觉一致。 */
QScrollBar:vertical {{
    background: transparent;
    width: 4px;
    margin: 0px;
    border: 0px;
}}
QScrollBar::handle:vertical {{
    background: rgba(31, 29, 41, 0.32);
    border-radius: 2px;
    min-height: 28px;
}}
QScrollBar::handle:vertical:hover {{
    background: rgba(31, 29, 41, 0.48);
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
    background: transparent;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 4px;
    margin: 0px;
    border: 0px;
}}
QScrollBar::handle:horizontal {{
    background: rgba(31, 29, 41, 0.32);
    border-radius: 2px;
    min-width: 28px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
    background: transparent;
}}
"""

# 窗口级样式：底色、侧栏、导航项。
#
# 这段必须挂到 QApplication 上，不能跟着页面走——页面自己的样式表只作用于
# 它那棵子树，`QMainWindow` 与侧栏都在子树外，挂页面里一条都匹配不上。
_GLOBAL_TEMPLATE = """
QMainWindow {{
    background: {page_bg};
}}
QWidget#kitSidebar {{
    background: {side_bg};
    border: 0;
    border-radius: {corner_card}px;
}}
/* 侧栏选中项走 build_sidebar()：那组规则只挂侧栏，才不会波及页面里的按钮。 */
"""

# 侧栏项：只在侧栏子树里生效。
_SIDEBAR_TEMPLATE = """
QPushButton {{
    background: transparent;
    border: 0;
    border-radius: 12px;
}}
QPushButton:hover {{
    background: {nav_hover};
}}
QPushButton:checked {{
    background: {nav_on};
}}
"""


def _hex(color) -> str:
    return color.name()


def _rgba(color, alpha: float) -> str:
    return f'rgba({color.red()}, {color.green()}, {color.blue()}, {alpha})'


def _retint(css: str) -> str:
    """把 kit 的中性灰窗底色换成淡紫底。

    ``theme.tokens()`` 每次都从 ``LIGHT_TOKENS`` 复制一份返回，改不了原表；
    所以只能在生成好的样式表上做定点替换，大小写两种写法都要覆盖。
    """
    old = theme.color('window').name()
    for source in (old, old.upper(), old.lower()):
        css = css.replace(source, WINDOW_BG)
    return css


_SIDEBAR_EXTRA = """
QLabel#brand_name {{
    color: {text};
    font-size: 20px;
    font-weight: 600;
}}
QLabel#brand_sub {{
    color: {text_tertiary};
    font-size: 11px;
    font-weight: 400;
}}
QFrame#side_status {{
    background: {surface};
    border: 1px solid {hair};
    border-radius: {corner_inset}px;
}}
QLabel#side_status_title {{
    color: {text};
    font-size: 12px;
    font-weight: 600;
}}
QLabel#side_status_sub {{
    color: {text_tertiary};
    font-size: 11px;
    font-weight: 400;
}}
QLabel#nav_badge {{
    color: {text_tertiary};
    font-size: 12px;
    font-weight: 500;
}}
"""


def app_stylesheet() -> str:
    """应用级样式表：kit 主题 + 窗底色改写 + 窗口/侧栏规则 + BD2 属性样式。

    最后那段 ``bd_theme.style_sheet()`` 是按**属性**驱动的（``QLabel[role]``、
    ``QPushButton[kind]``、``QFrame[card]``），只有打了对应属性的控件才受它管，
    不影响沿用 objectName 的旧规则。
    """
    from src.ui import bd_theme

    return _retint(theme.stylesheet()) + build_global() + bd_theme.style_sheet()


def build() -> str:
    accent = theme.accent()
    soft = accent.lighter(100)
    soft.setAlphaF(0.13)
    edge = accent.lighter(100)
    edge.setAlphaF(0.35)
    tokens = theme.tokens()
    ink = QColor(tokens['text'])
    return _TEMPLATE.format(
        surface=tokens['surface'],
        surface_alt=tokens['surface_alt'],
        border_strong=tokens['border_strong'],
        control_hover=tokens['control_hover'],
        text=tokens['text'],
        text_secondary=tokens['text_secondary'],
        text_tertiary=tokens['text_tertiary'],
        hair=_rgba(ink, 0.06),
        hair2=_rgba(ink, 0.14),
        inset_fill=tokens['surface_alt'],
        accent=_hex(accent),
        accent_soft=_rgba(soft, soft.alphaF()),
        accent_edge=_rgba(edge, edge.alphaF()),
        corner_card=CORNER_CARD,
        corner_inset=CORNER_INSET,
        corner_small=CORNER_SMALL,
    )


def build_global() -> str:
    """窗口级样式：底色、侧栏圆角、导航项胶囊。"""
    tokens = theme.tokens()
    ink = QColor(tokens['text'])
    dark = QColor(tokens['window']).lightness() < 128
    # 原版 LIGHT.bg = #F4F3F9、LIGHT.side = #EEECF6；深色沿用框架自己的 token。
    return _GLOBAL_TEMPLATE.format(
        page_bg='#16151D' if dark else '#F4F3F9',
        side_bg=tokens['sidebar'] if dark else '#EEECF6',
        nav_on=tokens['surface'] if dark else '#FFFFFF',
        nav_hover=_rgba(ink, 0.04),
        corner_card=CORNER_CARD,
    )


def build_sidebar() -> str:
    """侧栏项样式：白色胶囊。

    只能挂在侧栏自己身上——用 ``QPushButton`` 选择器限定在侧栏子树里，
    放应用级会把页面里的所有按钮一起刷白。``NavItem`` 这类名字作选择器
    在 PySide 里匹配不稳，基类选择器反而可靠。
    """
    tokens = theme.tokens()
    ink = QColor(tokens['text'])
    dark = QColor(tokens['window']).lightness() < 128
    base = _SIDEBAR_TEMPLATE.format(
        nav_on=tokens['surface'] if dark else '#FFFFFF',
        nav_hover=_rgba(ink, 0.04),
    )
    return base + _SIDEBAR_EXTRA.format(
        text=tokens['text'],
        text_tertiary=tokens['text_tertiary'],
        surface=tokens['surface'],
        hair=_rgba(ink, 0.06),
        corner_inset=CORNER_INSET,
    )


def install_global() -> None:
    """把窗口级样式挂到 QApplication，并跟随主题重建。

    本模块的 ``install_extra`` 是挂在每个页面上的；页面样式表只影响它自己的
    子树，窗口底色与侧栏都在外面，所以这两类规则必须走应用级。
    """
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        return

    def apply_global(*_args):
        app.setStyleSheet(app_stylesheet())
        # palette 不受 QSS 影响：没开 WA_StyledBackground 的 QWidget 仍按
        # ``QPalette.Window`` 填底，kit 给的是中性灰 #F7F7F8，页面里就会
        # 透出一层"发白偏青"的底。把这两个角色改成窗口底色，所有兜底绘制
        # （QStackedWidget / ContentLayer 子级 / 未命名容器）才会是淡紫。
        from PySide6.QtGui import QColor as _QColor, QPalette

        palette = app.palette()
        palette.setColor(QPalette.ColorRole.Window, _QColor(WINDOW_BG))
        palette.setColor(QPalette.ColorRole.Base, _QColor(WINDOW_BG))
        app.setPalette(palette)

    theme.changed.connect(apply_global)
    apply_global()


def install_extra(root) -> None:
    """在 kit 样式表后面追加本项目的补充样式，并跟随主题重建。"""

    ref = weakref.ref(root)

    def apply_style(*_args):
        target = ref()
        if target is None:
            return
        # 只给页面根加一条匹配它自己的规则：页面背景必须透明，
        # 否则 kit 给的 QWidget 底色（#F7F7F8）会盖住窗口的 #F4F3F9。
        name = target.objectName()
        own = '\n#{} {{ background: transparent; }}\n'.format(name) if name else ''
        target.setStyleSheet(_retint(theme.stylesheet()) + build() + own)
        install_shadows(target)

    theme.changed.connect(apply_style)
    apply_style()


_CARD_NAMES = ('hero_card', 'metric_card', 'task_tile', 'log_card')


def install_shadows(root) -> None:
    """投影已由 ``bd_widgets.Card`` 自己在 paintEvent 里画（8 层渐扩圆角）。

    这里保留空实现只为兼容旧调用点：``QGraphicsDropShadowEffect`` 挂在 QWidget 上
    会被裁在控件 rect 内，本体铺满时完全看不见（实测左右两侧零渐变），
    再挂一层只会白费绘制。
    """
    return
