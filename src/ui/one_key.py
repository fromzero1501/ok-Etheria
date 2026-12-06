"""一键完成日常的调度：按「加入一键完成日常」挑任务，依次跑完一轮。

首页「开始」和任务设定页右上角那颗「一键完成日常」是同一件事，所以调度只在这里
写一份：模块级一个 runner，两页都只调 ``start`` / ``stop`` / ``running``，
状态也只有一份（不会出现两页各跑一条链）。

推进靠 ``communicate.task``（任务启停时框架发信号）。运行记录是任务线程写的、
信号是主线程发的，两者之间可能差一拍，所以任务一停先等 ``SETTLE_MS`` 再读记录；
读不到再等一次，两次都读不到就按「完成」放行——宁可多跑一项，也不能把整轮卡死。

一轮的收尾（§ 设定卡片）：
* 「撤下最前」由每个任务自己做完（``EtheriaOneTimeTask`` 原逻辑），这里不碰；
* 「做完关闭游戏」只在这里做一次，且要过两道闸：这一轮是真跑完的（不是手动停止）、
  队列里没有别人排着的任务。
"""

from __future__ import annotations

import logging
import time

from PySide6.QtCore import QTimer

from ok import og
from ok.ui.qt.Communicate import communicate
from ok.ui.qt.tasks.tasks_page import start_task, stop_task

from src.tasks import run_log
from src.ui import prefs

logger = logging.getLogger(__name__)

# 任务停下后先等这么久再读运行记录（框架写记录与发信号不同步）。
SETTLE_MS = 300
# 最多等几拍；都读不到就放行，不让一轮卡在某一项上。
SETTLE_TRIES = 2
# 记录里 end 与这一项开始时刻的容差（秒），用来认「这条记录就是这一项」。
MATCH_SLACK = 2.0


def _executor():
    return getattr(og, 'executor', None)


def tasks():
    """参与一键完成日常的任务，按任务设定页拖出来的顺序（没排过的接在后面）。"""
    executor = _executor()
    items = list(getattr(executor, 'onetime_tasks', None) or [])
    picked = [task for task in items if getattr(task, 'visible', True) and prefs.one_key(task.name)]
    order = prefs.one_key_order()
    if not order:
        return picked
    rank = {name: index for index, name in enumerate(order)}
    return sorted(picked, key=lambda task: rank.get(task.name, len(rank)))


def _busy() -> bool:
    executor = _executor()
    return executor is not None and getattr(executor, 'current_task', None) is not None


