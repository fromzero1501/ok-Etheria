"""三个自建页面共用的壳：页标题 + 可滚动内容区 + 定时刷新。

子类只写：

    def build(self):      # 首次显示时构建内容，只调一次
    def refresh(self):    # 每次显示/定时器触发时刷新状态

延时构建是刻意的：窗口构造阶段建三个页会把首屏拖慢，所以内容等到第一次显示才建。
"""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from ok.ui.qt.kit import show_toast
from ok.ui.qt.kit.labels import Label
from ok.ui.qt.kit.theme import theme

from src.ui.style import install_extra, install_shadows

import logging


class EtheriaPage(QWidget):
    """带标题、滚动内容区和可选自动刷新的页面基类。"""

    def __init__(self, title: str, subtitle: str = '', parent=None, object_name: str = None):
        super().__init__(parent)
        if object_name:
            self.setObjectName(object_name)
        self._built = False
        self._timer = None

        self.header = QWidget(self)
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(12)
        text_column = QVBoxLayout()
        text_column.setContentsMargins(0, 0, 0, 0)
        text_column.setSpacing(4)
        self.title_label = Label(title, 'display', self.header)
        self.subtitle_label = Label(subtitle or '', 'secondary', self.header, word_wrap=True)
        self.subtitle_label.setVisible(bool(subtitle))
        text_column.addWidget(self.title_label)
        text_column.addWidget(self.subtitle_label)
        header_layout.addLayout(text_column, 1)
        self.header_extra = QHBoxLayout()
        self.header_extra.setContentsMargins(0, 0, 0, 0)
        self.header_extra.setSpacing(8)
        self.header_extra.addStretch(1)
        header_layout.addLayout(self.header_extra, 0)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        contents = QWidget()
        contents.setObjectName('scrollContents')
        self.column = QVBoxLayout(contents)
        self.column.setContentsMargins(0, 10, 20, 36)
        self.column.setSpacing(18)
        self.scroll.setWidget(contents)
        # 标题跟着内容一起滚：参照实现的页头本来就在滚动区里，固定在上面
        # 会在滚动时把内容挤成两截。
        self.column.insertWidget(0, self.header)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 12, 0, 0)
        layout.setSpacing(16)
        layout.addWidget(self.scroll, 1)
        theme.install(self)
        install_extra(self)
        self._style_scrollbar()
        # 背景一律交给窗口底色：QScrollArea 的 viewport 默认拿 palette 的
        # Window 色（kit 里是 #F7F7F8）自绘，留着会在内容区露出与底色不同的
        # 浅灰，卡片之间的间隙就变不干净。
        self.setAutoFillBackground(False)
        # QSS 的 background 只对开了 WA_StyledBackground 的 QWidget 生效；
        # 不开的话 Qt 仍用 palette 画底，页面里就留一块 #F7F7F8。
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.scroll.setAutoFillBackground(False)
        self.scroll.viewport().setAutoFillBackground(False)
        contents.setAutoFillBackground(False)

    # --- 给子类用 -----------------------------------------------------------------

    def set_subtitle(self, text: str) -> None:
        self.subtitle_label.setText(text or '')
        self.subtitle_label.setVisible(bool(text))

    def total_width(self) -> int:
        """内容区可用宽度，用于按比例分配卡片宽度。"""
        width = self.scroll.viewport().width() if self.scroll is not None else 0
        return max(360, width - 8)

    def show_toast(self, message: str, title: str = None, tone: str = 'neutral'):
        """在窗口顶部弹一条提示。"""
        return show_toast(self, message, title=title, tone=tone)

    def log_warning(self, message: str) -> None:
        logging.getLogger('EtheriaUI').warning(message)

    def set_refresh_interval(self, milliseconds: int) -> None:
        if milliseconds <= 0:
            if self._timer is not None:
                self._timer.stop()
                self._timer = None
            return
        if self._timer is None:
            self._timer = QTimer(self)
            self._timer.timeout.connect(self.refresh)
        self._timer.start(milliseconds)

    def build(self) -> None:
        """子类在此构建内容。"""

    def refresh(self) -> None:
        """子类在此刷新状态。"""

    # --- Qt 生命周期 ---------------------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        if not self._built:
            self._built = True
            self.build()
            # 卡片是 build() 时才创建的，投影必须在它之后挂，否则一个都挂不上。
            install_shadows(self)
        self.refresh()
        if self._timer is not None:
            self._timer.start()

    def hideEvent(self, event):
        if self._timer is not None:
            self._timer.stop()
        super().hideEvent(event)

    def _style_scrollbar(self):
        """滚动条：照搬参照实现的规则（6px 宽、实色手柄、两端无箭头）。

        参照把它挂在 ``QScrollArea`` 自己身上（``run_confirm.py:268``），因为
        页面级样式表会被 ``theme.install`` 的整表覆盖，滚动条随后退回 Fusion
        默认样式（12px 宽、带箭头）。这里同样单独挂一份，保证生效。
        """
        self.scroll.setStyleSheet(
            'QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }'
            ' QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }'
            ' QScrollBar::handle:vertical { background: #8A8A8F; border-radius: 2px;'
            ' margin: 0 3px; min-height: 40px; }'
            ' QScrollBar::add-line, QScrollBar::sub-line { height: 0; }'
            ' QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }'
        )