"""伊瑟通用任务基类：只放「读屏 + 点击 + 回主界面」这类原语，不放具体业务。

坐标一律用 0–1 相对值（框架按窗口尺寸换算），文字匹配一律用正则（框架对 str 是精确相等，
对 re.Pattern 才做 search，所以这里统一 compile）。
"""

import re
import time

import numpy as np

from ok import CannotFindException, TaskDisabledException
from ok.task.task import BaseTask

# ---------------- 兜底原语用到的阈值（参考 YES-BD2 screen_unchanged.py / claim_page.py） ----------------
# 1/8 灰度缩略的均值差：≥ 它就算换了画面；取不到帧 / 形状不同一律算「变了」，不让调用方靠猜放弃
FRAME_CHANGE_MIN_DIFF = 8.0
# 局部 ROI 缩略的单格最大差：≥ 它就算这一块变了（比整屏均值更灵敏，用于「点完这页有没有动」）
CHANGE_CELL_DELTA = 24.0
# 按一下之后等确认的窗口、补按前的间隔、轮询间隔
PRESS_CONFIRM_TIMEOUT = 3.0
PRESS_RETRY_AFTER = 1.5
PRESS_POLL = 0.25


def small_screen(frame):
    """1/8 采样的灰度图；没有画面时返回 None。"""
    if frame is None or getattr(frame, 'size', 0) == 0 or getattr(frame, 'ndim', 0) < 2:
        return None
    if frame.ndim == 2:
        return frame[::8, ::8].astype(np.float32)
    return frame[::8, ::8, :3].mean(axis=2)


def screen_changed(before, after):
    """after 是不是另一屏画面。不知道（缺帧/尺寸不同）一律算「变了」。"""
    if before is None or after is None or before.shape != after.shape:
        return True
    return float(np.abs(before - after).mean()) >= FRAME_CHANGE_MIN_DIFF

# 主界面判定：底部导航
MAIN_TEXTS = ('主线', '挑战', '超链协会', '竞技之域')
# 主城底栏文案分两组：认主城必须两组各命中一个。左下【模拟战】聊天栏会滚出「主线」「挑战」，
# 只用一组「任一命中」会被聊天点成主城（stalls.md S12 / pitfalls #20）。
MAIN_TEXTS_GROUP_A = ('超链协会', '超链终端', '异格者')
MAIN_TEXTS_GROUP_B = ('竞技之域', '挑战', '主线')
# 这些页面即使掉进底栏区也不许当主城
MAIN_EXCLUDE = ('赛季剩余', '周结算', '请选择挑战对手')

# 通用关闭类按钮
CLOSE_TEXTS = ('知道了', '关闭', '取消', '跳过')

# 区域（0–1 相对坐标）
FULL_AREA = (0.0, 0.0, 1.0, 1.0)
BOTTOM_NAV = (0.0, 0.85, 1.0, 1.0)
# 主城判定必须再收紧：竞技场大厅右下角的「挑战」按钮文字落在 y≈0.87，会被 BOTTOM_NAV 命中，
# 导致把大厅误判成主城（竞技场任务收尾曾因此停在竞技场大厅）。主城底栏文字实际在 y≈0.95 以下。
BOTTOM_NAV_STRICT = (0.0, 0.90, 1.0, 1.0)
TAB_AREA = (0.02, 0.02, 0.98, 0.30)
RIGHT_BOTTOM = (0.55, 0.70, 1.0, 1.0)

# ---------------- 可选确认框（所有战斗 / 套预设入口共用） ----------------
# 弹窗是居中款式，红色「确定」按钮位置一致（取消在左、确定在右）
POPUP_CONFIRM_BTN = (0.577, 0.605)
POPUP_CONFIRM_AREA = (0.48, 0.56, 0.68, 0.68)
# 观察窗口：出现就点「确定」，等不到就立刻继续（不做固定长等待）
POPUP_WAIT = 4.0

# 点「战斗 / 前往挑战」后可能弹：源器或智壳空位未装载，是否确定进入战斗
BATTLE_POPUP_TEXTS = ('源器或智壳空位未装载', '是否确定进入战斗')
# 点预设「使用」后可能弹：该预设中的配装已被其他角色装备，是否继续使用
PRESET_POPUP_TEXTS = ('配装已被其他角色装备', '是否继续使用')


def exact(text):
    return re.compile(r'^\s*' + re.escape(text) + r'\s*$')


def contains(text):
    return re.compile(re.escape(text))


