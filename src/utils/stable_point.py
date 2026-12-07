"""点之前先看它稳不稳：多帧共识，取簇中心。

为什么单帧不行：浮层滑入、列表入场、页码翻动时，第一帧读到的坐标是动画中间帧。
stalls.md S46 就是浮层从 x=734 滑到 x=476 期间被点，差 258px 直接点空。

做法（出处 YES-BD2 src/utils/image_utils.py:88-236 stable_match_consensus）：

1. 连看若干帧，每帧要么读到坐标，要么空；
2. 按中心聚类：和簇中心曼哈顿距离 ≤ 半径的归一堆；
3. 有效簇要求：命中帧数 ≥ `minimum_hits`，**最后 `trailing_hits` 帧必须全中**（这一条是关键：
   光「大部分帧都看到」不足以证明它停住了，必须证明「最近它在原地」）；
4. 簇内散布（各点到中心的平均距离）≤ `maximum_spread`，否则还在动；
5. 返回簇内各点中位数——不用均值（均值会被一两个离群点拉走），也不用最大簇的质心。

代价：默认 6 帧 × 0.1s ≈ 1 秒内看完，只对「点错就卡死」的按钮用；普通按钮仍单帧点。
"""

REFERENCE_WIDTH = 1920.0
REFERENCE_HEIGHT = 1080.0

# 采样间隔
SAMPLE_INTERVAL = 0.1
# 至少要看的帧数 / 最多看多少帧
WINDOW_SAMPLES = 6
MAX_SAMPLES = 14
# 有效簇最少命中帧数
MINIMUM_HITS = 5
# 最后几帧必须全中
TRAILING_HITS = 3
# 聚类半径 / 允许散布（都以 1920 宽为基准，实际按屏宽缩放）
CLUSTER_RADIUS_REFERENCE = 24.0
MAXIMUM_SPREAD_REFERENCE = 12.0


def scaled(value, screen_width):
    """把以 1920 为基准的像素阈值换算到当前屏宽。"""
    if not screen_width:
        return float(value)
    return float(value) * float(screen_width) / REFERENCE_WIDTH


class Consensus:
    """一次共识的结果。`ok` 为真才有 `center`。"""

    __slots__ = ('ok', 'center', 'hits', 'spread', 'samples', 'why')

    def __init__(self, ok, center=None, hits=0, spread=None, samples=0, why=''):
        self.ok = bool(ok)
        self.center = center
        self.hits = int(hits)
        self.spread = spread
        self.samples = int(samples)
        self.why = why

    def __bool__(self):
        return self.ok

    def __repr__(self):
        return f'Consensus(ok={self.ok}, {self.center}, hits={self.hits}, why={self.why!r})'


def _median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2.0


def cluster(points, radius):
    """按中心聚类，返回按大小降序的簇列表；每簇是下标列表。"""
    remaining = list(range(len(points)))
    groups = []
    while remaining:
        seed = points[remaining[0]]
        group = []
        rest = []
        for index in remaining:
            x, y = points[index]
            if abs(x - seed[0]) + abs(y - seed[1]) <= radius:
                group.append(index)
            else:
                rest.append(index)
        groups.append(group)
        remaining = rest
    groups.sort(key=len, reverse=True)
    return groups


def consensus(samples, *, screen_width=REFERENCE_WIDTH, cluster_radius=CLUSTER_RADIUS_REFERENCE,
              maximum_spread=MAXIMUM_SPREAD_REFERENCE, minimum_hits=MINIMUM_HITS,
              trailing_hits=TRAILING_HITS):
    """`samples` 是逐帧读数列表，元素为 (x, y) 或 None。

    返回 `Consensus`：ok=True 时 `center` 是簇内中位数坐标（像素）。
    """
    samples = list(samples or [])
    total = len(samples)
    points = []
    for sample in samples:
        if sample is None:
            continue
        try:
            points.append((float(sample[0]), float(sample[1])))
        except (TypeError, IndexError, ValueError):
            continue
    if total == 0:
        return Consensus(False, samples=0, why='没有采样')
    if not points:
        return Consensus(False, samples=total, why=f'{total} 帧都没读到')

    radius = scaled(cluster_radius, screen_width)
    spread_limit = scaled(maximum_spread, screen_width)
    groups = cluster(points, radius)
    best = groups[0]
    if len(groups) > 1 and len(groups[0]) == len(groups[1]):
        return Consensus(False, samples=total, hits=len(best),
                         why='两个位置命中数相同，认不出哪个是对的')

    if len(best) < max(1, int(minimum_hits)):
        return Consensus(False, samples=total, hits=len(best),
                         why=f'最多只有 {len(best)} 帧落在同一处（要 {minimum_hits} 帧）')

    # 最后 N 帧必须全中：证明「它最近是停着的」，而不只是「大部分时候能看到」
    if trailing_hits:
        recent = [s for s in samples[-int(trailing_hits):] if s is not None]
        if len(recent) < int(trailing_hits):
            return Consensus(False, samples=total, hits=len(best),
                             why=f'最后 {trailing_hits} 帧里有帧没读到')
        tail_center = (_median([p[0] for p in recent]), _median([p[1] for p in recent]))
        off = max(abs(p[0] - tail_center[0]) + abs(p[1] - tail_center[1]) for p in recent)
        if off > radius:
            return Consensus(False, samples=total, hits=len(best),
                             why=f'最近 {trailing_hits} 帧还在移动（最大偏 {off:.0f}px）')

    center = (_median([points[i][0] for i in best]), _median([points[i][1] for i in best]))
    spread = sum(abs(points[i][0] - center[0]) + abs(points[i][1] - center[1]) for i in best) / len(best)
    if spread > spread_limit:
        return Consensus(False, center=center, samples=total, hits=len(best), spread=spread,
                         why=f'同一处来回抖 {spread:.0f}px（上限 {spread_limit:.0f}）')
    return Consensus(True, center=center, hits=len(best), spread=spread, samples=total,
                     why=f'{len(best)}/{total} 帧落在同一处，抖动 {spread:.1f}px')
