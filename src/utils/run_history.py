"""每一轮跑完记一行账：哪个任务、什么时候、跑了多久、结果、原因。

为什么不只靠日志：日志会被清、会被刷、会分成很多行，事后想回答「这次跑了多久、
上一次是什么结果、哪个任务总在失败」要翻半天。这里一行一条 JSON，追加写，不覆盖。

只记账，不参与判定——写失败也只是少一条记录，绝不影响任务本身。
出处 YES-BD2 scheduler / run_history 的账本思想（本项目不做定时调度，只留账）。
"""

import json
import time
from pathlib import Path

# 与 problem_report 同根：项目根/logs
ROOT = Path(__file__).resolve().parents[2] / 'logs'
FILE_NAME = 'run_history.jsonl'
# 账本保留天数（超过的在启动时清一次）
KEEP_DAYS = 30
# 单次写入的字段长度上限，避免把整段异常栈塞进去
REASON_LIMIT = 200


def path(root=None):
    return Path(root or ROOT) / FILE_NAME


def row(task, started, result, reason='', stage=''):
    """组装一条记录。`started` 是 time.monotonic() 读数。"""
    now = time.time()
    return {
        'task': type(task).__name__ if not isinstance(task, str) else task,
        'at': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now)),
        'seconds': round(max(0.0, time.monotonic() - float(started)), 2),
        'result': str(result or ''),
        'reason': str(reason or '')[:REASON_LIMIT],
        'stage': str(stage or '')[:REASON_LIMIT],
    }


def append(record, root=None):
    """追加一行；任何失败都吞掉（记账不能影响任务）。"""
    try:
        target = path(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + '\n')
        return True
    except Exception:
        return False


def recent(limit=50, root=None):
    """最近 N 条（新的在前）；文件不存在返回空列表。"""
    target = path(root)
    if not target.exists():
        return []
    rows = []
    try:
        with open(target, encoding='utf-8', errors='ignore') as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    except Exception:
        return []
    return rows[-int(limit):][::-1]


def clean(days=KEEP_DAYS, root=None):
    """按天清理老记录：保留最近 days 天。"""
    target = path(root)
    if not target.exists():
        return 0
    cutoff = time.time() - max(1, int(days)) * 86400
    kept, dropped = [], 0
    try:
        with open(target, encoding='utf-8', errors='ignore') as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    at = time.mktime(time.strptime(json.loads(line).get('at', ''),
                                                   '%Y-%m-%d %H:%M:%S'))
                except Exception:
                    kept.append(line)
                    continue
                if at >= cutoff:
                    kept.append(line)
                else:
                    dropped += 1
        if dropped:
            with open(target, 'w', encoding='utf-8') as handle:
                for line in kept:
                    handle.write(line + '\n')
    except Exception:
        return 0
    return dropped
