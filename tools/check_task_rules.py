"""业务脚本纪律门禁：只允许变好，不允许变坏。

判定的是「业务层有没有自己写等待/循环/异常」，不是代码风格：

  sleep            self.sleep( 调用次数（业务层不该靠猜时长推进）
  big_sleep        after_sleep >= 1.5 的次数（点完等两秒，判据应该接住）
  while            业务层自己写的循环（应该换成 wait_screen / wait_until / press_until）
  except           业务层 catch 次数（只允许包住「记录后重抛」）
  except_pass      except: pass（吞掉，连日志都没有）
  bare_while_true  while True（必须先有 stop_requested 出口）

用法：
    python tools/check_task_rules.py --write     # 记录当前基线（迁移起点）
    python tools/check_task_rules.py             # 与基线比较，变差就非零退出
    python tools/check_task_rules.py --all       # 打印全表

基线是「欠账」不是「许可」：迁移一个文件就 --write 一次，数字只能降。
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / 'src' / 'tasks'
BASELINE = ROOT / 'tools' / 'task_rules_baseline.json'

# 基类与外壳负责实现机制，不在被检查范围；run_log 是 IO 辅助。
SKIP = {'BaseEtheriaTask.py', 'EtheriaOneTimeTask.py', 'run_log.py', '__init__.py'}

RULES = {
    'sleep': re.compile(r'self\.sleep\('),
    'big_sleep': re.compile(r'after_sleep\s*=\s*([0-9.]+)'),
    'while': re.compile(r'^\s*while\s+', re.M),
    'except': re.compile(r'^\s*except\b', re.M),
    'except_pass': re.compile(r'except[^\n]*:\s*\n\s*pass\b', re.M),
    'bare_while_true': re.compile(r'^\s*while\s+True\s*:', re.M),
}

ORDER = ('sleep', 'big_sleep', 'while', 'except', 'except_pass', 'bare_while_true')


def count_file(path):
    text = path.read_text(encoding='utf-8')
    counts = {}
    for name, rx in RULES.items():
        hits = 0
        for match in rx.finditer(text):
            line_start = text.rfind('\n', 0, match.start()) + 1
            line_end = text.find('\n', match.start())
            line = text[line_start:line_end if line_end >= 0 else len(text)]
            if line.strip().startswith('#'):
                continue
            if name == 'big_sleep':
                # 只有「点完干等 1.5 秒以上」才算欠账；0.4–0.5 是判据接住前的正常停一拍。
                try:
                    if float(match.group(1)) < 1.5:
                        continue
                except ValueError:
                    continue
            hits += 1
        counts[name] = hits
    return counts


def scan():
    result = {}
    for path in sorted(TASKS.glob('*.py')):
        if path.name in SKIP:
            continue
        counts = count_file(path)
        if any(counts.values()):
            result[path.name] = counts
    return result


def totals(table):
    total = {name: 0 for name in ORDER}
    for counts in table.values():
        for name in ORDER:
            total[name] += counts.get(name, 0)
    return total


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except Exception:
        pass

    parser = argparse.ArgumentParser()
    parser.add_argument('--write', action='store_true', help='把当前数字记成基线')
    parser.add_argument('--all', action='store_true', help='打印全表')
    args = parser.parse_args()

    table = scan()
    total = totals(table)

    if args.write:
        BASELINE.write_text(json.dumps(table, ensure_ascii=False, indent=2, sort_keys=True),
                            encoding='utf-8')
        print('基线已写入', BASELINE)
        print(' '.join(f'{name}={total[name]}' for name in ORDER))
        return 0

    if args.all:
        header = 'file'.ljust(28) + ''.join(name.rjust(14) for name in ORDER)
        print(header)
        for name in sorted(table):
            row = name.ljust(28) + ''.join(str(table[name].get(k, 0)).rjust(14) for k in ORDER)
            print(row)
        print('-' * len(header))
        print('合计'.ljust(28) + ''.join(str(total[k]).rjust(14) for k in ORDER))
        return 0

    if not BASELINE.exists():
        print('没有基线，先跑 --write')
        return 2

    baseline = json.loads(BASELINE.read_text(encoding='utf-8'))
    worse = []
    for name, counts in table.items():
        old = baseline.get(name, {})
        for key in ORDER:
            if counts.get(key, 0) > old.get(key, 0):
                worse.append((name, key, old.get(key, 0), counts.get(key, 0)))
    # 新出现的文件按 0 起点算
    for name in baseline:
        if name not in table:
            continue

    if worse:
        print('纪律变差了（这些指标只能降）：')
        for name, key, old, new in worse:
            print(f'  {name}: {key} {old} -> {new}')
        return 1

    better = [(name, key, baseline[name][key], table[name].get(key, 0))
              for name in table for key in ORDER
              if name in baseline and table[name].get(key, 0) < baseline[name].get(key, 0)]
    if better:
        print('比基线更好了（记得 --write 收紧）：')
        for name, key, old, new in better:
            print(f'  {name}: {key} {old} -> {new}')
    print(' '.join(f'{name}={total[name]}' for name in ORDER))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