class BaseEtheriaTask(BaseTask):

    def dump_texts(self, tag='当前屏幕文本', area=None):
        """兜底诊断：把当前屏 OCR 到的全部文字打到日志，用来按真实文案校正匹配。"""
        texts = self.ocr_texts(area)
        self.log_info(f'{tag}: {texts}')
        return texts

    # ---------------- 读屏 ----------------
    # 每次全屏 OCR 实测约 0.6 秒（1487×836，onnxocr small）；一步里重复判据会把它叠成 2 秒，
    # 所以同一帧的 OCR 结果按 0.25 秒窗口复用：一次判据里 page_key + has_any + dump 只算一次。
    OCR_CACHE_TTL = 0.25

    def invalidate_ocr(self):
        """画面刚变过（点完/换页）就主动丢缓存，下一句判据重新读屏。"""
        self._ocr_cache = None

    def _screen_boxes(self):
        """当前屏的 OCR 框（短时复用）；拿不到返回空列表。

        时间戳取 OCR **返回之后**：OCR 本身约 0.6 秒，若在开跑前记时间，
        缓存刚写进去就已经过期，同一帧的第二句判据又会重读一次。
        """
        cached = getattr(self, '_ocr_cache', None)
        if cached is not None and time.monotonic() - cached[0] <= self.OCR_CACHE_TTL:
            return cached[1]
        boxes = self.ocr() or []
        self._ocr_cache = (time.monotonic(), boxes)
        return boxes

    def names_in(self, area=None, boxes=None):
        """按框中心落在 area 里的文本（area=None 表示整屏）。

        全软件通用：一句话的多个判据共用**同一次读屏**——需要范围过滤时在这里本地筛框，
        不再按范围重新 OCR 一遍。
        """
        boxes = self._screen_boxes() if boxes is None else boxes
        names = [getattr(box, 'name', '') or '' for box in boxes]
        if area is None:
            return names
        width = float(getattr(self, 'width', 0) or 0) or 1.0
        height = float(getattr(self, 'height', 0) or 0) or 1.0
        x1, y1, x2, y2 = area
        picked = []
        for box in boxes:
            cx = (float(getattr(box, 'x', 0) or 0) + float(getattr(box, 'width', 0) or 0) / 2.0) / width
            cy = (float(getattr(box, 'y', 0) or 0) + float(getattr(box, 'height', 0) or 0) / 2.0) / height
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                picked.append(getattr(box, 'name', '') or '')
        return picked

    def screen_texts(self):
        """整屏文本（同帧复用）。一步里多组判据只读这一次。"""
        return self.names_in(None)

    def ocr_texts(self, area=None):
        if area is None:
            return self.screen_texts()
        return self.names_in(area)

    def find_text(self, pattern, area=None):
        if isinstance(pattern, str):
            pattern = exact(pattern)
        if area is None:
            for box in self._screen_boxes():
                if pattern.search(getattr(box, 'name', '') or ''):
                    return box
            return None
        boxes = self.ocr(box=self.box_of_screen(*area), match=pattern)
        return boxes[0] if boxes else None

    def has_text(self, pattern, area=None):
        if isinstance(pattern, str):
            pattern = exact(pattern)
        return any(pattern.search(name) for name in self.names_in(area))

    def has_any(self, texts, area=None):
        """一次读屏 + 本地匹配，绝不一个文案跑一遍 OCR。"""
        names = self.names_in(area)
        if not names:
            return False
        return any(text in name for text in texts for name in names)

    # ---------------- 点击 ----------------

    def click_text(self, pattern, area=None, time_out=5, after_sleep=0.5, name=None):
        if isinstance(pattern, str):
            pattern = contains(pattern)
        box = self.wait_until(lambda: self.find_text(pattern, area), time_out=time_out)
        if not box:
            raise CannotFindException(f'没找到可点击的文本：{pattern.pattern}')
        self.click(box, after_sleep=after_sleep, name=name or pattern.pattern)
        self.invalidate_ocr()
        return box

    def click_any(self, texts, area=None, time_out=5, after_sleep=0.5):
        pattern = re.compile('|'.join(re.escape(t) for t in texts))
        return self.click_text(pattern, area, time_out=time_out, after_sleep=after_sleep)

    # 「点击变成滑动」的机制：PostMessage 发出的 WM_LBUTTONUP 偶尔丢失/被引擎忽略，游戏状态机就
    # 认为手指还按着；之后每一次 WM_MOUSEMOVE 都被当成拖动 —— 列表被拖走、卡片位置随之改变，
    # 下一次仍按老坐标点就点空（日志表现是「点了两次都是滑动」）。
    # 对策两条：①每次点击前补发一次 WM_LBUTTONUP 复位按下态；②按下时长 0.05 秒，让引擎至少看到一帧。
    CLICK_DOWN_TIME = 0.05
    # 点完最多等这么久，剩下的时间交给判据（wait_screen / require_page）去等；
    # 原来各处固定 1.5–1.8 秒的 after_sleep，正是「每一步差不多两秒」的主因。
    CLICK_SETTLE_MAX = 0.4
    # 人速间隔（项目硬规则：按采样写脚本必须沿用采样的点击间隔，见 AGENTS.md「点击节奏必须沿用采样」）。
    # 口径 = max(0.30, min(1.20, 采样相邻点击间隔 P25))；没有采样时用 0.6 s 兜底并在日志里说明。
    # 当前 0.4 s 来自 2026-12-04 竞技场采样（P25≈0.4 s）；拿到新采样就只改这一个常量。
    HUMAN_CLICK_GAP = 0.4

    def release_stuck_button(self):
        """补发一次抬起消息，复位可能粘住的按下态；拿不到交互后端就静默跳过。"""
        interaction = getattr(self.executor, 'interaction', None)
        mouse_up = getattr(interaction, 'mouse_up', None)
        if not callable(mouse_up):
            return False
        try:
            try:
                mouse_up('left')
            except TypeError:
                mouse_up()
            return True
        except Exception as error:
            self.log_debug(f'补发抬起失败：{error}')
            return False

    def _settle(self, after_sleep):
        """把「点完固定长等」压到 CLICK_SETTLE_MAX 以内。"""
        limit = getattr(self, 'CLICK_SETTLE_MAX', 0)
        if limit and after_sleep and after_sleep > limit:
            return limit
        return after_sleep or 0

    def click(self, x=-1, y=-1, move_back=False, name=None, interval=-1, move=True,
              down_time=None, after_sleep=0, key='left', hcenter=False, vcenter=False):
        """所有点击的唯一入口：先留人速间隔，再复位按下态，然后用较长的按下时长点。"""
        # 「识别到就立刻点」是卡死的主要来源之一（浮层滑入、列表入场时读到的是动画中间帧），
        # 所以每次点击前先停 HUMAN_CLICK_GAP（口径见 AGENTS.md 的采样规则）。
        if self.HUMAN_CLICK_GAP > 0:
            self.sleep(self.HUMAN_CLICK_GAP)
        self.release_stuck_button()
        if not down_time or down_time < self.CLICK_DOWN_TIME:
            down_time = self.CLICK_DOWN_TIME      # 框架 click_relative 会显式传 0.02，这里抬到下限
        return super().click(x, y, move_back=move_back, name=name, interval=interval,
                             move=move, down_time=down_time,
                             after_sleep=self._settle(after_sleep), key=key,
                             hcenter=hcenter, vcenter=vcenter)

    def click_rel(self, x, y, after_sleep=0.5, name=None, move=True):
        self.click_relative(x, y, move=move, after_sleep=after_sleep, name=name)
        self.invalidate_ocr()

    # ---------------- 带确认的点击（点击被吞 / 网络卡顿时重试） ----------------
    # 纯坐标点击只发一次，游戏没反应时只能靠调用方兜底；下面两个原语点完都要
    # 「看到预期界面」才算成功，没看到就再点一次同一处（上限 CLICK_TRIES 次）。
    CLICK_TRIES = 2
    CLICK_VERIFY_WAIT = 3.5

    def click_rel_checked(self, x, y, expect, area=None, tries=None, wait_time=None,
                          after_sleep=0.8, name=None):
        """点相对坐标 → 等 expect 文案出现；没出现就再点一次同一位置。返回是否等到。"""
        texts = (expect,) if isinstance(expect, str) else tuple(expect)
        tries = tries or self.CLICK_TRIES
        wait_time = wait_time or self.CLICK_VERIFY_WAIT
        label = name or texts[0]
        for attempt in range(1, tries + 1):
            click_name = label if attempt == 1 else f'{label}(重试{attempt - 1})'
            self.click_rel(x, y, after_sleep=after_sleep, name=click_name)
            if self.wait_screen(texts, time_out=wait_time, area=area):
                return True
            self.log_warning(f'点「{label}」后 {wait_time:g} 秒没等到 {list(texts)}')
        return False

    def click_text_checked(self, text, expect, area=None, expect_area=None,
                           tries=None, wait_time=None, click_time_out=8,
                           after_sleep=0.8, name=None):
        """OCR 找到 text 点它 → 等 expect 文案出现；没出现就再点一次。返回是否等到。

        最后一轮仍找不到 text 时抛 CannotFindException（与 click_text 一致），
        避免「按钮根本不在」被静默当成点击失败。
        """
        pattern = contains(text) if isinstance(text, str) else text
        texts = (expect,) if isinstance(expect, str) else tuple(expect)
        tries = tries or self.CLICK_TRIES
        wait_time = wait_time or self.CLICK_VERIFY_WAIT
        label = name or (text if isinstance(text, str) else pattern.pattern)
        for attempt in range(1, tries + 1):
            box = self.wait_until(lambda: self.find_text(pattern, area), time_out=click_time_out)
            if box is None:
                if attempt >= tries:
                    raise CannotFindException(f'没找到可点击的文本：{pattern.pattern}')
                self.log_warning(f'没找到「{label}」，重试')
                continue
            click_name = label if attempt == 1 else f'{label}(重试{attempt - 1})'
            self.click(box, after_sleep=after_sleep, name=click_name)
            if self.wait_screen(texts, time_out=wait_time, area=expect_area):
                return True
            self.log_warning(f'点「{label}」后 {wait_time:g} 秒没等到 {list(texts)}')
        return False

    # ---------------- 可选确认框 ----------------

    def click_popup_confirm(self, name='弹窗确定'):
        """点居中弹窗里的红色「确定」（左边是「取消」，不能点错）。"""
        box = self.find_text(exact('确定'), area=POPUP_CONFIRM_AREA)
        if box:
            self.click(box, after_sleep=0.5, name=name)
        else:
            self.click_rel(*POPUP_CONFIRM_BTN, after_sleep=0.5, name=f'{name}(兜底)')

    def confirm_popup(self, texts, name, wait_time=POPUP_WAIT):
        """可选确认框：出现就点「确定」，等不到就返回 False 继续往下走。"""
        pattern = re.compile('|'.join(re.escape(t) for t in texts))
        if not self.wait_until(lambda: self.has_text(pattern), time_out=wait_time):
            self.log_info(f'没出现「{name}」弹窗，继续')
            return False
        self.click_popup_confirm(name)
        return True

    def confirm_battle_popup(self, wait_time=POPUP_WAIT):
        """点「战斗 / 前往挑战」之后调用：处理「源器或智壳空位未装载」确认。"""
        return self.confirm_popup(BATTLE_POPUP_TEXTS, '战前确认', wait_time)

    def confirm_preset_popup(self, wait_time=POPUP_WAIT):
        """点预设「使用」之后调用：处理「配装已被其他角色装备」确认。"""
        return self.confirm_popup(PRESET_POPUP_TEXTS, '配装冲突确认', wait_time)

    def wait_battle_start(self, texts, time_out=20, area=None):
        """等战斗界面出现；期间弹出战前确认框就点掉，不额外加固定等待。

        每轮只做一次 OCR，用同一份文本同时判「已进战斗」和「弹了确认框」。

        顺序不能反：战前确认框是模态的，弹出来时它后面的界面文字照样 OCR 得到。
        先判「已进战斗」时，只要 hints 里有一个词在弹窗背景下同样可见（例如战斗准备页
        左上角就带「波次 1/1」），就会当场 return True 把弹窗晾在那里，后面全线卡死
        （S39）。所以先看弹窗，确认框优先吃掉。
        """
        hint = re.compile('|'.join(re.escape(t) for t in texts))
        popup = re.compile('|'.join(re.escape(t) for t in BATTLE_POPUP_TEXTS))
        deadline = time.time() + time_out
        while time.time() < deadline:
            names = self.ocr_texts(area)
            if any(popup.search(name) for name in names):
                self.log_info('弹出战前确认（源器/智壳空位），点「确定」')
                self.click_popup_confirm('战前确认')
                continue
            if any(hint.search(name) for name in names):
                return True
            self.sleep(0.8)
        return False

    # ---------------- 界面状态 ----------------

    def stop_requested(self):
        """用户点了停止，或执行器被停：两种都要中断。

        停止当前任务走的是 task.disable()，只把 _enabled 置 False，
        并不会置 exit_event；只看 exit_is_set() 会一直跑下去。
        """
        return self.exit_is_set() or not self.enabled

    def is_main(self):
        boxes = self._screen_boxes()          # 一次读屏，三组判据共用
        strict = self.names_in(BOTTOM_NAV_STRICT, boxes)
        # 底栏两组同时命中才算主城：左下【模拟战】聊天栏会滚出「主线」「挑战」，
        # 单条「任一命中」会被聊天点亮（stalls.md S12 / pitfalls #20）。
        if (any(t in n for t in MAIN_TEXTS_GROUP_A for n in strict)
                and any(t in n for t in MAIN_TEXTS_GROUP_B for n in strict)):
            return True
        # 排除竞技场、副本页：这些页面的按钮与赛季文案会掉进底栏区
        if any(t in n for t in MAIN_EXCLUDE for n in self.names_in(None, boxes)):
            return False
        # 宽松兜底：宽松区域里命中「至少两个不同」的底栏文案（主城底栏有一排，聊天一般只有一句）
        loose = self.names_in(BOTTOM_NAV, boxes)
        return sum(1 for t in MAIN_TEXTS if any(t in n for n in loose)) >= 2

    def close_popup(self):
        """点掉可能挡路的弹窗；点不到就返回 False，由调用方决定下一步。"""
        pattern = re.compile('|'.join(re.escape(t) for t in CLOSE_TEXTS))
        box = self.find_text(pattern)
        if not box:
            return False
        self.click(box, after_sleep=0.8, name='关闭弹窗')
        return True

    def wait_screen(self, texts, time_out=15, area=None):
        return self.wait_until(lambda: self.has_any(texts, area), time_out=time_out)

    # ---------------- 前台物理输入 ----------------
    # PostMessage 合成消息对 Unity 的滚动列表无效：窗口失焦时游戏根本不消费。
    # 横滑/拖拽必须走真实鼠标事件，并且要先把游戏窗口切到前台。

    def game_hwnd(self):
        """游戏窗口句柄；物理输入与相对坐标换算都要用。"""
        window = getattr(self.executor.device_manager, 'hwnd_window', None)
        return getattr(window, 'hwnd', None) if window is not None else None

    def activate_game(self):
        """把游戏窗口切到前台；已经在前台就直接返回 True。"""
        try:
            import win32api
            import win32con
            import win32gui
            import win32process
        except Exception as error:
            self.log_info(f'激活窗口不可用（{error!r}）')
            return False
        hwnd = self.game_hwnd()
        if not hwnd:
            self.log_info('拿不到游戏窗口句柄，跳过激活')
            return False
        try:
            if win32gui.GetForegroundWindow() == hwnd:
                return True
            target = win32process.GetWindowThreadProcessId(hwnd)[0]
            current = win32api.GetCurrentThreadId()
            attached = False
            try:
                attached = bool(win32process.AttachThreadInput(current, target, True))
            except Exception:
                attached = False
            try:
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                win32gui.SetForegroundWindow(hwnd)
            finally:
                if attached:
                    win32process.AttachThreadInput(current, target, False)
            self.sleep(0.35)
            foreground = win32gui.GetForegroundWindow() == hwnd
            self.log_info(f'激活游戏窗口 {"成功" if foreground else "未拿到前台"}')
            return foreground
        except Exception as error:
            self.log_info(f'激活游戏窗口异常（{error!r}）')
            return False

    def pin_game_top(self, on=True):
        """把游戏窗口钉在置顶层 / 取消置顶。任务期间挂着，不会被别的窗口盖住。"""
        try:
            import win32con
            import win32gui
        except Exception as error:
            self.log_info(f'窗口置顶不可用（{error!r}）')
            return False
        hwnd = self.game_hwnd()
        if not hwnd:
            return False
        try:
            flag = win32con.HWND_TOPMOST if on else win32con.HWND_NOTOPMOST
            win32gui.SetWindowPos(hwnd, flag, 0, 0, 0, 0,
                                  win32con.SWP_NOMOVE | win32con.SWP_NOSIZE
                                  | win32con.SWP_NOACTIVATE)
            self.log_info(f'游戏窗口{"置顶" if on else "取消置顶"}')
            return True
        except Exception as error:
            self.log_info(f'窗口置顶异常（{error!r}）')
            return False

    def bring_game_front(self, topmost=True):
        """一次性把游戏提到最前：先置顶再激活，之后每次输入只需补激活。"""
        if topmost:
            self.pin_game_top(True)
        return self.activate_game()

    def screen_point(self, rel_x, rel_y):
        """相对坐标 → 屏幕坐标（真实鼠标事件吃屏幕坐标）。"""
        hwnd = self.game_hwnd()
        x = int(self.width * rel_x)
        y = int(self.height * rel_y)
        if hwnd:
            import win32gui
            return win32gui.ClientToScreen(hwnd, (x, y))
        return x, y

    def drag_real_line(self, x1, y1, x2, y2, duration=0.9, steps=18):
        """物理拖拽：真实按下 → 相对位移分步移动 → 抬起。

        关键：位移必须用 mouse.move()（SendInput 的 MOUSEEVENTF_MOVE，产生 raw input 位移），
        不能用 mouse.position = (x, y)（那是 SetCursorPos，只是把光标瞬移过去，
        UE 从 raw input 读不到位移，列表不会有反应 —— 这是物理拖拽「看起来按了却没滑」的真因）。
        """
        try:
            from pynput.mouse import Button, Controller
        except Exception as error:
            raise RuntimeError(f'pynput 不可用：{error!r}')
        start = self.screen_point(x1, y1)
        end = self.screen_point(x2, y2)
        mouse = Controller()
        original = mouse.position
        total_x = end[0] - start[0]
        total_y = end[1] - start[1]
        gap = max(0.0, float(duration)) / max(1, steps)
        done_x = done_y = 0
        try:
            mouse.position = start
            self.sleep(0.15)
            mouse.press(Button.left)
            self.sleep(0.12)
            for index in range(1, steps + 1):
                want_x = int(total_x * index / float(steps))
                want_y = int(total_y * index / float(steps))
                mouse.move(want_x - done_x, want_y - done_y)
                done_x, done_y = want_x, want_y
                self.sleep(gap)
            self.sleep(0.12)
            mouse.release(Button.left)
        finally:
            self.sleep(0.05)
            mouse.position = original
        self.log_info(f'物理拖拽 ({x1:.3f},{y1:.3f})→({x2:.3f},{y2:.3f})，'
                      f'{duration:.2f}s / {steps} 步 / {abs(total_x)}px')

    def clear_pressed(self):
        """补一次真实抬起。

        合成点击（PostMessage）的 UP 一旦被窗口吞掉，游戏就以为鼠标还按着，
        之后光标只要一跳，Slate 就当成「按住 + 位移」把列表拖走——用户
        2026-12-07 报「点完预设编队被往下扯了一下」就是这一类。
        任何要移动真实光标的地方都先调它，正常情况下这是一次空操作。
        """
        try:
            from pynput.mouse import Button, Controller
        except Exception as error:
            raise RuntimeError(f'pynput 不可用：{error!r}')
        try:
            Controller().release(Button.left)
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'补抬键失败（{error!r}）')

    def tap_real(self, rel_x, rel_y, after_sleep=0.8, name=None):
        """物理点击：激活窗口 → 真实鼠标按下/抬起。

        PostMessage 合成点击在游戏窗口不在前台时经常被 UE 的 Slate 丢掉，
        关键入口（副本卡片、boss 卡片、战斗按钮）一律走这条。
        """
        try:
            from pynput.mouse import Button, Controller
        except Exception as error:
            raise RuntimeError(f'pynput 不可用：{error!r}')
        self.activate_game()
        x, y = self.screen_point(rel_x, rel_y)
        mouse = Controller()
        original = mouse.position
        try:
            # 先补一次真实抬起：后台点击在窗口失焦时可能只被收下 DOWN、UP 丢了，
            # 光标随后一跳就被游戏当成「按住 + 位移」拖一下列表（2026-12-06 实测）。
            self.clear_pressed()
            self.sleep(0.12)
            mouse.position = (x, y)
            self.sleep(0.12)
            mouse.press(Button.left)
            self.sleep(0.06)
            mouse.release(Button.left)
        finally:
            # 不把光标挪回原位：用户明确反馈「移过去点一下又移回来」很吵，
            # 而且挪回反而会在下一次点击前多一次跳位。光标就留在落点上。
            self.sleep(0.08)
        self.invalidate_ocr()
        self.log_info(f'物理点击 {name or ""} ({rel_x:.3f},{rel_y:.3f}) → 屏幕 ({x},{y})')
        if after_sleep:
            self.sleep(after_sleep)

    def tap_box_real(self, box, after_sleep=0.8, name=None):
        """按 OCR 框中心的物理点击。"""
        return self.tap_real(box.x / float(self.width), box.y / float(self.height),
                             after_sleep=after_sleep, name=name)

    # ---------------- 前台真实键盘 ----------------
    # send_key() 走的是 PostMessage（WM_KEYDOWN/UP）：窗口失焦或走消息路径时 UE 的输入系统读不到，
    # 采样里的 W / F / Tab 全是真实键盘。所以键盘也用 pynput（SendInput），与 tap_real / drag_real_line 同源。

    @staticmethod
    def parse_key(key):
        """'w' / 'f' / 'tab' / 'esc' → pynput 认得的样子（单字符原样，其余查 Key 表）。"""
        from pynput import keyboard
        if not isinstance(key, str):
            return key
        name = key.strip().lower()
        if len(name) == 1:
            return name
        alias = {'escape': 'esc', 'return': 'enter'}
        name = alias.get(name, name)
        try:
            return keyboard.Key[name]
        except KeyError:
            return name

    def key_down_real(self, key, name=None):
        """按住不放（要配合 key_up_real；长按走路就是它）。"""
        try:
            from pynput.keyboard import Controller
        except Exception as error:
            raise RuntimeError(f'pynput 不可用：{error!r}')
        self.activate_game()
        controller = Controller()
        controller.press(self.parse_key(key))
        self.log_info(f'真实按键按下 {name or key}')

    def key_up_real(self, key, after_sleep=0.0, name=None):
        """抬起按键；抬起必须配对执行，否则角色会一直朝着走。"""
        try:
            from pynput.keyboard import Controller
        except Exception as error:
            raise RuntimeError(f'pynput 不可用：{error!r}')
        controller = Controller()
        controller.release(self.parse_key(key))
        self.log_info(f'真实按键抬起 {name or key}')
        if after_sleep:
            self.sleep(after_sleep)

    def key_real(self, key, down_time=0.06, after_sleep=0.0, name=None):
        """前台真实键盘：短按一次（按下 → 保持 down_time → 抬起）。"""
        self.key_down_real(key, name=name)
        self.sleep(max(0.02, float(down_time)))
        self.key_up_real(key, after_sleep=after_sleep, name=name)

    def hold_key_until(self, key, check, time_out=15.0, poll=0.25, name=None):
        """按住 key 一直走，直到 check() 成立；无论成败都抬键。

        「识别到就停」比「按固定秒数」可靠：同一段路每次走的距离并不一致。
        超时也抬键，交给调用方判失败——绝不把键留在按下状态（角色会一直往墙上撞）。
        """
        deadline = time.time() + max(1.0, float(time_out))
        hit = False
        self.key_down_real(key, name=name)
        try:
            while time.time() < deadline:
                if self.stop_requested():
                    break
                if check():
                    hit = True
                    break
                self.sleep(poll)
        finally:
            self.key_up_real(key, name=name)
        self.log_info(f'长按 {name or key} {"等到判据" if hit else "超时收手"}'
                      f'（上限 {time_out:.1f}s）')
        return hit

    def go_to_main(self, time_out=45):
        """把界面拉回主城：已主城直接返回；否则关弹窗、ESC 兜底。"""
        if self.is_main():
            return True
        for _ in range(4):
            if self.close_popup():
                self.sleep(0.5)
                if self.is_main():
                    return True
                continue
            self.send_key('esc')
            self.sleep(1.0)
            if self.is_main():
                return True
        if not self.is_main():
            self.dump_texts('回主界面失败，当前屏幕文本')
            return False
        return True

    # ---------------- 兜底原语：按了要确认，没确认才补按 ----------------
    # 出处与纪律：YES-BD2 的 press_confirm / free_switch / claim_page:364-395。
    # 一句话——「不盲点、不盲等、补按前先看一眼画面有没有已经走」。

    def grab(self):
        """现抓一帧；拿不到返回 None。状态判定不许用缓存的 self.frame。"""
        try:
            frame = self.next_frame()
        except Exception as e:
            self.log_debug(f'现抓帧失败：{e}')
            return None
        if frame is None or getattr(frame, 'size', 0) == 0:
            return None
        self.invalidate_ocr()
        return frame

    def thumb(self, area, frame=None):
        """区域缩略灰度（约 152×22 步进采样）；取不到返回 None。"""
        frame = self.grab() if frame is None else frame
        if frame is None:
            return None
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = area
        crop = frame[max(0, int(y1 * height)):int(y2 * height),
                     max(0, int(x1 * width)):int(x2 * width)]
        if crop.size == 0:
            return None
        gray = crop if crop.ndim == 2 else crop[:, :, :3].mean(axis=2)
        sy = max(1, gray.shape[0] // 22)
        sx = max(1, gray.shape[1] // 152)
        return gray[::sy, ::sx].astype(np.float32)

    @staticmethod
    def thumbs_changed(before, after):
        """区域有没有变；取不到一律算「变了」。"""
        if before is None or after is None or before.shape != after.shape:
            return True
        return float(np.max(np.abs(before - after))) >= CHANGE_CELL_DELTA

    def wait_for(self, check, time_out=None, poll=None):
        """check 至少执行一次，再判超时（避免「没看就说没有」）。"""
        time_out = PRESS_CONFIRM_TIMEOUT if time_out is None else time_out
        poll = PRESS_POLL if poll is None else poll
        deadline = time.monotonic() + max(0.0, time_out)
        while True:
            try:
                if check():
                    return True
            except Exception as e:
                self.log_debug(f'wait_for 检查异常：{e}')
            if time.monotonic() >= deadline:
                return False
            self.sleep(poll)

    def press_and_confirm(self, name, press, confirmed, watch=True,
                          time_out=None, retry_after=None, retries=1, poll=None):
        """按一下 → 等 confirmed；没确认且画面还停在按之前 → 等 retry_after 再按一次。

        返回 reason：confirmed / confirmed-after-retry / late / moved-on / not-confirmed。
        watch=False 时**永不补按**——会消耗次数/会改状态的按钮必须这样用。
        基线一律在内部用 small_screen 取整屏 1/8 灰图，别和 thumb() 的 ROI 缩略混用（尺度不同会被判成「变了」）。
        """
        time_out = PRESS_CONFIRM_TIMEOUT if time_out is None else time_out
        retry_after = PRESS_RETRY_AFTER if retry_after is None else retry_after
        if not watch:
            retries = 0
        baseline = small_screen(self.grab()) if watch else None
        if watch and baseline is None:
            self.log_warning(f'{name}：取不到画面基线，本轮按「未变化」处理（允许补按）')
        press()
        if self.wait_for(confirmed, time_out=time_out, poll=poll):
            return 'confirmed'
        for i in range(max(0, retries)):
            # 补按前先再看一眼：慢机器上可能已经生效了
            try:
                if confirmed():
                    self.log_info(f'{name}：补按前已生效（慢响应）')
                    return 'late'
            except Exception:
                pass
            moved = False
            if baseline is not None:
                try:
                    moved = screen_changed(baseline, small_screen(self.grab()))
                except Exception:
                    moved = False
            if moved:
                self.log_warning(f'{name}：画面已离开按之前的样子但没确认到，交调用方处理')
                return 'moved-on'
            self.sleep(retry_after)
            self.log_warning(f'{name}：{time_out:g} 秒没确认，补按一次（{i + 1}/{retries}）')
            press()
            if self.wait_for(confirmed, time_out=time_out, poll=poll):
                return 'confirmed-after-retry'
        return 'not-confirmed'

    def click_until_changed(self, name, click, area, attempts=2, wait=3.0, poll=0.3):
        """点一下 → 这块区域变了才算生效，没变才补点。

        基线取**第一次点击之前**那一帧：补点时若再取基线，会把上次点击的效果当成「原本就这样」。
        """
        before = self.thumb(area)
        for i in range(1, max(1, attempts) + 1):
            click()
            deadline = time.monotonic() + wait
            while time.monotonic() < deadline:
                if self.thumbs_changed(before, self.thumb(area)):
                    self.sleep(0.4)   # 等重绘稳定再走
                    return True
                self.sleep(poll)
            self.log_warning(f'{name}：第 {i} 次点击后 {wait:g} 秒内该区域没有变化')
        return False

    def ensure_switch_on(self, name, measure, press, on_above, settle=2.0, second_look=0.5):
        """把分段开关置为「开」。纪律：读两次、最多按一次、按完反而变暗就按回去。

        measure() 返回读数（越大越偏「开」），on_above 是「算开」的阈值。
        返回 True=已经是开或按一次后开了；False=认不出/按不回来（调用方不许盲点）。
        """
        value = measure()
        if value is None:
            self.log_warning(f'{name}：读不到读数，不盲点')
            return False
        if value <= on_above:
            self.sleep(second_look)
            again = measure()
            if again is not None:
                value = max(value, again)
        if value > on_above:
            self.log_info(f'{name}：已经是开（读数 {value:.1f} > {on_above:g}）')
            return True
        press()
        self.sleep(settle)
        after = measure()
        if after is None:
            self.log_warning(f'{name}：按完读不到读数，不补按')
            return False
        if after > on_above:
            self.log_info(f'{name}：已切到开（读数 {value:.1f} → {after:.1f}）')
            return True
        if after < value:
            self.log_warning(f'{name}：按完反而变暗（{value:.1f} → {after:.1f}），判定本来已开，按回去')
            press()
            self.sleep(settle)
            return False
        self.log_warning(f'{name}：按了一次仍未开（读数 {value:.1f} → {after:.1f}），不再补按')
        return False
