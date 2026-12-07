"""黑匣子：任务失败/卡住时，把「现场」留下来。

日志本身会滚、截图会被下一次覆盖、用户截图往往只有最后一秒。所以这里单独留一份：

- 环形日志：最近 RING_SIZE 行（含时间、级别、模块），任务一结束就冻结成一个文件；
- 关键帧：失败那一帧（缩到 FRAME_WIDTH 宽）+ 失败前 BEFORE_FRAMES 张小帧（看出「怎么走到这一步」）；
- 一行摘要：任务名 / 结果 / 卡在哪一步 / 读到了什么 / 原因；
- 去重：同一任务同一原因 REPEAT_SECONDS 内不重复写（避免「每 10 秒写一次」把磁盘写满）。

用法（基类的外壳里已经接好，业务不用管）：

    with run_scope(self):
        ...
        note_frame(self.grab())
        note_stuck(self, '等挑战按钮')

出处：YES-BD2 src/tasks/problem_report.py（1161 行）。这里保留六要素与降落点，
去掉「跑图跑商」相关的业务指纹。
"""

import json
import logging
import os
import time
from pathlib import Path

import numpy as np

# 存放根：<项目>/screenshots/problem_report
ROOT = Path(__file__).resolve().parents[2] / 'screenshots' / 'problem_report'
# 保留天数（超过的在开跑时清掉）
KEEP_DAYS = 7
# 环形日志保留行数
RING_SIZE = 600
# 摘要里带几行日志
LOG_LINES = 6
# 失败帧宽度（等比缩）
FRAME_WIDTH = 1920
# 「失败前」小帧：几张、间隔几秒、宽度
BEFORE_FRAMES = 5
BEFORE_GAP = 2.0
BEFORE_WIDTH = 480
# 同一任务同一原因的最短重复间隔
REPEAT_SECONDS = 120.0
# 摘要里原因最多多少字
NOTE_CHARS = 320

# 一次 run 的结局
DONE = '完成'
FAILED = '失败'
ABORTED = '中断'
STOPPED = '已停止'
ERROR = '异常'
SETUP = '启动失败'


class _Ring(logging.Handler):
    """把最近的日志行留在内存里。不写文件、不改级别、不影响根 logger 的其他 handler。"""

    def __init__(self, capacity=RING_SIZE):
        super().__init__(level=logging.DEBUG)
        self.capacity = int(capacity)
        self.lines = []

    def emit(self, record):
        try:
            self.lines.append(self.format(record))
            if len(self.lines) > self.capacity:
                del self.lines[:len(self.lines) - self.capacity]
        except Exception:
            pass

    def text(self, count=LOG_LINES):
        return list(self.lines[-int(count):])


_ring = _Ring()
_ring.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s'))
_attached_to = None
_scope = None            # 当前 run_scope 的 state dict
_last_written = {}       # (task, key) -> 时间戳


def _attach():
    """挂到根 logger；ok-script 启动时会重置 handler，所以每次开跑都要确认一次。"""
    global _attached_to
    root = logging.getLogger()
    if _ring not in root.handlers:
        root.addHandler(_ring)
    _attached_to = id(root)


def install_log_ring():
    _attach()


def scrub(text):
    """去掉可能出现在路径/日志里的 Windows 用户名。"""
    if not text:
        return text
    for key in ('USERPROFILE', 'USERNAME'):
        value = os.environ.get(key)
        if value:
            text = str(text).replace(value, '<用户>')
    return text


def fold(lines):
    """同文不同数字折成一行 + 次数，摘要不臃肿。"""
    seen = {}
    order = []
    for line in lines:
        key = ''.join(ch for ch in str(line) if not ch.isdigit())
        if key not in seen:
            seen[key] = [0, str(line)]
            order.append(key)
        seen[key][0] += 1
    return [f'{seen[k][1]}' + (f'（×{seen[k][0]}）' if seen[k][0] > 1 else '') for k in order]


class _Scope:
    """一次 run 的现场。"""

    def __init__(self, task):
        self.task = getattr(task, 'name', '') or type(task).__name__
        self.started = time.time()
        self.result = None
        self.problem = None
        self.step = None
        self.reading = None
        self.frames = []          # [(时间, 数组)]
        self.notes = []
        self.written = False

    def note_frame(self, frame):
        if frame is None or getattr(frame, 'size', 0) == 0:
            return
        self.frames.append((time.time(), frame.copy()))
        keep = BEFORE_FRAMES + 1
        if len(self.frames) > keep:
            del self.frames[:len(self.frames) - keep]


def run_scope(task):
    """`with run_scope(self):` —— 只有最外层留记录，嵌套调用直接透传。"""
    return _ScopeCtx(task)


class _ScopeCtx:
    def __init__(self, task):
        self.task = task
        self.previous = None

    def __enter__(self):
        global _scope
        _attach()
        self.previous = _scope
        if _scope is not None:
            return _scope            # 已经在一次 run 里，不再套
        _scope = _Scope(self.task)
        return _scope

    def __exit__(self, exc_type, exc, tb):
        global _scope
        if self.previous is not None:
            return False
        scope, _scope = _scope, None
        if scope is None:
            return False
        if scope.result is None:
            # 外壳已经判过结论的（停止/失败/异常）不要被这里的猜测覆盖
            if exc is not None:
                scope.result = STOPPED if exc_type and exc_type.__name__ == 'TaskDisabledException' else ERROR
            else:
                scope.result = DONE
        # 正常完成与用户主动停止都不留现场：那不是故障，留了只是噪音
        if scope.result not in (DONE, STOPPED):
            write(scope)
        return False


