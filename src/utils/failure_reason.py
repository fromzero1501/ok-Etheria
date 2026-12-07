"""任务结束时，给用户一句能看懂的原因。

痛点：失败后界面只显示「失败」，用户不知道卡在哪、读到什么、该改哪。
这里从三个来源凑一句人话（优先级从高到低）：

1. `task._why` —— 基类一路记下来的「当前阶段 / 卡在哪」；
2. `task.info` 里的 Error 项 —— 任务自己 `info_set` 过的那句；
3. 本轮最后一条有内容的日志 —— 兜底。

都没有就明说「原因没有记录到」，不编。

出处：YES-BD2 src/tasks/failure_reason.py（132 行）。
"""

# 三个来源都空时的说法
NO_REASON = '原因没有记录到，请看摘要里的游戏画面'
# 一句话最多多少字
REASON_LIMIT = 60
# 这些状态是「还没认真开始」，不算失败原因
_EMPTY_STATUS = {'', '-', '启动', '开始', '运行中'}
# 「启动 xxx / 开始 xxx」这种只有任务名的行，不能当原因
_START_WORDS = ('启动', '开始', '正在启动')


def started_only(line):
    """只有「启动 xx」这一层信息行，说明还没进业务，不算原因。"""
    text = (line or '').strip()
    if not text:
        return True
    if text in _EMPTY_STATUS:
        return True
    return any(text.startswith(word) and len(text) <= len(word) + 20 for word in _START_WORDS)


def _short(text):
    text = ' '.join(str(text or '').split())
    if len(text) <= REASON_LIMIT:
        return text
    return text[:REASON_LIMIT - 1] + '…'


def _from_why(task):
    why = getattr(task, '_why', None)
    if why and str(why).strip():
        return _short(why)


def _from_info(task):
    info = getattr(task, 'info', None)
    if not isinstance(info, dict):
        return None
    for key in ('Error', '错误', '原因'):
        value = info.get(key)
        if value and str(value).strip():
            return _short(value)
    return None


def _from_log(task, since=None):
    try:
        from src.utils import problem_report
        lines = problem_report.ring_lines(30)
    except Exception:
        lines = []
    for line in reversed(lines):
        text = line.split(': ', 1)[-1] if ': ' in line else line
        if not text.strip() or started_only(text):
            continue
        return _short(text)
    return None


def reason_for(task, *, since=None, status_before=None):
    """给本次失败凑一句原因。永远有返回值（最差是 NO_REASON）。"""
    if status_before is not None and str(status_before).strip() in _EMPTY_STATUS:
        # 状态一直没变过，说明卡在起点，仍给最短的说明
        pass
    for pick in (_from_why, _from_info, lambda t: _from_log(t, since)):
        try:
            value = pick(task)
        except Exception:
            value = None
        if value:
            return value
    return NO_REASON


def ensure(task, *, since=None, status_before=None):
    """失败时调用：把原因写进 task.info，并把状态行补齐。返回那句原因。"""
    reason = reason_for(task, since=since, status_before=status_before)
    try:
        current = str(task.info_get('status') or '') if hasattr(task, 'info_get') else ''
    except Exception:
        current = ''
    try:
        if not current:
            task.info_set('status', f'失败：{reason}')
        elif '失败' in current and reason not in current:
            task.info_set('status', f'{current}｜{reason}')
        task.info_set('Error', reason)
    except Exception:
        pass
    return reason
