"""伊瑟场景状态。

只保留三个我们真正会判断的状态，避免任务各自去猜当前在哪：
- capture_ready：截图链路是否就绪（任务能否开始的前提）
- main_ready：是否停在可操作的主界面
- in_battle：是否处于战斗流程中（用于超时/中断判定）
"""

from ok import BaseScene


class EtheriaScene(BaseScene):

    def __init__(self):
        super().__init__()
        self._capture_ready = False
        self._main_ready = False
        self._in_battle = False

    def reset(self):
        self._capture_ready = False
        self._main_ready = False
        self._in_battle = False

    def capture_ready(self):
        return self._capture_ready

    def set_capture_ready(self, ready):
        self._capture_ready = bool(ready)

    def main_ready(self):
        return self._main_ready

    def set_main_ready(self, ready):
        self._main_ready = bool(ready)

    def in_battle(self):
        return self._in_battle

    def set_in_battle(self, in_battle):
        self._in_battle = bool(in_battle)

    def health_snapshot(self):
        return {
            'capture_ready': self._capture_ready,
            'main_ready': self._main_ready,
            'in_battle': self._in_battle,
        }