def current():
    return _scope


def note_stage(task, step):
    """记「现在在哪一步」——卡住时这一句最有用。"""
    if _scope is not None:
        _scope.step = str(step)[:NOTE_CHARS]
    try:
        task._why = str(step)
    except Exception:
        pass


def note_read(task, reading):
    """记「最后读到了什么」——区分「判据没命中」和「页面真的不一样」。"""
    if _scope is not None:
        _scope.reading = str(reading)[:NOTE_CHARS]


def note_frame(task, frame=None):
    if frame is None:
        try:
            frame = task.frame
        except Exception:
            frame = None
    if _scope is not None:
        _scope.note_frame(frame)


def note_stuck(task, label):
    note_stage(task, label)
    if _scope is not None:
        _scope.problem = f'卡在「{label}」'


def note_give_up(task, label, note=''):
    note_stage(task, label)
    if _scope is not None:
        _scope.problem = f'放弃「{label}」{("：" + note) if note else ""}'


def note_problem(task, how, note=''):
    """记一次失败；一次 run 只留第一条（后面的多是它的连锁反应）。"""
    if _scope is not None:
        _scope.result = _scope.result or how
        if not _scope.problem:
            _scope.problem = str(note)[:NOTE_CHARS]
    note_stage(task, note)


def _resize(frame, width):
    if frame is None or width <= 0:
        return frame
    height, w = frame.shape[:2]
    if w <= width:
        return frame
    step = max(1, int(round(w / float(width))))
    return frame[::step, ::step]


def _save_image(path, frame):
    try:
        import cv2
        cv2.imwrite(str(path), frame)
        return True
    except Exception:
        try:
            from PIL import Image
            Image.fromarray(frame[:, :, ::-1] if frame.ndim == 3 else frame).save(str(path))
            return True
        except Exception:
            return False


def write(scope):
    """落盘一份现场；同一任务同一原因 REPEAT_SECONDS 内不重复写。"""
    key = (scope.task, (scope.problem or '')[:80])
    now = time.time()
    last = _last_written.get(key)
    if last is not None and (now - last) < REPEAT_SECONDS:
        return None
    _last_written[key] = now

    stamp = time.strftime('%Y%m%d_%H%M%S', time.localtime(scope.started))
    folder = ROOT / stamp[:8] / f'{scope.task}_{stamp}_{scope.result or FAILED}'
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except Exception:
        return None

    lines = fold([scrub(x) for x in _ring.text(LOG_LINES)])
    summary = [
        f'任务：{scope.task}',
        f'结果：{scope.result or FAILED}',
        f'开始：{time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(scope.started))}',
        f'用时：{time.time() - scope.started:.1f}s',
        f'卡在：{scope.step or "-"}',
        f'读到：{scope.reading or "-"}',
        f'原因：{scope.problem or "原因没有记录到，请看摘要里的游戏画面"}',
        '',
        '最近日志：',
        *lines,
    ]
    try:
        (folder / 'summary.txt').write_text(scrub('\n'.join(summary)), encoding='utf-8')
        (folder / 'record.json').write_text(json.dumps({
            'task': scope.task, 'result': scope.result, 'started': scope.started,
            'step': scope.step, 'reading': scope.reading, 'problem': scrub(scope.problem or ''),
            'log': [scrub(x) for x in _ring.text(LOG_LINES)],
        }, ensure_ascii=False, indent=2), encoding='utf-8')
    except Exception:
        pass

    if scope.frames:
        _, last_frame = scope.frames[-1]
        _save_image(folder / 'frame.png', _resize(last_frame, FRAME_WIDTH))
        before = scope.frames[:-1][-BEFORE_FRAMES:]
        for index, (_, frame) in enumerate(before, 1):
            _save_image(folder / f'before_{index}.png', _resize(frame, BEFORE_WIDTH))

    scope.written = True
    return folder


def clean_old(days=KEEP_DAYS):
    """删掉超过保留天数的目录（在开跑前调用一次）。"""
    if not ROOT.exists():
        return 0
    cutoff = time.time() - days * 86400
    removed = 0
    for day in ROOT.iterdir():
        try:
            if day.is_dir() and day.stat().st_mtime < cutoff:
                for child in sorted(day.rglob('*'), reverse=True):
                    child.unlink() if child.is_file() else child.rmdir()
                day.rmdir()
                removed += 1
        except Exception:
            continue
    return removed


def records(limit=20):
    """最近几份现场（按目录名倒序）。"""
    if not ROOT.exists():
        return []
    folders = [p for p in ROOT.glob('*/*') if p.is_dir()]
    folders.sort(key=lambda p: p.name, reverse=True)
    return folders[:limit]


def find(keyword):
    """按任务名/原因关键字找现场。"""
    hit = []
    for folder in records(1000):
        summary = folder / 'summary.txt'
        if keyword in folder.name or (summary.exists() and keyword in summary.read_text(encoding='utf-8', errors='ignore')):
            hit.append(folder)
    return hit


def full_log_text(path):
    summary = Path(path) / 'summary.txt'
    if not summary.exists():
        return ''
    return summary.read_text(encoding='utf-8', errors='ignore')


def ring_lines(count=LOG_LINES):
    return _ring.text(count)