class OneKeyRunner:

    def __init__(self):
        self._round = []            # 这一轮要跑的任务，开局定死
        self._finished = set()      # 这一轮已经结算过的任务
        self._running = False
        self._host = None
        self._expect = None         # 正在跑的那一项，用来回查它的结果
        self._since = 0.0           # 这一项的开始时刻
        self._tries = 0
        self._failed = []           # [(任务名, 状态)]
        self._stopped = False       # 用户手动停的，不算「做完」
        self._listening = False

    # --- 查询 ---------------------------------------------------------------------

    def running(self) -> bool:
        return self._running

    def failed(self):
        return list(self._failed)

    # --- 开始 / 停止 ---------------------------------------------------------------

    def start(self, host) -> bool:
        """开始一轮；已经在跑就什么都不做。返回是否真的开跑了。"""
        if self._running:
            return False
        items = tasks()
        if not items:
            host.show_toast('没有加入一键完成日常的任务，去任务设定里打开',
                            title='无法开始', tone='warning')
            return False
        executor = _executor()
        if executor is not None and getattr(executor, 'paused', False):
            try:
                executor.unpause()
            except Exception as error:          # 解不开暂停也得能把一轮开起来
                logger.warning(f'取消暂停失败：{error}')
        self._round = list(items)
        self._finished = set()
        self._failed = []
        self._stopped = False
        self._expect = None
        self._tries = 0
        self._host = host
        self._running = True
        self._listen()
        logger.info(f'一键完成日常开始：{len(self._round)} 项')
        self._next(host)
        return True

    def stop(self, host) -> None:
        """手动停：不算做完，因此这一轮不会关游戏。"""
        self._running = False
        self._stopped = True
        self._expect = None
        self._tries = 0
        executor = _executor()
        current = getattr(executor, 'current_task', None) if executor is not None else None
        if current is None:
            host.show_toast('当前没有运行中的任务', tone='neutral')
            return
        try:
            request = getattr(current, 'request_stop', None)
            if callable(request):
                request()
            stop_task(current)
            host.show_toast('已发送停止请求', tone='success')
        except Exception as error:
            host.show_toast(f'停止失败：{error}', tone='danger')
        logger.info('一键完成日常被手动停止')

    # --- 推进 ---------------------------------------------------------------------

    def _listen(self) -> None:
        if self._listening:
            return
        communicate.task.connect(self._on_task)
        self._listening = True

    def _on_task(self, _task=None) -> None:
        if not self._running or _busy():
            return
        self._tries = 0
        QTimer.singleShot(SETTLE_MS, self._check)

    def _check(self) -> None:
        if not self._running or _busy():
            return
        status = self._status_of_expect()
        if status is None and self._tries < SETTLE_TRIES:
            self._tries += 1
            QTimer.singleShot(SETTLE_MS, self._check)
            return
        task = self._expect
        if task is not None:
            status = status or run_log.DONE
            self._finished.add(task)
            if status != run_log.DONE:
                self._failed.append((task.name, status))
                logger.info(f'一键完成日常：{task.name} {run_log.STATUS_TEXT.get(status, status)}')
        self._expect = None
        self._tries = 0
        if self._failed and not prefs.one_key_run()['continue_on_fail']:
            self._abort(self._host)
            return
        self._next(self._host)

    def _status_of_expect(self):
        """回查这一项最近一条运行记录的状态；还没写出来就返回 None。"""
        task = self._expect
        if task is None:
            return None
        entry = run_log.latest_any(prefs.history_names(task.name))
        if not entry:
            return None
        if float(entry.get('end') or 0) < self._since - MATCH_SLACK:
            return None
        return entry.get('status')

    def _next(self, host) -> None:
        if not self._running:
            return
        if _busy():
            return
        for task in self._round:
            if task in self._finished:
                continue
            self._expect = task
            self._since = time.time()
            self._tries = 0
            try:
                start_task(task, host)
            except Exception as error:
                logger.warning(f'一键完成日常：{task.name} 起不来：{error}')
                self._finished.add(task)
                self._failed.append((task.name, run_log.FAIL))
                continue
            return
        self._finish(host)

    # --- 收尾 ---------------------------------------------------------------------

    def _abort(self, host) -> None:
        self._running = False
        self._stopped = True
        names = '、'.join(name for name, _status in self._failed[:3])
        host.show_toast(f'一键完成日常中止：{names} 没跑成', title='已停止', tone='warning')
        logger.info(f'一键完成日常中止，失败：{self._failed}')

    def _finish(self, host) -> None:
        self._running = False
        done = len(self._round) - len(self._failed)
        failed = len(self._failed)
        config = prefs.one_key_run()
        logger.info(f'一键完成日常跑完：完成 {done} 项，失败 {failed} 项')
        host.show_toast(f'跑完 {len(self._round)} 项 · 完成 {done} · 失败 {failed}',
                        title='一键完成日常', tone='success' if not failed else 'warning')
        if not config['close_game']:
            return
        if config['close_when'] == prefs.CLOSE_SUCCESS and failed:
            logger.info('做完关闭游戏：这一轮有失败项，按设定不关')
            return
        self._close_game(host)

    def _close_game(self, host) -> None:
        executor = _executor()
        queue = [task for task in (getattr(executor, 'onetime_task_queue', None) or [])
                 if task not in self._round]
        if queue:
            logger.info(f'做完关闭游戏：队列里还有 {len(queue)} 个任务，先不关')
            return
        jobs = list(getattr(executor, '_job_queue', None) or [])
        if jobs:
            logger.info(f'做完关闭游戏：还有 {len(jobs)} 个作业在排队，先不关')
            return
        try:
            manager = getattr(executor, 'device_manager', None)
            hwnd_window = getattr(manager, 'hwnd_window', None)
            if manager is None or hwnd_window is None:
                host.log_warning('做完关闭游戏：没找到游戏窗口，跳过')
                return
            exe = getattr(hwnd_window, 'exe_full_path', '') or ''
            if not exe:
                host.log_warning('做完关闭游戏：窗口没记下 exe 路径，跳过')
                return
            logger.info(f'做完关闭游戏：{exe}')
            manager.stop_hwnd()
        except Exception as error:
            host.log_warning(f'做完关闭游戏失败：{type(error).__name__}: {error}')


# 模块级唯一实例：两页共用一条链、一份状态。
runner = OneKeyRunner()
