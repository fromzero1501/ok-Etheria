"""一次性任务的统一前置守卫（混入类）。

约定：具体任务的 run() 先调用 super().run() 过守卫，再执行自己的 do_run()；
守卫不通过时抛 TaskDisabledException，由任务自己捕获后安静退出。

这里另外承担一件事：把每次运行的结果记进 run_log（框架不存运行历史）。
状态判定：
  - 正常返回                → done
  - TaskDisabledException    → skip（手动停止 / 守卫不通过）
  - 其它异常                 → fail
任务自身 catch 掉异常时（三个任务都这么写，避免 executor 弹错误框），
外层看不到异常，所以任务在 except 里要调一次 self.record_failure(e)。
"""

import os
import time

from ok import PostMessageInteraction, TaskDisabledException


class EtheriaOneTimeTask:

    def run(self, *args, **kwargs):
        # 延迟导入：src.tasks 包初始化时不要在模块顶层反向 import 自己的子模块
        from src.tasks import run_log

        # 计时起点用执行器开跑前打的点（含守卫），没有就退回现在。
        # 记录不能写在这里：各任务都是「先 super().run() 过守卫，再执行 do_run()」，
        # 在这里落盘只会量到守卫里的 0.5 秒 sleep，真实工作量全在 super().run() 返回之后。
        # 所以这里只记状态，真正写记录放到 disable()——框架在 run() 结束后才调它。
        self._run_started = float(getattr(self, 'start_time', 0) or 0) or time.time()
        # 每次运行都要重新允许收尾：否则同一个任务对象跑第二次时
        # 上一轮留下的 True 会让「撤下最前端」整段跳过（2026-12-06 真机）
        self._game_restored = False
        self._run_status = None
        self._run_note = ''
        self._run_logged = False
        self._run_failure = None
        try:
            result = self._run_guarded(*args, **kwargs)
        except TaskDisabledException as error:
            self._run_status = run_log.SKIP
            self._run_note = str(error) or '任务跳过'
            raise
        except Exception as error:
            self._run_status = run_log.FAIL
            self._run_note = f'{type(error).__name__}: {error}'
            raise
        return result

    def record_failure(self, error):
        """任务自己吞掉异常时调用，让外层记成失败。"""
        self._run_failure = error

    def disable(self):
        """框架在 run() 结束后（以及点停止时）调这里，用时的终点就在这一刻。

        这里任何一步都不许把异常冒出去：disable() 抛异常会让「停止」失败、任务卡在运行态
        （2026-12-06 03:06 真机踩过：写运行记录的方法被上一次补丁误删，停止直接报
        AttributeError）。所以两步各自兜住，最后一定执行 super().disable()。
        """
        try:
            self._write_run_log()
        except Exception as error:
            self._safe_log(f'写运行记录失败（不影响停止）：{type(error).__name__}: {error}')
        try:
            self._restore_game_background()
        except Exception as error:
            self._safe_log(f'收尾失败（不影响停止）：{type(error).__name__}: {error}')
        return super().disable()

    def _safe_log(self, message):
        try:
            self.log_warning(message)
        except Exception:
            pass

    def _restore_game_background(self):
        """脚本结束或被中止后，把游戏从最前端撤下来（**不关游戏**）。

        用户口径（2026-12-06）：「不是关掉游戏，是不让它最前端。超异象狂潮是前台任务开始前
        会提到最前端，如果终止或结束，需要恢复原状（非最前端）。」
        顺序（用户 2026-12-06 16:41「取消最前端即可，不需要把游戏置到最底端」）：
        取消置顶 → 若它仍是前台窗口，把前台交回宿主应用。不压 z 序底部、不最小化。
        闸门：只在这次真跑过时动手；队列里还有任务/作业就留给下一个；一轮只做一次；
        OK_KEEP_GAME=1 可临时关掉。
        """
        if not getattr(self, '_run_started', None):
            return
        if getattr(self, '_game_restored', False):
            return  # disable() 可能被调两次（异常路径 + 收尾），只做一次
        if os.environ.get('OK_KEEP_GAME') == '1':
            self.log_info('收尾：OK_KEEP_GAME=1，游戏窗口保持原样')
            return
        executor = getattr(self, 'executor', None)
        queue = [task for task in (getattr(executor, 'onetime_task_queue', None) or [])
                 if task is not self]
        if queue:
            names = '、'.join(getattr(task, 'name', '?') for task in queue[:3])
            self.log_info(f'收尾：队列里还有 {len(queue)} 个任务（{names}），游戏窗口保持前台')
            return
        jobs = list(getattr(executor, '_job_queue', None) or [])
        if jobs:
            self.log_info(f'收尾：还有 {len(jobs)} 个作业在排队，游戏窗口保持前台')
            return
        try:
            import win32con
            import win32gui
        except Exception as error:
            self.log_warning(f'收尾失败：窗口操作不可用（{error!r}）')
            return
        hwnd = self._game_hwnd()
        if not hwnd:
            self.log_info('收尾：没拿到游戏窗口句柄，跳过')
            return
        self._game_restored = True
        try:
            flags = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE
            win32gui.SetWindowPos(hwnd, win32con.HWND_NOTOPMOST, 0, 0, 0, 0, flags)
            self.log_info('收尾：游戏窗口已取消置顶（不置底、不最小化）')
            if win32gui.GetForegroundWindow() != hwnd:
                return
            host = self._host_hwnd()
            if host:
                try:
                    win32gui.SetForegroundWindow(host)
                except Exception as error:
                    self.log_info(f'收尾：把前台交回 ok-Etheria 失败（{error!r}）')
            if win32gui.GetForegroundWindow() == hwnd:
                self.log_info('收尾：游戏仍是前台窗口（宿主没拿到前台），不再压底、不最小化')
            else:
                self.log_info('收尾：前台已交给 ok-Etheria')
        except Exception as error:
            self.log_warning(f'收尾失败：{type(error).__name__}: {error}')

    def _game_hwnd(self):
        manager = getattr(getattr(self, 'executor', None), 'device_manager', None)
        window = getattr(manager, 'hwnd_window', None)
        return getattr(window, 'hwnd', None) if window is not None else None

    @staticmethod
    def _host_hwnd():
        """找宿主应用（ok-Etheria 自己）的主窗口：本进程、可见、有标题的 Qt 窗口。"""
        try:
            import win32gui
            import win32process
        except Exception:
            return None
        mine = os.getpid()
        found = []

        def walk(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd)
            if not title:
                return True
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid != mine:
                return True
            if not win32gui.GetClassName(hwnd).startswith('Qt'):
                return True
            found.append(hwnd)
            return False

        try:
            win32gui.EnumWindows(walk, None)
        except Exception:
            pass
        return found[0] if found else None

    def _write_run_log(self):
        # 默认 True：没进过 run() 的任务（如滚动测试）不写记录
        if getattr(self, '_run_logged', True) or not getattr(self, '_run_started', None):
            return
        self._run_logged = True
        from src.tasks import run_log

        name = getattr(self, 'name', None) or self.__class__.__name__
        status = self._run_status
        note = self._run_note
        if status is None:
            failure = getattr(self, '_run_failure', None)
            if failure is None:
                status = run_log.DONE
            else:
                status = run_log.FAIL
                note = str(failure)
        run_log.add(name, status, self._run_started, note=note)

    def _run_guarded(self, *args, **kwargs):
        # 游戏刚启动、截图管线刚建好时常有一两秒空窗；直接判死会把「还没就绪」说成「未连接」，
        # 用户看到的就是「点了一键，日志说游戏未连接，其实游戏已经开着」。
        if not self.scene.capture_ready() and not self.executor.connected():
            self.log_info('还没连上游戏，最多等 8 秒（刚启动时窗口/截图就绪要一会儿）')
            if not self.wait_until(self._game_connected, time_out=8, settle_time=0.5):
                self.log_warning('游戏未连接（窗口或进程未找到），本次任务跳过')
                raise TaskDisabledException('游戏未连接')

        try:
            frame = self.executor.frame
        except Exception:
            frame = None

        if frame is None:
            self.log_warning('未能取到游戏画面，本次任务跳过')
            raise TaskDisabledException('截图未就绪')

        self.scene.set_capture_ready(True)

        # 后台点击模式下先激活交互通道，避免首击丢失
        if isinstance(self.executor.interaction, PostMessageInteraction):
            self.executor.interaction.activate()

        self.sleep(0.5)
        # 这里原来写的是 `return super().run(*args, **kwargs)`。框架 BaseTask.run 是空实现
        # （ok_script-3.0.17/ok/task/task.py:1298 `def run(self): pass`），所以那次调用
        # 从来不会执行业务——业务是各子类 run() 在守卫之后自己调 do_run()。
        # 保留空调用只会让人以为「守卫包住了业务」，实际守卫只包住「连接检查 + 激活通道」。
        return None
