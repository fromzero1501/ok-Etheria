"""一次性补丁：业务 run() 里 `except TaskDisabledException: log_info(...)` 吞掉停止请求，补一行 re-raise。

背景：ok-Etheria 已有统一收口（BaseEtheriaTask._run_once 会把 result 置 STOPPED、_finish_failed 存现场），
但业务层先把停止异常吃掉，会让「停止」晚一步落到外壳，且容易演化成「停止后继续做下一步」。
YES-BD2 的口径是停止一律穿透（`except TaskDisabledException: raise`）。

用法（项目根目录）：python tools/patch_stop_rethrow.py [--apply]
不带 --apply 只打印将改哪几行。
"""

from __future__ import annotations

import io
import os
import shutil
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / 'src' / 'tasks'
TARGETS = [
    'ArenaTask.py', 'AssocTask.py', 'DungeonTask.py',
    'GrimTask.py', 'PigTask.py', 'RaceCheerTask.py', 'SampleTask.py',
]


def patch(path: Path, apply: bool) -> list[int]:
    lines = io.open(path, encoding='utf-8').read().splitlines()
    changed: list[int] = []
    out: list[str] = []
    for index, line in enumerate(lines):
        out.append(line)
        if line.strip() != 'except TaskDisabledException:':
            continue
        if index + 1 >= len(lines):
            continue
        following = lines[index + 1]
        stripped = following.strip()
        if not stripped.startswith('self.log_info('):
            continue
        indent = len(line) - len(line.lstrip())
        if len(following) - len(following.lstrip()) <= indent:
            continue
        out.append(' ' * (indent + 4) + 'raise')
        changed.append(index + 2)
    if apply and changed:
        shutil.copy2(path, path.with_suffix(path.suffix + '.bak_20261207_stop'))
        io.open(path, 'w', encoding='utf-8', newline='').write('\n'.join(out) + '\n')
    return changed


def main() -> int:
    apply = '--apply' in sys.argv
    total = 0
    for name in TARGETS:
        path = TASKS / name
        if not path.exists():
            print(f'跳过（不存在）：{name}')
            continue
        changed = patch(path, apply)
        total += len(changed)
        if changed:
            print(f'{name}: 第 {changed} 行后补 raise')
        else:
            print(f'{name}: 无需改动')
    print(f'\n合计 {total} 处', '已写入' if apply else '（预览，未写入）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
