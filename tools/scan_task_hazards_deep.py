"""静态体检 v2：只看三类能直接导致「卡住」的结构问题，输出判据而不是行号清单。

v1 报的是「模式命中」，其中一半是误报（有硬 deadline 的短循环、配置声明）。
v2 改成按 AST 判「循环有没有出口」「异常有没有留下东西」「等待有没有上限」：

1. 循环无出口：`while True/条件` 的循环体里既没有 return/raise/break，也没有
   deadline 比较、`stop_requested()`、`wait_until`、有上限的 for —— 这就是死循环。
2. 异常只记日志：`except` 块里只有 log_* / pass / continue，且没有 record_failure / fail / raise。
3. 等待无上限：`wait_until(...)` / `wait_screen(...)` 的 time_out 缺失或 <= 0。

用法：python tools/scan_task_hazards.py --deep
"""

from __future__ import annotations

import ast
import io
import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / 'src' / 'tasks'

EXIT_CALLS = {'stop_requested'}
WAIT_CALLS = {'wait_until', 'wait_for', 'wait_screen', 'press_and_confirm'}
FAIL_CALLS = {'fail', 'record_failure', 'note_problem'}
LOG_PREFIX = 'log_'
DEADLINE_NAMES = {'deadline', 'time_out', 'timeout', 'elapsed', 'tries', 'rounds', 'attempt'}


def source(node: ast.AST, text: str) -> str:
    return ast.get_source_segment(text, node) or ''


def calls(node: ast.AST):
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            yield child


def call_name(call: ast.Call) -> str:
    func = call.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ''


def has_exit(node: ast.AST) -> bool:
    """循环体里有没有真正的出口。"""
    for child in ast.walk(node):
        if isinstance(child, (ast.Return, ast.Raise, ast.Break)):
            return True
        if isinstance(child, ast.Call):
            name = call_name(child)
            if name in EXIT_CALLS:
                return True
            for keyword in child.keywords:
                if keyword.arg in ('time_out', 'timeout', 'time_out_seconds'):
                    value = keyword.value
                    if isinstance(value, ast.Constant) and isinstance(value.value, (int, float)) and value.value > 0:
                        return True
        if isinstance(child, ast.Compare):
            segment = ast.dump(child)
            if any(name in segment for name in DEADLINE_NAMES):
                return True
        if isinstance(child, ast.For):
            return True
    return False


def except_is_silent(handler: ast.ExceptHandler) -> bool:
    kept = False
    for statement in handler.body:
        if isinstance(statement, ast.Pass):
            continue
        if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
            name = call_name(statement.value)
            if name.startswith(LOG_PREFIX):
                continue
            if name in FAIL_CALLS:
                kept = True
                continue
        if isinstance(statement, (ast.Raise,)):
            kept = True
            continue
        if isinstance(statement, ast.Continue):
            continue
        # 其他语句（赋值、if 等）按「有处置」处理，避免误报
        kept = True
    return not kept


def wait_without_limit(node: ast.AST, text: str) -> str | None:
    for call in calls(node):
        name = call_name(call)
        if name not in WAIT_CALLS:
            continue
        keywords = {keyword.arg: keyword.value for keyword in call.keywords}
        value = keywords.get('time_out', keywords.get('timeout'))
        if value is None:
            # 位置参数里带超时的写法（极少），按有无上限判
            if len(call.args) >= 2:
                second = call.args[1]
                if isinstance(second, ast.Constant) and isinstance(second.value, (int, float)) and second.value > 0:
                    continue
            return f'{name}() 没有 time_out'
        if isinstance(value, ast.Constant) and isinstance(value.value, (int, float)) and value.value <= 0:
            return f'{name}(time_out={value.value}) 等于没有上限'
    return None


def check(path: Path) -> list[str]:
    text = io.open(path, encoding='utf-8').read()
    tree = ast.parse(text, filename=str(path))
    lines = text.splitlines()
    out: list[str] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.While) and not has_exit(node):
            out.append(f'{path.name}:{node.lineno} 循环无出口 | {lines[node.lineno - 1].strip()[:120]}')
        if isinstance(node, ast.ExceptHandler) and except_is_silent(node):
            out.append(f'{path.name}:{node.lineno} 异常只记日志 | {lines[node.lineno - 1].strip()[:120]}')
        reason = wait_without_limit(node, text)
        if reason:
            out.append(f'{path.name}:{getattr(node, "lineno", 0)} 等待无上限 | {reason}')
    return out


def main() -> int:
    paths = sorted(p for p in TASKS.glob('*.py') if not p.name.startswith('__'))
    total = 0
    for path in paths:
        try:
            findings = check(path)
        except SyntaxError as error:
            print(f'{path.name}: 语法错误 {error}')
            continue
        total += len(findings)
        if findings:
            print(f'\n== {path.name}（{len(findings)}）==')
            for line in findings:
                print('  ' + line)
    print(f'\n合计 {total} 处')
    return 0


if __name__ == '__main__':
    sys.exit(main())
