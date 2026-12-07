"""一次性静态体检：把业务脚本里反复出现、会直接导致「卡住」的写法扫出来。

用法（项目根目录）：
    python tools/scan_task_hazards.py

只看扫描结果，不改任何文件。检查的六类模式都来自已发生的卡住案例：
- 空读数短路：`if now and now == before` —— OCR 一读空，判据永不成立（S15 / S56）
- 忽略前台结果：单独一行 `self.ensure_foreground()` —— 后台合成拖拽会被 UE 丢掉
- 裸吞异常：`except Exception: pass` —— 出问题没有任何现场
- 跨轮实例状态：`__init__` 里建的 dict/list，第二次 run 时还带着上一轮的结论
- 大固定等待：`self.sleep(>=1.5)` / `after_sleep >= 1.5`
- 无停止出口：`while True:` 却不查 `stop_requested`
"""

from __future__ import annotations

import ast
import io
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / 'src' / 'tasks'

EMPTY_SHORT = re.compile(r'if\s+(\w+)\s+and\s+\1\s*==')
FRONT_IGNORED = re.compile(r'^\s*self\.ensure_foreground\(\)\s*$')
BARE_PASS = re.compile(r'except[^:\n]*:\s*pass\s*$')
BIG_SLEEP_SELF = re.compile(r'self\.sleep\(\s*([0-9]+(?:\.[0-9]+)?)\s*\)')
BIG_SLEEP_AFTER = re.compile(r'after_sleep\s*=\s*([0-9]+(?:\.[0-9]+)?)')
WHILE_TRUE = re.compile(r'^\s*while\s+True\s*:')
BARE_CLICK = re.compile(r'self\.(?:tap_real|tap_box_real|click_rel)\(')
JUDGE_WORDS = (
    'wait_until', 'wait_value', 'wait_for', 'wait_screen',
    'has_text', 'has_any', 'find_text', 'screen_texts',
    'press_and_confirm', 'expects', 'if ', 'while ',
)


def _lines(path: Path) -> list[str]:
    return io.open(path, encoding='utf-8').read().splitlines()


def check_file(path: Path) -> list[str]:
    out: list[str] = []
    lines = _lines(path)
    text = '\n'.join(lines)
    tree = ast.parse(text, filename=str(path))

    for number, line in enumerate(lines, 1):
        if EMPTY_SHORT.search(line):
            out.append(f'{path.name}:{number} 空读数短路 | {line.strip()[:140]}')
        if FRONT_IGNORED.match(line):
            out.append(f'{path.name}:{number} 忽略前台结果 | {line.strip()[:140]}')
        if BARE_PASS.search(line):
            out.append(f'{path.name}:{number} 裸吞异常 | {line.strip()[:140]}')
        match = BIG_SLEEP_SELF.search(line)
        if match and float(match.group(1)) >= 1.5:
            out.append(f'{path.name}:{number} 固定等待 {match.group(1)}s | {line.strip()[:140]}')
        match = BIG_SLEEP_AFTER.search(line)
        if match and float(match.group(1)) >= 1.5:
            out.append(f'{path.name}:{number} 点后固定 {match.group(1)}s | {line.strip()[:140]}')
        # 直点之后紧接固定等待、且四行内没有任何判据：点完就睡，账本里会记「未确认点击」。
        # 判据常写在更远的循环层，所以只抓「点 → sleep」这个确定形态，避免噪声。
        if not path.name.startswith('Base') and BARE_CLICK.search(line):
            window = '\n'.join(lines[number:number + 4])
            if 'self.sleep(' in window and not any(word in window for word in JUDGE_WORDS):
                out.append(f'{path.name}:{number} 直点未跟判据 | {line.strip()[:140]}')

    # __init__ 里建的可变实例状态：只报告，人工判断是否跨轮残留
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == '__init__':
            for item in node.body:
                if not isinstance(item, ast.Assign):
                    continue
                for target in item.targets:
                    if not isinstance(target, ast.Attribute):
                        continue
                    if isinstance(item.value, (ast.Dict, ast.List, ast.Set)):
                        out.append(
                            f'{path.name}:{item.lineno} 可变实例状态 | '
                            f'self.{target.attr} = {type(item.value).__name__.lower()}()'
                        )

    # while True 里没有 stop_requested
    for node in ast.walk(tree):
        if not isinstance(node, ast.While) or not isinstance(node.test, ast.Constant):
            continue
        if node.test.value is not True:
            continue
        body = ast.get_source_segment(text, node) or ''
        if 'stop_requested' not in body:
            out.append(f'{path.name}:{node.lineno} while True 无停止出口 | 循环体里没有 stop_requested')
    return out


def main() -> int:
    if not TASKS.is_dir():
        print(f'找不到任务目录：{TASKS}')
        return 1
    total = 0
    for path in sorted(TASKS.glob('*.py')):
        if path.name.startswith('__'):
            continue
        try:
            findings = check_file(path)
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
