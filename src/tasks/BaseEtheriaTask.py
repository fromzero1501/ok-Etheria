"""伊瑟通用任务基类：只放「读屏 + 点击 + 回主界面」这类原语，不放具体业务。

坐标一律用 0–1 相对值（框架按窗口尺寸换算），文字匹配一律用正则（框架对 str 是精确相等，
对 re.Pattern 才做 search，所以这里统一 compile）。
"""

import functools
import inspect
import re
import time
from contextlib import contextmanager

import numpy as np

from ok import CannotFindException, TaskDisabledException
from ok.task.task import BaseTask

from src.utils import failure_reason, frozen_screen, near_miss, ocr_reread, press_confirm, problem_report
from src.utils import press_next, recovery, run_history, stable_point, takeover, wait_limits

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
# 主城判定的第二路证据（YES-BD2 home_confirmation.HOME_LEFT_COLUMN_KEYWORD_GROUPS 同构）：
# 底栏被弹窗/挂件挡住时，左侧竖排菜单仍会露出来。要求**两组各自命中**（BD2 REQUIRED_HITS=2），
# 与「底栏两组」同强度，属于「换一路证据」而不是放宽阈值。
HOME_LEFT_AREA = (0.02, 0.10, 0.30, 0.62)
HOME_LEFT_GROUPS = (('超链协会', '超链终端'), ('异格者',))
HOME_LEFT_REQUIRED = 2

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

# ---------------- 外壳 / 等待预算 / 识别后停顿（参考 YES-BD2 BaseBD2Task.py） ----------------
# 识别到之后、动手之前留给人眼的空白：浮层滑入、列表入场都在这一小段里完成
RECOGNITION_SETTLE_SECONDS = 0.3
RECOGNITION_SETTLE_KEY = '识别后等待秒数'
OLD_RECOGNITION_SETTLE_KEY = '识别成功后等待秒数'
# 退路：先关弹窗、再用 esc 退回、最后 go_to_main 兜底
RECOVERY_ROUNDS = 3


def plain_text(pattern):
    """把判据里的人类文字取出来（去掉 exact/contains 包上的锚点与转义）。"""
    text = getattr(pattern, 'pattern', None) or str(pattern)
    for prefix in (r'^\s*', r'\s*$'):
        if text.startswith(prefix):
            text = text[len(prefix):]
        if text.endswith(prefix):
            text = text[:-len(prefix)]
    return text.replace('\\', '').strip()


# 账本是 jsonl 追加，没人清理会一直长；每 50 轮顺手删一次 30 天前的行。
_RUNS_SINCE_CLEAN = [0]


class FrozenScreenException(Exception):
    """画面长时间不动（游戏卡死、掉线转圈、读盘假死）。

    单独一类，是为了让外壳把它和「业务判据不成立」分开：冻结可以退回主界面重来一次，
    业务失败不能——重跑同一段业务可能重复消耗次数。
    """


class UnconfirmedClick(Exception):
    """一次点击没有随后判据（照 YES-BD2：「点完要知道落没落到」不是可选项）。

    默认只在日志与账本里记「未确认点击」，任务把 `confirm_clicks = True` 之后
    才真的抛。这样存量任务可以一个一个迁，迁完一个开一个，不用一次改 189 个调用点。
    """


class PlayerSteppedIn(TaskDisabledException):
    """玩家自己动手了（动了鼠标/键盘），这一轮按「停止」处理，不按失败处理。

    继承 TaskDisabledException 而不是普通异常：框架收到它会把任务标记为 Stopped，
    不会弹「出错」、不会把现场记成失败。玩家只是接手，不是脚本坏了。
    """


def exact(text):
    return re.compile(r'^\s*' + re.escape(text) + r'\s*$')


def contains(text):
    return re.compile(re.escape(text))


