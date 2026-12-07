"""回主界面：失败、卡住、被弹窗顶出来之后，一级一级往主界面退。

为什么不是「按一次 Esc 就算回去」：卡住的画面什么都有——结算页、活动页、副本列表、
浮窗叠在主城上、二次确认框。只认一条退路，就会停在那儿等超时（S21/S50 都是这个形状）。

分级顺序（每一步都要「看到画面变了」才继续，没变就升级到下一级）：

1. 关弹窗（按弹窗自己的取消/关闭文案）；
2. 左上返回箭头（多按几次：列表页退一层、关卡页退一层）；
3. 游戏热键回主界面；
4. Esc（最多 ESCAPE_STEPS_MAX 次）；
5. 右上角主界面按钮。

连续 RECOVERY_ATTEMPTS 轮都没能确认主界面，就停下来报「回不去」，让外壳把现场留下。

本模块只出「该按什么」和「按完变没变」，点击由基类执行——所以它是纯逻辑，可以单测。
出处：YES-BD2 src/tasks/recovery.py（757 行）。
"""

# 最多尝试几轮
RECOVERY_ATTEMPTS = 10
# 认不出的画面先等多久再看（可能是加载/转场）
UNKNOWN_SETTLE_SECONDS = 1.0
# 退回一轮后等多久再看 / 最多等多久
BACK_HOME_POLL_SECONDS = 1.5
BACK_HOME_WAIT_SECONDS = 4.5
# 左上返回箭头的相对位置（1920×1080 参考系）
BACK_BUTTON_POINT = (150 / 1920.0, 50 / 1080.0)
# 退回一次，画面亮度 p99 变化超过这个值才算「换页了」
TRANSITION_P99_MAX = 70.0
# Esc 最多几次
ESCAPE_STEPS_MAX = 3
# 返回按了几次还没动，就改用回主界面热键
BACK_MOVES_BEFORE_HOME_KEY = 2
# 右上角主界面按钮最多几次
TOP_RIGHT_HOME_PRESSES_MAX = 2

BACK = 'back'
HOME_KEY = 'home-key'
ESCAPE = 'escape'
TOP_RIGHT_HOME = 'top-right-home'
POPUP = 'popup'


def back_moved(before, after, threshold=TRANSITION_P99_MAX):
    """返回按下去之后画面有没有真的换页。缺帧算「没动」，让上层升级退路。"""
    if before is None or after is None:
        return False
    a = before.reshape(-1)
    b = after.reshape(-1)
    if a.shape != b.shape:
        return True
    try:
        import numpy as np
        return abs(float(np.percentile(a, 99)) - float(np.percentile(b, 99))) > threshold
    except Exception:
        return True


def steps(escapes=ESCAPE_STEPS_MAX, backs=BACK_MOVES_BEFORE_HOME_KEY,
          top_right=TOP_RIGHT_HOME_PRESSES_MAX, with_popup=True):
    """出一份退路清单：先弹窗、再返回、再热键、再 Esc、最后右上按钮。

    调用方每执行一步就看「画面变没变 / 是不是主界面」，变了就从头再来。
    """
    plan = []
    if with_popup:
        plan.append(POPUP)
    plan.extend([BACK] * max(1, int(backs)))
    plan.append(HOME_KEY)
    plan.extend([ESCAPE] * max(0, int(escapes)))
    plan.extend([TOP_RIGHT_HOME] * max(0, int(top_right)))
    return plan


def is_home(seen_home):
    """外壳的唯一判据：主界面确认了才算到了。"""
    return bool(seen_home)


class Attempts:
    """记录「第几轮、连续几次没动」，避免同一个动作无限重复。"""

    def __init__(self, limit=RECOVERY_ATTEMPTS):
        self.limit = int(limit)
        self.rounds = 0
        self.still = 0

    def next_round(self):
        self.rounds += 1
        return self.rounds <= self.limit

    def moved(self):
        self.still = 0

    def stuck(self):
        self.still += 1
        return self.still

    def exhausted(self):
        return self.rounds >= self.limit

    def why(self):
        return f'退路走完 {self.rounds} 轮仍未回到主界面'
