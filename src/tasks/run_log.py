"""任务运行记录（框架不提供，自己记）。

只记「一次任务跑完」这一件事：谁、什么时候、什么结果、用了几秒、附注。
落盘 configs/run_log.json，保留最近 7 天（超期在写入时清理），最多留 500 条。

写入发生在任务线程（任务结束时），读取发生在 GUI 线程（报表页刷新），
所以全程用一把 RLock，写文件走临时文件 + os.replace，避免读到半个 JSON。
"""

import json
import os
import threading
import time
from datetime import datetime

LOG_DIR = 'configs'
LOG_FILE = os.path.join(LOG_DIR, 'run_log.json')

KEEP_DAYS = 7
MAX_ENTRIES = 500

DONE = 'done'
FAIL = 'fail'
SKIP = 'skip'

STATUS_TEXT = {DONE: '完成', FAIL: '失败', SKIP: '跳过'}
STATUS_TONE = {DONE: 'success', FAIL: 'danger', SKIP: 'warning'}

_lock = threading.RLock()


def _load():
    """读全部记录；文件缺失或内容坏了都当空表，不抛异常。"""
    try:
        with open(LOG_FILE, 'r', encoding='utf-8') as fp:
            data = json.load(fp)
    except (OSError, ValueError):
        return []
    entries = data.get('entries') if isinstance(data, dict) else data
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict) and entry.get('task')]


def _save(entries):
    os.makedirs(LOG_DIR, exist_ok=True)
    payload = {'version': 1, 'entries': entries[-MAX_ENTRIES:]}
    tmp = LOG_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fp:
        json.dump(payload, fp, ensure_ascii=False)
    os.replace(tmp, LOG_FILE)


def add(task, status, started, ended=None, note=''):
    """追加一条记录并返回它。异常一律吞掉——记录不该影响任务本身。"""
    ended = time.time() if ended is None else ended
    entry = {
        'task': str(task),
        'status': status,
        'start': float(started),
        'end': float(ended),
        'seconds': round(max(0.0, float(ended) - float(started)), 1),
        'note': str(note or '')[:200],
    }
    try:
        with _lock:
            entries = _load()
            entries.append(entry)
            cutoff = time.time() - KEEP_DAYS * 86400
            entries = [item for item in entries if float(item.get('start') or 0) >= cutoff]
            _save(entries)
    except Exception:
        pass
    return entry


def _start_of_today():
    return datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def is_today(value) -> bool:
    """时间戳是不是落在今天（用于「今天已完成」判定）。"""
    try:
        moment = datetime.fromtimestamp(float(value))
    except (TypeError, ValueError, OSError):
        return False
    return moment.date() == datetime.now().date()


def entries(days_back=0):
    """days_back=0 取今天；1 取昨天至今；以此类推。"""
    with _lock:
        all_entries = _load()
    if days_back <= 0:
        since = _start_of_today()
    else:
        since = _start_of_today() - days_back * 86400
    return [entry for entry in all_entries if float(entry.get('start') or 0) >= since]


def recent(count=200):
    with _lock:
        all_entries = _load()
    return all_entries[-count:]


def latest(task=None):
    """最近一条记录；给了任务名就取这个任务的。"""
    items = recent()
    if task is not None:
        items = [entry for entry in items if entry.get('task') == str(task)]
    return items[-1] if items else None


def latest_any(names):
    """在若干个任务名下取最近的一条（任务改过名时，旧记录还在旧名下）。"""
    if isinstance(names, str):
        names = (names,)
    wanted = {str(name) for name in names or () if name}
    if not wanted:
        return None
    found = None
    for entry in recent():
        if entry.get('task') in wanted:
            found = entry
    return found


def summary(items):
    """{'done': n, 'fail': n, 'skip': n, 'seconds': 总秒数}"""
    result = {DONE: 0, FAIL: 0, SKIP: 0, 'seconds': 0.0}
    for entry in items:
        status = entry.get('status')
        if status in result:
            result[status] += 1
        try:
            result['seconds'] += float(entry.get('seconds') or 0)
        except (TypeError, ValueError):
            pass
    return result


def group_by_task(items):
    """按任务名分组，组内按时间倒序：[(任务名, [记录...]), ...]，组序按最近一次时间倒序。"""
    groups = {}
    for entry in items:
        groups.setdefault(entry.get('task'), []).append(entry)
    ordered = []
    for task, task_entries in groups.items():
        task_entries.sort(key=lambda item: float(item.get('start') or 0), reverse=True)
        ordered.append((task, task_entries))
    ordered.sort(key=lambda pair: float(pair[1][0].get('start') or 0), reverse=True)
    return ordered


def format_clock(timestamp):
    try:
        return datetime.fromtimestamp(float(timestamp)).strftime('%H:%M')
    except (TypeError, ValueError, OSError):
        return '--:--'


def format_seconds(seconds):
    seconds = int(max(0, seconds or 0))
    if seconds < 60:
        return f'{seconds} 秒'
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f'{minutes} 分 {seconds} 秒'
    hours, minutes = divmod(minutes, 60)
    return f'{hours} 小时 {minutes} 分'
