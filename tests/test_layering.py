"""分层约束的机器检查：依赖只能单向，谁都不许回头。

可靠的不是文档里那句「不要反向 import」，而是这里——一旦有人写了，
`python -m unittest discover -s tests` 立刻红。

规则（照 YES-BD2 docs/architecture.md 的依赖方向）：
- 工具层（src/utils）不许 import 任务层或界面层；
- 补丁层（src/compat）不许 import 任务层或界面层；
- 任务层（src/tasks）不许 import 界面层；
- 界面层（src/ui）可以 import 任务层（按钮要能拉起任务）。
"""

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src'

# 层 → 它不许碰的层
FORBIDDEN = {
    'utils': {'tasks', 'ui'},
    'compat': {'tasks', 'ui'},
    'tasks': {'ui'},
}


def _imported_modules(path):
    """取一个文件里所有 import 的目标模块名（含 from ... import）。"""
    text = path.read_text(encoding='utf-8', errors='ignore')
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                names.append(node.module)
    return names


def _layer_of(module):
    parts = module.split('.')
    if len(parts) >= 2 and parts[0] == 'src':
        return parts[1]
    return None


class TestLayering(unittest.TestCase):
    def test_no_upward_imports(self):
        broken = []
        for layer, banned in FORBIDDEN.items():
            folder = SRC / layer
            if not folder.exists():
                continue
            for path in sorted(folder.rglob('*.py')):
                for module in _imported_modules(path):
                    target = _layer_of(module)
                    if target in banned:
                        broken.append(f'{path.relative_to(ROOT)} → {module}')
        self.assertEqual([], broken, '分层被打破：\n' + '\n'.join(broken))

    def test_every_layer_exists(self):
        """目录真的存在时才有意义，防止规则因为路径改名而静默失效。"""
        self.assertTrue((SRC / 'utils').is_dir())
        self.assertTrue((SRC / 'tasks').is_dir())


if __name__ == '__main__':
    unittest.main()