class BaseEtheriaTask(BaseTask):

    # ---------------- 外壳开关（子类用类属性声明，不要改 run 的结构） ----------------
    # 开跑前先回主界面：只在「从哪都能开」的任务上开
    start_from_home = False
    # 失败后尝试退回主界面，别把下一环留在半路
    recover_home_on_failure = True
    # 画面冻死（游戏假死/掉线转圈）后要不要退回主界面重来一次
    frozen_retry = False
    # 业务失败后重来几次（默认 0：不重来，避免重复消耗次数/体力）
    failure_retry = 0
    # 当前阶段（卡住时这句就是现场）
    stage_name = ''
    # 玩家一动手就停止本轮（照 YES-BD2 takeover）：需要低级钩子，装不上自动降级为不拦
    takeover = False
    # 轮询节流：框架 wait_until 是死循环每轮抓帧，一秒能跑十几次，风扇就是这么来的。
    # BD2 的 look 也有间隔；这里给每次条件评估补一拍，5 次/秒足够，CPU 立刻下来。
    WAIT_POLL = 0.2
    # 点了之后必须有判据：False = 只记账（迁移期），True = 裸点直接抛 UnconfirmedClick
    confirm_clicks = False
    # 这一环今天不用做（已完成/已领完）：账本记成「跳过」，不记成失败
    _skipped = ''
    # 守护的记录目录（None = 用 utils.run_history 的默认位置）
    _history_root = None

    def __init_subclass__(cls, **kwargs):
        """给每个子类的 run 套一层外壳：记现场、失败留证、可退回。

        出处 YES-BD2 BaseBD2Task.py:798-893。框架的 TaskExecutor 直接调 task.run()，
        没有 per-task 前后钩子，所以只能在这里包。包的是 `run` 本身，子类内部怎么写不变。
        """
        super().__init_subclass__(**kwargs)
        run = cls.__dict__.get('run')
        if run is None or getattr(run, '__guarded__', False):
            return

        @functools.wraps(run)
        def guarded(task_self, *args, **run_kwargs):
            return task_self._guarded_run(run, args, run_kwargs)

        guarded.__guarded__ = True
        cls.run = guarded

    def _guarded_run(self, run, args, kwargs):
        """外壳本体：冻结与业务失败各自按类属性决定要不要再来一次。

        - frozen_retry：画面冻死（游戏假死/掉线）→ 退回主界面再跑一次，最多一次；
        - failure_retry：业务失败 → 同样退回主界面重来，次数由子类声明，默认 0（不重来）。
        重来前一定要先回主界面，否则第二次会在失败现场接着失败。
        """
        tries = 0
        retries = max(0, int(getattr(self, 'failure_retry', 0) or 0))
        while True:
            tries += 1
            try:
                return self._run_once(run, args, kwargs)
            except FrozenScreenException as exc:
                if getattr(self, 'frozen_retry', False) and tries <= 1:
                    self.log_info(f'画面冻结（{exc}），按 frozen_retry 退回主界面后再跑一次')
                    self._back_home_quietly()
                    continue
                raise
            except CannotFindException as exc:
                if tries <= retries:
                    self.log_info(f'第 {tries} 次没能跑完（{exc}），按 failure_retry 再来一次')
                    self._back_home_quietly()
                    continue
                raise

    def _back_home_quietly(self):
        try:
            self.recover_home()
        except Exception as error:
            self.log_info(f'退回主界面没成功：{type(error).__name__}: {error}')

    def _game_connected(self):
        """游戏窗口/进程还在不在。

        和 EtheriaOneTimeTask._run_guarded 里那条判据同一口径；外壳要在那里之前动手，
        所以把这句提出来复用，别让「没连上」被记成「任务失败」。
        """
        try:
            if self.scene is not None and self.scene.capture_ready():
                return True
        except Exception:
            pass
        try:
            return bool(self.executor.connected())
        except Exception:
            return False

    # ---------------- 账本、跳过、玩家接管（照 YES-BD2 run_history / done_already / takeover） ----------------

    def _log_run(self, started, state):
        """记一行账：哪个任务、跑了多久、什么结果、为什么。

        写失败就当没这条——记账绝不能反过来把任务弄坏。
        """
        reason = self._first_failure or (f'跳过：{self._skipped}' if self._skipped else '')
        bare = int(getattr(self, '_unconfirmed', 0) or 0)
        if bare:
            note = f'未确认点击 {bare} 次'
            reason = f'{reason}；{note}' if reason else note
        try:
            run_history.append(
                run_history.row(self, started, getattr(state, 'result', '') or '', reason, self.stage_name),
                root=getattr(self, '_history_root', None))
        except Exception as error:
            self.log_debug(f'账本没写成：{type(error).__name__}: {error}')
        self._maybe_clean_history(self)

    @staticmethod
    def _maybe_clean_history(task):
        _RUNS_SINCE_CLEAN[0] += 1
        if _RUNS_SINCE_CLEAN[0] < 50:
            return
        _RUNS_SINCE_CLEAN[0] = 0
        try:
            run_history.clean(root=getattr(task, '_history_root', None))
        except Exception as error:
            task.log_debug(f'旧账清理没做成：{type(error).__name__}: {error}')

    def done_already(self, note='今天已经做过了'):
        """这一环不用做：记一句、正常结束，账本记「跳过」而不是「失败」。

        出处 YES-BD2 `BaseBD2Task.done_already`。任务里直接 `return False` 不会被当失败，
        但账本与报告会以为「没做成」；这个方法把「不用做」和「没做成」分开。
        """
        self._skipped = str(note)
        self.stage(f'跳过：{note}')
        self.log_info(f'跳过：{note}')
        # 「不用做」也要进现场（BD2 的 note_give_up）：否则摘要里只看到一次正常结束，
        # 分不清是打完了一遍还是压根没打。
        try:
            problem_report.note_give_up(self, '跳过', str(note))
        except Exception as error:
            self.log_debug(f'跳过没记进现场：{type(error).__name__}: {error}')
        return False

    def _start_takeover(self):
        """装上「玩家一动手就停」的监视；装不上就当没这回事。"""
        self._takeover_monitor = None
        if not getattr(self, 'takeover', False):
            return
        try:
            monitor = takeover.TakeoverMonitor()
            if monitor.start():
                self._takeover_monitor = monitor
                self.log_debug('已装上玩家接管监视（你一动手本轮就停）')
            else:
                self.log_info('装不上玩家接管监视，本轮不拦手动操作')
        except Exception as error:
            self.log_debug(f'玩家接管监视没起来：{type(error).__name__}: {error}')

    def _stop_takeover(self):
        monitor = getattr(self, '_takeover_monitor', None)
        if monitor is None:
            return
        try:
            monitor.stop()
        except Exception:
            pass
        self._takeover_monitor = None

    def _run_once(self, run, args, kwargs):
        # 每次尝试都从「没有失败原因」开始，重试时才不会把上一轮的结论当成这一轮的。
        self._first_failure = ''
        self._skipped = ''
        # 任务自己 catch 住异常、只调 record_failure() 时，外层看不到异常。
        # 每轮先清掉上一轮的记录，跑完再统一收口（见下面 result = run(...) 之后）。
        self._run_failure = None
        # 未确认点击与「当前是否处于有判据的块」都按轮清零。
        self._unconfirmed = 0
        self._confirming = False
        self._start_takeover()
        started = time.monotonic()
        with problem_report.run_scope(self) as state:
            try:
                problem_report.note_stage(self, self.__class__.__name__)
                # 先确认游戏连着再回主城：没连上时回主城必然抛「找不到」，会被记成失败；
                # 那种情况该由 EtheriaOneTimeTask 的连接守卫抛「跳过」，不是任务坏了。
                if getattr(self, 'start_from_home', False) and self._game_connected() and not self.is_main():
                    self.go_to_main()
                result = run(self, *args, **kwargs)
                # 十三个任务都自己 catch 了异常，只调 record_failure() 而不再抛——外壳原来看不到，
                # 失败被静默记成「完成」，现场也没存。这里统一收口：有失败记录就按失败收尾。
                failure = getattr(self, '_run_failure', None)
                if failure is not None and state.result is None:
                    state.result = problem_report.FAILED
                    why = f'{type(failure).__name__}: {failure}'
                    if not self._first_failure:
                        self._first_failure = why
                    problem_report.note_problem(self, problem_report.FAILED, why)
                    self._finish_failed(why)
                elif state.result is None:
                    # 有的任务把「用户手动停止」也 catch 住只写一行日志；按停止记录，不算完成。
                    if self.stop_requested():
                        raise TaskDisabledException('用户停止')
                    state.result = problem_report.DONE
                return result
            except FrozenScreenException:
                # 冻结不是业务的错，按「中断」记；要不要重来由外壳决定。
                state.result = problem_report.ABORTED
                problem_report.note_problem(self, problem_report.ABORTED, '画面长时间没有变化')
                raise
            except TaskDisabledException:
                state.result = problem_report.STOPPED
                problem_report.note_stage(self, '被停止')
                raise
            except CannotFindException as exc:
                state.result = problem_report.FAILED
                problem_report.note_problem(self, problem_report.FAILED, str(exc))
                self._finish_failed(str(exc))
                raise
            except Exception as exc:
                state.result = problem_report.ERROR
                problem_report.note_problem(self, problem_report.ERROR, f'{type(exc).__name__}: {exc}')
                self._finish_failed(f'{type(exc).__name__}: {exc}')
                raise
            finally:
                wait_limits.set_popup_closer(None)
                self._stop_takeover()
                self._log_run(started, state)

    def _finish_failed(self, what):
        """失败收尾：写一句原因、留一张现场，必要时退回主界面。"""
        step = self.current_step()
        if step:
            # 卡在哪个方法，是排障第一眼要看的东西；顺手写进阶段，报告里就不用再猜。
            problem_report.note_stage(self, f'{self.stage_name} / 停在 {step}' if self.stage_name else f'停在 {step}')
        reason = failure_reason.ensure(self)
        problem_report.note_frame(self)
        self.log_error(f'任务没能完成：{reason}')
        if getattr(self, 'recover_home_on_failure', True):
            try:
                self.recover_home()
            except Exception as exc:
                self.log_info(f'退回主界面没成功：{type(exc).__name__}: {exc}')
        return reason

    def stage(self, name):
        """声明「现在在做哪一步」。卡住时这一句会被写进现场摘要。"""
        self.stage_name = str(name)
        problem_report.note_stage(self, name)
        return name

    def current_step(self):
        """业务代码此刻停在哪个方法——卡住时，这句比任何手写埋点都准。

        出处 YES-BD2 `stuck_step`。为什么不要求每个任务自己 `self.stage(...)`：
        埋点会漏、会忘、会随重构过期；栈永远是当下真实的——出事那一刻真正在跑哪个方法，
        栈帧里写得很清楚。业务代码一行都不用改就有阶段信息。
        """
        try:
            for info in inspect.stack()[2:]:
                file = (info.filename or '').replace('\\', '/')
                if '/src/tasks/' not in file:
                    continue
                if file.rsplit('/', 1)[-1] in ('BaseEtheriaTask.py', 'EtheriaOneTimeTask.py',
                                               'run_log.py', '__init__.py'):
                    continue
                name = info.function
                if name in ('run', 'do_run', '__init__', 'guarded'):
                    continue
                return name
        except Exception:
            return ''
        return ''

    def fail(self, reason, raise_it=False):
        """显式宣告失败：留现场、写原因、按需抛出去。

        任务里「return False 了事」的失败不会被外壳看见，这类地方改成 `self.fail(...)`
        或者直接抛异常，报告才会落下来。

        原因**只留第一次**（YES-BD2 `_keep_first_why`）：后面连带出来的「找不到按钮」
        通常只是第一个失败的下游症状，把它写上去会把真原因盖掉。
        """
        first = getattr(self, '_first_failure', '')
        if not first:
            first = str(reason)
            self._first_failure = first
        elif first != str(reason):
            self.log_debug(f'已经有失败原因「{first}」，本次「{reason}」只记日志不覆盖')
        problem_report.note_problem(self, problem_report.FAILED, first)
        failure_reason.ensure(self)
        problem_report.note_frame(self)
        self.log_error(f'任务没能完成：{first}')
        if raise_it:
            raise CannotFindException(str(first))
        return False

    def next_frame(self):
        """取下一帧：顺手喂冻结监视，让「画面不动」能被自动判出来。"""
        frame = super().next_frame()
        monitor = getattr(self, '_takeover_monitor', None)
        if monitor is not None and monitor.took_over:
            raise PlayerSteppedIn(f'玩家动了{monitor.reason or "鼠标/键盘"}，本轮让给玩家')
        try:
            if getattr(self, '_frozen_watch', None) is None:
                self._frozen_watch = frozen_screen.FrozenWatch()
            self._frozen_state = self._frozen_watch.look(frame)
            # 冻结到「两倍阈值」还没缓过来，就把这一轮当成坏了：外壳会退回主界面再跑一次。
            # 只到一倍阈值时先不动手——加载、过场、读盘都可能停十几秒。
            if self._frozen_state == 'frozen' and getattr(self, 'frozen_retry', False):
                frozen_for = getattr(self._frozen_watch, 'still_seconds', 0.0)
                if frozen_for >= frozen_screen.FROZEN_SCREEN_SECONDS * 2:
                    raise FrozenScreenException(f'画面 {frozen_for:.0f} 秒没有变化')
        except FrozenScreenException:
            raise
        except Exception:
            pass
        return frame

    def frozen_state(self):
        """上一帧的冻结判定：moving / loading / frozen / unknown。

        `loading` 与 `frozen` 要分开对待——加载中画面本来就不动，按「卡住」处理会误杀。
        """
        return getattr(self, '_frozen_state', None) or 'unknown'

    def still_for(self):
        """画面已经多久没变了（秒）。0 表示刚变过。"""
        watch = getattr(self, '_frozen_watch', None)
        return float(getattr(watch, 'still_seconds', 0.0) or 0.0) if watch else 0.0

    def _sleep_after_recognition(self):
        """识别到控件之后的固定留白：浮层还在滑入时点下去必然落空（S46）。"""
        seconds = RECOGNITION_SETTLE_SECONDS
        try:
            value = self.get_config(RECOGNITION_SETTLE_KEY, None)
            if value is None:
                value = self.get_config(OLD_RECOGNITION_SETTLE_KEY, None)
            if value is not None:
                seconds = max(0.0, float(value))
        except Exception:
            pass
        if seconds > 0:
            self.sleep(seconds)

    # ---------------- 读不到就放宽（改区域，不降阈值） ----------------
    # 「先窄框、读空再放宽/放大」只有一份实现：`find_text(..., reread=True)` 内部走
    # `src/utils/ocr_reread.py`（外扩区域 + 2×/3× 放大）。这里不再另留一套 `find_text_wide`，
    # 两个入口各判各的只会让「到底放宽了多少」说不清。

    def look_again(self, look, label='', grace=press_confirm.SLOW_PC_GRACE_SECONDS, popups=True):
        """看一眼；没看到就在 grace 内多看几次，最后关掉已知弹窗再看一次。

        `look` 是「返回值非空即命中」的回调。出处 YES-BD2 BaseBD2Task.py:1389-1420。
        """
        result = look()
        if result:
            return result
        end = time.monotonic() + max(0.0, float(grace))
        while time.monotonic() < end:
            self.sleep(0.3)
            self.invalidate_ocr()
            result = look()
            if result:
                return result
        if popups:
            try:
                if self.close_popup():
                    self.invalidate_ocr()
                    return look()
            except Exception:
                return None
        if label:
            self.log_info(f'{label}：等 {grace} 秒仍未出现')
        return None

    # ---------------- 点之前先确认它停住了 ----------------
    def consensus_box(self, find, label='', samples=stable_point.WINDOW_SAMPLES,
                      max_spread=None, min_hits=stable_point.MINIMUM_HITS,
                      seed=None, trailing_hits=None):
        """连看几帧，只认「停在同一处」的那一簇；返回 Consensus（含 center）。

        `find()` 返回 Box 或 None。出处 YES-BD2 image_utils.py:88-236：单帧坐标不算数——
        浮层滑入、列表入场时读到的都是动画中间帧（本项目 S46 一次被点偏 258 px）。
        判定在 `src/utils/stable_point.py`：按中心聚类 + 最后 N 帧必须同簇 + 散布上限。
        """
        samples = max(2, int(samples))
        # 相邻两次读数必须跨过 OCR 缓存（OCR_CACHE_TTL）：0.1 s 的间隔会读到同一份缓存，
        # 六帧变成同一帧重复六次，「共识」就成了永远通过——比不判更危险。
        gap = max(float(stable_point.SAMPLE_INTERVAL), float(self.OCR_CACHE_TTL) + 0.01)
        def center_of(box):
            return (float(getattr(box, 'x', 0) or 0) + float(getattr(box, 'width', 0) or 0) / 2.0,
                    float(getattr(box, 'y', 0) or 0) + float(getattr(box, 'height', 0) or 0) / 2.0)

        points = []
        if seed is not None:
            # 调用方刚在**同一帧**里读到过它（例如「等浮层出现」和「读挑战按钮」共用一次读屏），
            # 这一帧直接当第一份采样：省掉一次 0.14–0.58 s 的整屏 OCR，观察窗不变。
            points.append(center_of(seed))
        need = samples - len(points)
        for index in range(need):
            self.invalidate_ocr()
            box = find()
            points.append(None if box is None else center_of(box))
            if index + 1 < need:
                self.sleep(gap)
        extra = {}
        if trailing_hits is not None:
            extra['trailing_hits'] = int(trailing_hits)
        result = stable_point.consensus(
            points,
            screen_width=getattr(self, 'width', stable_point.REFERENCE_WIDTH) or stable_point.REFERENCE_WIDTH,
            maximum_spread=max_spread or stable_point.MAXIMUM_SPREAD_REFERENCE,
            minimum_hits=min_hits, **extra)
        if not result:
            self.log_info(f'{label or "控件"}位置还在动：{result.why}')
        return result

    # ---------------- 等待要有预算，不是死等 ----------------
    # 预算内核只有一份：`wait_limits.ProgressWait`，由 `wait_screen` 直接使用（见下方）。
    # 不再另留 `wait_progress` 包装——同一件事两个入口，接线时必然有一个是摆设。

    # ---------------- 退路 ----------------
    def recover_home(self, rounds=RECOVERY_ROUNDS):
        """一级一级退回主界面，顺序照 YES-BD2：关弹窗 → 左上返回箭头 → 回城键 → Esc → 右上主界面按钮。

        本项目没有「回城热键」与右上角主界面按钮，这两级退化成 Esc；其余按原顺序执行。
        每一步都要重新确认主界面，确认到就停；连续几轮都在动却回不去，交给 go_to_main 兜一次。
        """
        attempts = recovery.Attempts(rounds)
        while attempts.next_round():
            if self.is_main():
                return True
            moved = False
            for step in recovery.steps(backs=recovery.BACK_MOVES_BEFORE_HOME_KEY,
                                       top_right=recovery.TOP_RIGHT_HOME_PRESSES_MAX):
                if step == recovery.POPUP:
                    moved = self.close_popup() or moved
                elif step == recovery.BACK:
                    # 返回箭头是纯图标，只能按几何点（和 S45 的纯图标返回键同一个坑）。
                    self.click(*recovery.BACK_BUTTON_POINT, after_sleep=0.6, name='返回')
                    moved = True
                else:
                    # 回城键 / Esc / 右上主界面按钮：本项目只有 Esc 这条真实退路。
                    self.send_key('esc')
                    self.sleep(0.5)
                    moved = True
                self.invalidate_ocr()
                if self.is_main():
                    return True
            if moved:
                attempts.moved()
            else:
                attempts.stuck()
        try:
            self.go_to_main(time_out=15)
        except Exception:
            return False
        return self.is_main()


    def dump_texts(self, tag='当前屏幕文本', area=None):
        """兜底诊断：把当前屏 OCR 到的全部文字打到日志，用来按真实文案校正匹配。"""
        texts = self.ocr_texts(area)
        self.log_info(f'{tag}: {texts}')
        return texts

    # ---------------- 读屏 ----------------
    # 每次全屏 OCR 实测约 0.6 秒（1487×836，onnxocr small）；一步里重复判据会把它叠成 2 秒，
    # 所以同一帧的 OCR 结果按 0.25 秒窗口复用：一次判据里 page_key + has_any + dump 只算一次。
    OCR_CACHE_TTL = 0.25

    # 同画面复用：判页/判据一步里常在**同一张静止画面**上问三四次（准备页、结算页、
    # 竞技场大厅、选对手页）。只按 0.25 s 时间窗复用不够——实测结算收尾 4.2 s 里有
    # 三次独立全屏 OCR（0.58 s 一张，1.7 s 白花）。这里再按「画面指纹」兜一层：
    # 帧没变就继续用上次的识别结果，窗口放到 1.5 s；画面一变（战斗动画、数字进位、
    # 转场）指纹立刻超阈值，照旧重读。
    OCR_REUSE_TTL = 1.5
    OCR_REUSE_DIFF = 6.0
    OCR_REUSE_STEP = 24

    def invalidate_ocr(self):
        """画面刚变过（点完/换页）就主动丢缓存，下一句判据重新读屏。"""
        self._ocr_cache = None

    def _frame_key(self):
        """当前帧的降采样灰度指纹（1487×836 上约 62×35）；取不到返回 None。"""
        frame = getattr(self, 'frame', None)
        if frame is None or getattr(frame, 'size', 0) == 0:
            return None
        try:
            gray = frame[::self.OCR_REUSE_STEP, ::self.OCR_REUSE_STEP]
            if gray.ndim == 3:
                gray = gray[:, :, :3].mean(axis=2)
            return gray.astype(np.float32)
        except Exception as e:
            self.log_debug(f'画面指纹取不到：{e}')
            return None

    def _screen_still(self, key, old):
        """两份指纹是不是同一画面；取不到指纹一律按「变了」处理（宁可多花一次读屏）。"""
        if key is None or old is None:
            return False
        try:
            return (key.shape == old.shape
                    and float(np.max(np.abs(key - old))) <= self.OCR_REUSE_DIFF)
        except Exception:
            return False

    def _screen_boxes(self):
        """当前屏的 OCR 框（0.25 s 时间窗 + 1.5 s 同画面复用）；拿不到返回空列表。

        时间戳取 OCR **返回之后**：OCR 本身约 0.6 秒，若在开跑前记时间，
        缓存刚写进去就已经过期，同一帧的第二句判据又会重读一次。
        复用**不续期**：窗口仍从那次真读算起，静止画面最多撑 1.5 s 就必须重读一次，
        免得「只差几个像素」的改动（倒计时进位）被永久当成旧内容。
        """
        cached = getattr(self, '_ocr_cache', None)
        now = time.monotonic()
        if cached is not None:
            age = now - cached[0]
            if age <= self.OCR_CACHE_TTL:
                return cached[1]
            old_key = cached[2] if len(cached) > 2 else None
            if age <= self.OCR_REUSE_TTL and self._screen_still(self._frame_key(), old_key):
                return cached[1]
        boxes = self.ocr() or []
        self._ocr_cache = (time.monotonic(), boxes, self._frame_key())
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

    def wait_until(self, condition, time_out=0, pre_action=None, post_action=None,
                   settle_time=-1, raise_if_not_found=False, poll=None):
        """框架 wait_until 的节流版：条件每评估一次补一拍，别把 CPU 全喂给抓帧。

        框架原实现是 `while not exit_event: pre_action(); next_frame(); condition()`，
        中间没有 sleep，条件里又只是读缓存（OCR 0.25 秒），于是每秒能空转十几次。
        YES-BD2 的每次 `look` 之间都有间隔，这里按同样口径补上。
        """
        gap = self.WAIT_POLL if poll is None else max(0.0, float(poll))

        def paced():
            try:
                return condition()
            finally:
                if gap:
                    self.sleep(gap)

        return super().wait_until(paced, time_out=time_out, pre_action=pre_action,
                                  post_action=post_action, settle_time=settle_time,
                                  raise_if_not_found=raise_if_not_found)

    def screen_texts(self):
        """整屏文本（同帧复用）。一步里多组判据只读这一次。"""
        names = self.names_in(None)
        text = ' | '.join(names)
        # 读到的内容顺手记进现场：卡住时摘要能写「最后在认什么、读到了什么」（BD2 stuck_detail 同款）。
        # 内容没变不重复记，免得把 400 条环形槽刷满。
        if text and text != getattr(self, '_last_read_text', ''):
            self._last_read_text = text
            problem_report.note_read(self, text)
        return names

    def ocr_texts(self, area=None):
        if area is None:
            return self.screen_texts()
        return self.names_in(area)

    def find_text(self, pattern, area=None, reread=True):
        """在 area 里找文本；窄框读空时按 `ocr_reread` 加边放大再读。

        为什么只给窄框加重读：整屏读（`_screen_boxes`）本来就框得松，重读只是多花 0.6 秒；
        真正读空的是窄框——框正好切到字边、字太小、繁体字形糊在一起（戰鬥→戰門）。
        放大重读只在「这次读空」时付第二次钱，命中时行为与原来完全一致。
        """
        if isinstance(pattern, str):
            pattern = exact(pattern)
        if area is None:
            for box in self._screen_boxes():
                if pattern.search(getattr(box, 'name', '') or ''):
                    return box
            self._note_near_miss(pattern, area)
            return None
        boxes = self.ocr(box=self.box_of_screen(*area), match=pattern)
        if boxes:
            return boxes[0]
        if not reread:
            return None
        screen_height = float(getattr(self, 'height', 0) or 0)
        for wider, height in ocr_reread.reread_plan(area, screen_height):
            if not ocr_reread.cooled(wider):
                continue
            found = self.ocr(box=self.box_of_screen(*wider), match=pattern,
                             target_height=height) if height else self.ocr(
                box=self.box_of_screen(*wider), match=pattern)
            if found:
                self.log_debug(f'窄框读空，放大 {height}px 后读到 {found[0].name!r}（区域 {area}）')
                return found[0]
        self._note_near_miss(pattern, area)
        return None

    def _note_near_miss(self, pattern, area=None):
        """判据没命中时记下最像的一行——只记录，绝不因此放宽判据（S12 的教训）。"""
        try:
            need = plain_text(pattern)
            seen = self.ocr_texts(area)
            near = near_miss.closest(need, seen)
            if not near:
                return None
            near_miss.note(need, near, area or '整屏')
            self.log_info(f'{near_miss.NEAR_MISS_LABEL}：想找「{need}」，读到「{near}」')
            return near
        except Exception:
            return None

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

    # 「点了之后有没有判据」的记账（迁移期用，见 UnconfirmedClick）。
    # 带判据的入口把 _confirming 置真，期间发生的点击不算裸点；其余点击每发生一次记一笔。
    # 任务把 confirm_clicks 打开后，裸点直接抛——迁移到哪个任务，就开到哪个任务。
    def _unconfirmed_count(self):
        return int(getattr(self, '_unconfirmed', 0) or 0)

    @contextmanager
    def expects(self, label):
        """这个块里发生的点击，算「随后有判据」。"""
        previous = getattr(self, '_confirming', False)
        self._confirming = True
        try:
            yield
        finally:
            self._confirming = previous

    def _note_unconfirmed(self, kind, name=None):
        if getattr(self, '_confirming', False):
            return
        count = self._unconfirmed_count() + 1
        self._unconfirmed = count
        label = name or '-'
        self.log_debug(f'未确认点击（{kind}）：{label}，本轮第 {count} 次')
        if getattr(self, 'confirm_clicks', False):
            raise UnconfirmedClick(f'点击「{label}」之后没有判据（{kind}）')

    def click_text(self, pattern, area=None, time_out=5, after_sleep=0.5, name=None):
        if isinstance(pattern, str):
            pattern = contains(pattern)
        box = self.wait_until(lambda: self.find_text(pattern, area), time_out=time_out)
        if not box:
            # 到点还没读到：先按 YES-BD2 的 look_again 多看一会儿（容忍偶发漏读、加载抖动），
            # 还没有才失败。grace 取本研究项目 2 秒：这里已经等过 time_out，再等 5 秒太拖。
            box = self.look_again(lambda: self.find_text(pattern, area),
                                  f'可点击文本 {pattern.pattern}', grace=2.0)
        if not box:
            raise CannotFindException(f'没找到可点击的文本：{pattern.pattern}')
        # 「识别到」不等于「可以点」：浮层/列表还在入场时读到的是动画中间帧，
        # 这时点下去就落空（S46 浮层从 x=734 滑到 476 期间被点）。统一在这里停一拍。
        self._sleep_after_recognition()
        self._note_unconfirmed('click_text', name or pattern.pattern)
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
    _last_click_at = 0.0                  # time.monotonic()，用来算「距上次点击还差多少」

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
        # 「识别到就立刻点」是卡死的主要来源之一（浮层滑入、列表入场时读到的是动画中间帧）。
        # 采样口径约束的是「相邻两次点击的间隔」，不是「每一下都停 0.4 秒」——动作链里已经
        # 等过 2–3 秒（等浮层、位置共识）时再补满 0.4 秒纯属白等（2026-12-07 实测 4.08 s 里占 0.40）。
        self._human_gap_wait()
        self.release_stuck_button()
        if not down_time or down_time < self.CLICK_DOWN_TIME:
            down_time = self.CLICK_DOWN_TIME      # 框架 click_relative 会显式传 0.02，这里抬到下限
        result = super().click(x, y, move_back=move_back, name=name, interval=interval,
                               move=move, down_time=down_time,
                               after_sleep=self._settle(after_sleep), key=key,
                               hcenter=hcenter, vcenter=vcenter)
        self._mark_click()
        return result

    def _mark_click(self):
        """记一次点击的落地时刻；tap_real 也要记，否则物理点击之后的合成点击会白等。"""
        self._last_click_at = time.monotonic()

    def _human_gap_wait(self):
        """补足「距上一次点击」还不够 HUMAN_CLICK_GAP 的那点时间。

        本轮还没点过就什么都不等：规则要的是「别比人快」，不是「第一下也要等 0.4 秒」。
        """
        gap = float(getattr(self, "HUMAN_CLICK_GAP", 0) or 0)
        if gap <= 0:
            return
        last = float(getattr(self, "_last_click_at", 0.0) or 0.0)
        if not last:
            return
        wait = gap - (time.monotonic() - last)
        if wait > 0:
            self.sleep(wait)

    def click_rel(self, x, y, after_sleep=0.5, name=None, move=True):
        self._note_unconfirmed('click_rel', name)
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
            with self.expects(label):
                self.click_rel(x, y, after_sleep=after_sleep, name=click_name)
            if self.wait_screen(texts, time_out=wait_time, area=area):
                return True
            self.log_warning(f'点「{label}」后 {wait_time:g} 秒没等到 {list(texts)}')
        return False

    def press_until(self, label, press, arrived, nexts=None, key=None, fixed=None,
                    harmless=True, polls=3, poll=None):
        """按一下 → 用「认画面」代替「等一个判据」，返回 NextOutcome。

        出处 YES-BD2 utils/press_next.py。卡住的典型形态不是「点了没反应」，而是点完之后
        画面变成了第三种东西（弹窗、加载、被引导强制切页）——只盯一个判据就会空转到超时。
        这里把等待换成分类：认得出的按表处理（每种最多 HANDLE_LIMIT 次），认不出的不猜。

        `harmless=False` 给「会花钱/会改状态」的按钮：只做「多看 + 处理已知页面」，绝不补按。
        """
        with self.expects(label):
            return press_next.press_next(
                label, press, list(nexts or []),
                read=self.ocr_texts,
                arrived=lambda payload: bool(arrived()),
                sleep=self.sleep,
                log=self.log_info,
                key=key,
                fixed=fixed,
                harmless=harmless,
                polls=polls,
                poll=press_confirm.POLL_SECONDS if poll is None else poll,
            )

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
            if attempt >= tries:
                # 最后一轮还是没到位：不再「原地点一次」，按补救顺序来（多看→关弹窗→补按）。
                outcome = self.press_until(
                    label,
                    lambda: self.click(box, after_sleep=after_sleep, name=f'{label}(补救)'),
                    lambda: self.has_any(texts, expect_area),
                    nexts=[press_next.Next('弹窗', self._closing_words_shown, self.close_popup)],
                )
                if outcome:
                    return True
                self.log_warning(f'点「{label}」补救后仍未到位：{outcome}')
                return False
            self.log_warning(f'点「{label}」后 {wait_time:g} 秒没等到 {list(texts)}')
        return False

    def _closing_words_shown(self, seen):
        """这一帧里有没有「知道了/关闭/取消/跳过」这类可关的弹窗文案。"""
        return any(word in text for word in self.CLOSE_TEXTS for text in (seen or []))

    # ---------------- 可选确认框 ----------------

    def click_popup_confirm(self, name='弹窗确定'):
        """点居中弹窗里的红色「确定」（左边是「取消」，不能点错）。"""
        box = self.find_text(exact('确定'), area=POPUP_CONFIRM_AREA)
        if box:
            self.click(box, after_sleep=0.5, name=name)
        else:
            self.click_rel(*POPUP_CONFIRM_BTN, after_sleep=0.5, name=f'{name}(兜底)')

    def confirm_popup(self, texts, name, wait_time=POPUP_WAIT):
        """可选确认框：出现就点「确定」，等不到就返回 False 继续往下走。

        点完要确认弹窗真的没了：这是「点了没反应」最常见的形态——确认框还在，
        后面所有判据都隔着它读屏（YES-BD2 press_confirm 的四档 reason）。
        补按只在「文案还在」时发生，弹窗已经被点掉就不会再往那个位置点一下。
        """
        pattern = re.compile('|'.join(re.escape(t) for t in texts))
        if not self.wait_until(lambda: self.has_text(pattern), time_out=wait_time):
            self.log_info(f'没出现「{name}」弹窗，继续')
            return False
        self.press_and_confirm(
            name,
            press=self.click_popup_confirm,
            confirmed=lambda: not self.has_text(pattern),
            still_before=lambda: self.has_text(pattern),
            time_out=POPUP_WAIT,
        )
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
        boxes = self._screen_boxes()          # 一次读屏，所有判据共用
        strict = self.names_in(BOTTOM_NAV_STRICT, boxes)
        # 第一路：底栏两组同时命中才算主城：左下【模拟战】聊天栏会滚出「主线」「挑战」，
        # 单条「任一命中」会被聊天点亮（stalls.md S12 / pitfalls #20）。
        if (any(t in n for t in MAIN_TEXTS_GROUP_A for n in strict)
                and any(t in n for t in MAIN_TEXTS_GROUP_B for n in strict)):
            return True
        # 排除竞技场、副本页：这些页面的按钮与赛季文案会掉进底栏区
        if any(t in n for t in MAIN_EXCLUDE for n in self.names_in(None, boxes)):
            return False
        # 第二路（YES-BD2 home_cues_shown 的三路 OR，这里取其中「左列菜单」那一路）：
        # 底栏被活动挂件或弹窗挡住时，左侧竖排菜单仍露在外面；要求两组各自命中，
        # 与第一路同强度，只是换一路证据，没有放宽阈值。
        left = self.names_in(HOME_LEFT_AREA, boxes)
        left_hits = sum(1 for group in HOME_LEFT_GROUPS
                        if any(word in name for word in group for name in left))
        if left_hits >= HOME_LEFT_REQUIRED:
            return True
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

    def _progress_budget(self, before, stuck):
        """一份等待预算：卡住 / 加载 / 变三条命分开算（YES-BD2 wait_limits）。"""
        return wait_limits.ProgressWait(
            before, stuck=stuck, loading=wait_limits.LOADING_MAX_SECONDS,
            changed_loading=wait_limits.CHANGED_LOAD_SECONDS,
            popups=wait_limits.POPUP_CLOSES_MAX)

    def wait_screen(self, texts, time_out=15, area=None, stuck=None):
        """等页面出现。三种结局分开：出现 / 画面卡住 / 一直加载到上限。

        出处 YES-BD2 `wait_limits.ProgressWait`：把「等 15 秒没等到」拆成「它卡住了」
        与「它还在加载」——前者立刻返回失败好让外壳留现场，后者继续等（加载本来就不动）。
        判卡与关弹窗都在预算里做，本方法不再自己写一套计时。
        """
        stuck = wait_limits.STUCK_SECONDS if stuck is None else float(stuck)
        deadline = time.monotonic() + max(0.0, float(time_out))
        budget = self._progress_budget(None, stuck)
        wait_limits.set_popup_closer(self.close_popup)
        try:
            while True:
                self.next_frame()
                self.invalidate_ocr()
                if self.has_any(texts, area):
                    return True
                now = time.monotonic()
                if now >= deadline:
                    self.log_info(f'等「{texts}」{float(time_out):g} 秒没等到：{budget.why()}')
                    return False
                frame = self.grab()
                if budget.done(frame, now):
                    if budget.stuck():
                        self.log_info(f'等「{texts}」时卡住：{budget.why()}')
                        return False
                    if budget.loaded():
                        # 加载到上限：说明确实在加载，重新开一份预算继续等，由 time_out 兜底
                        self.log_info(f'等「{texts}」：{budget.why()}')
                        budget = self._progress_budget(self.grab(), stuck)
                self.sleep(0.5)
        finally:
            wait_limits.set_popup_closer(None)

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
            if not foreground:
                # 第三级（YES-BD2 _click_caption）：AttachThreadInput 被系统拒时，
                # 真点一下标题栏——鼠标落在非客户区由系统直接激活窗口，比反复 SetForegroundWindow 稳。
                if self._click_caption(hwnd):
                    self.sleep(0.35)
                    foreground = win32gui.GetForegroundWindow() == hwnd
            self.log_info(f'激活游戏窗口 {"成功" if foreground else "未拿到前台"}')
            return foreground
        except Exception as error:
            self.log_info(f'激活游戏窗口异常（{error!r}）')
            return False

    @staticmethod
    def caption_point(hwnd):
        """标题栏上一个安全的点：客户区左上角往上 12px、往右取客户区宽度的 1/4。

        取 1/4 是为了避开右上角的最小化/关闭按钮；取固定 12px 是因为标题栏高度随 DPI 变，
        但无论 96 还是 144 DPI，客户区上沿往上 12px 都落在标题栏里。
        """
        import win32gui
        _left, _top, right, _bottom = win32gui.GetClientRect(hwnd)
        x, y = win32gui.ClientToScreen(hwnd, (0, 0))
        return int(x + max(80, right // 4)), int(y - 12)

    def _click_caption(self, hwnd=None):
        """真点一下窗口标题栏，让系统把它切到前台；成功返回 True。"""
        hwnd = hwnd or self.game_hwnd()
        if not hwnd:
            return False
        try:
            from pynput.mouse import Button, Controller
            point = self.caption_point(hwnd)
        except Exception as error:
            self.log_info(f'点标题栏不可用（{error!r}）')
            return False
        try:
            mouse = Controller()
            mouse.position = point
            mouse.press(Button.left)
            self.sleep(0.06)
            mouse.release(Button.left)
            self.log_info(f'点标题栏激活窗口 {point}')
            return True
        except Exception as error:
            self.log_info(f'点标题栏失败（{error!r}）')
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

    def post_swipe(self, x1, y1, x2, y2, duration=0.6, settle_time=0.2):
        """后台拖动：与后台点击走同一条 PostMessage 通路，不抢前台鼠标。

        这只是给框架 `swipe_relative` 一个说人话的名字——本项目所有「拖列表」本来就走它
        （DungeonTask.py:1300 副本挑战左侧 boss 栏、DungeonTask.py:1616 预设栏、
        GrimTask.py:419 横向、PigTask.py:311 长拖），内核是
        `BaseTask.swipe` → `executor.interaction.swipe` → PostMessage 按住发
        WM_MOUSEMOVE，和点击同一条通路。

        什么时候**不能**用它：拖的落点是「列表里某张卡片的文字」时，游戏会把这一下判成
        点列表项而不是拖动（S19/S27 都是这个形状），那种地方仍要 `drag_real_line` 走
        前台物理拖动。
        """
        try:
            self.swipe_relative(x1, y1, x2, y2, duration=float(duration),
                                settle_time=float(settle_time))
            self.sleep(max(0.0, float(settle_time)))
            self.invalidate_ocr()
            return True
        except Exception as error:
            self.log_info(f'后台拖动失败（{type(error).__name__}: {error}）')
            return False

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
        self._note_unconfirmed('tap_real', name)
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
        self._mark_click()
        self.log_info(f'物理点击 {name or ""} ({rel_x:.3f},{rel_y:.3f}) → 屏幕 ({x},{y})')
        if after_sleep:
            self.sleep(after_sleep)

    def tap_box_real(self, box, after_sleep=0.8, name=None):
        """按 OCR 框中心的物理点击。"""
        # 2026-12-07 修正：原实现取 box.x / box.y（框的左上角），docstring 却写「中心」。
        # 短按钮勉强点得中，长文本（「巡夜星姬·夜离」「前往挑战」）会偏到左上半字。
        cx = float(box.x) + max(1.0, float(getattr(box, 'width', 0) or 0)) / 2.0
        cy = float(box.y) + max(1.0, float(getattr(box, 'height', 0) or 0)) / 2.0
        return self.tap_real(cx / float(self.width), cy / float(self.height),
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

    def wait_value(self, read, time_out=None, poll=None, label=''):
        """反复读，读到真值就返回它；超时返回 None。

        和 wait_for 的区别：要的是读到的那个东西（文字框、坐标、字符串），
        不是「条件成没成立」。业务里凡是「等某样东西出现」都该用它，
        不要再写 while + sleep + break。
        """
        time_out = PRESS_CONFIRM_TIMEOUT if time_out is None else time_out
        poll = PRESS_POLL if poll is None else poll
        deadline = time.monotonic() + max(0.0, time_out)
        while True:
            try:
                value = read()
            except TaskDisabledException:
                raise
            except Exception as error:
                self.log_debug(f'wait_value（{label}）读取出错：{error!r}')
                value = None
            if value:
                return value
            if time.monotonic() >= deadline:
                return None
            self.sleep(poll)

    def press_and_confirm(self, name, press, confirmed, watch=True,
                          time_out=None, retry_after=None, retries=1, poll=None,
                          still_before=None):
        """按一下 → 等 confirmed；没确认且画面还停在按之前 → 等 retry_after 再按一次。

        返回 reason：confirmed / confirmed-after-retry / late / moved-on / not-confirmed。
        watch=False 时**永不补按**——会消耗次数/会改状态的按钮必须这样用。
        `still_before` 是「还能按的前提」：补按前它不成立就不补（例如弹窗已经关掉了）。

        判定逻辑只有一份，在 `src/utils/press_confirm.py`（YES-BD2 同款四档 reason）：
        这里只负责把取帧、等待、日志接进去，避免基类与 utils 两套判据各说各话。
        """
        time_out = PRESS_CONFIRM_TIMEOUT if time_out is None else time_out
        retry_after = PRESS_RETRY_AFTER if retry_after is None else retry_after
        with self.expects(name):
            outcome = press_confirm.press_and_confirm(
                name, press, confirmed,
                sleep=self.sleep,
                log=self.log_debug,
                still_before=still_before,
                time_out=time_out,
                retry_after=retry_after,
                retries=0 if not watch else retries,
                poll=PRESS_POLL if poll is None else poll,
                grab=self.grab if watch else None,
                small=small_screen,
            )
        if outcome.reason == 'late':
            self.log_info(f'{name}：补按前已生效（慢响应）')
        elif outcome.reason == 'moved-on':
            self.log_warning(f'{name}：画面已离开按之前的样子但没确认到，交调用方处理')
        elif outcome.reason == 'not-confirmed':
            self.log_warning(f'{name}：按了 {outcome.presses} 次仍未确认')
        elif outcome.reason == 'confirmed-after-retry':
            self.log_warning(f'{name}：{time_out:g} 秒没确认，补按后生效')
        return outcome.reason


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

    # ---- 滚轮与拖拽：对应 BD2 的 wheel_client_real / drag_client ----------
    # 业务只描述「滚几格、拖多久」，每格间隔和按下时长在这里，不散在任务文件里。
    # 2026-12-07 自 DungeonTask / GrimTask 下沉：这两个文件原先各写一套
    # wheel_real / wheel_post / wheel_list / wheel_list_post，碎 sleep 全落在业务层。

    def wheel_env(self):
        """滚轮无效时打现场：谁在前台、光标在哪、光标下是谁、游戏句柄是多少。

        2026-12-06 的教训：滚了 40/80/120 格列表都没动，日志只有「上下滚」，
        看不出是窗口没前台、还是鼠标压在别的窗口上。
        """
        try:
            import win32gui
        except Exception:
            return '（win32gui 不可用）'
        parts = []
        try:
            import ctypes
            foreground = ctypes.windll.user32.GetForegroundWindow()
            parts.append(f'前台=0x{foreground:X}({win32gui.GetClassName(foreground)})')
            point = ctypes.wintypes.POINT()
            ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
            parts.append(f'光标=({point.x},{point.y})')
            under = ctypes.windll.user32.WindowFromPoint(point)
            parts.append(f'光标下=0x{under:X}({win32gui.GetClassName(under)})')
            hwnd = self.game_hwnd()
            parts.append(f'游戏窗口=0x{hwnd:X}' if hwnd else '游戏窗口=未知（没找到 UnrealWindow）')
        except Exception as error:
            parts.append(f'取现场失败（{error!r}）')
        return ' '.join(parts)

    def wheel_client_real(self, relative_point, notches, interval=0.12, after_sleep=0.0, name=None):
        """前台滚轮：光标移到 relative_point，逐格滚 notches 格（负数向下）。

        逐格发是因为游戏只认单格 delta，一次发多格会被吞。
        interval 是两格之间的间隔，各页按实测给（列表页 0.02、通用 0.12）。
        """
        try:
            from pynput.mouse import Controller
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'（{name or "滚轮"}）pynput 不可用：{error!r}')
            return False
        notches = int(notches)
        if not notches:
            return True
        screen_x, screen_y = self.screen_point(*relative_point)
        mouse = Controller()
        old = mouse.position
        step = 1 if notches > 0 else -1
        try:
            self.clear_pressed()
            mouse.position = (screen_x, screen_y)
            self.sleep(0.08)
            for _ in range(abs(notches)):
                if self.stop_requested():
                    break
                mouse.scroll(0, step)
                self.sleep(interval)
            self.sleep(after_sleep)
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'（{name or "滚轮"}）滚动失败：{error!r}')
            return False
        finally:
            mouse.position = old
        self.log_info(f'（{name or "滚轮"}）{"上滚" if notches > 0 else "下滚"} {abs(notches)} 格')
        return True

    def wheel_post_real(self, relative_point, notches, interval=0.12, after_sleep=0.0, name=None):
        """PostMessage 滚轮：不动光标，适合 UE 后台窗口。

        游戏按 3 格一档处理，所以每 3 格发一次消息。
        """
        try:
            import win32con
            import win32gui
        except TaskDisabledException:
            raise
        except Exception as error:
            self.log_info(f'（{name or "滚轮"}）win32 不可用：{error!r}')
            return False
        hwnd = self.game_hwnd()
        if not hwnd:
            self.log_warning(f'（{name or "滚轮"}）没有游戏窗口，跳过')
            return False
        notches = int(notches)
        if not notches:
            return True
        screen_x, screen_y = self.screen_point(*relative_point)
        lparam = ((screen_y & 0xFFFF) << 16) | (screen_x & 0xFFFF)
        delta = 360 if notches > 0 else -360
        wparam = ((delta & 0xFFFF) << 16) & 0xFFFFFFFF
        for _ in range(max(1, abs(notches) // 3)):
            if self.stop_requested():
                break
            win32gui.PostMessage(hwnd, win32con.WM_MOUSEWHEEL, wparam, lparam)
            self.sleep(interval)
        self.sleep(after_sleep)
        self.log_info(f'（{name or "滚轮"}）消息滚轮 {"上滚" if notches > 0 else "下滚"} {abs(notches)} 格')
        return True

    def drag_client(self, start, end, duration=0.7, after_sleep=0.0, name=None):
        """客户区两点之间拖一下（相对坐标）：start/end 形如 (0.15, 0.80)。

        物理拖拽，走 drag_real_line（mouse.move 位移，UE 才认）。
        """
        self.drag_real_line(start[0], start[1], end[0], end[1], duration=duration)
        self.sleep(after_sleep)
        self.log_info(f'（{name or "拖拽"}）{start} → {end}')
        return True
