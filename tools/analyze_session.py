"""采样会话 → pages.json：把「一帧一帧的图」压成「一屏一屏的页面 + 转移图 + 点击归属」。

这是四件事里的第 ①件（采样产物标准化）。产物是后续所有环节的唯一事实源：
  ② 判据反证：用 pages.json 里的 stable（稳定文本）当判据素材，dynamic（每帧都变的）当噪音；
  ③ 离线回放：用它知道这一趟的屏幕序列与每屏的点击，回放器照着跑；
  ④ 页面层：每屏的 novel（本屏独有文本）就是该页的入口判据，transitions 就是转移表。

关键取舍（都是实测逼出来的，不是设计偏好）：
  - 分屏不能靠「文本集合」：同一屏的倒计时/金币/体力每帧都在变，109 帧文本集合 109 个不同，
    去重等于没去重。所以分屏用**图像相似度**，且与运行时同一套数学
    （1/8 步进灰度 + 均差 ≥ FRAME_CHANGE_MIN_DIFF=8.0，抄自 src/tasks/BaseEtheriaTask.py）。
  - 每屏 OCR 取两帧（首帧 + 中间帧）：两份都有的文本才是 stable 判据，只在一份出现的记为 dynamic。
  - 点击不重新对齐时间：采样时点击记录已经带了 file / file_up 字段（点下去时那一帧），
    直接用；再用图片差判断这次点击把画面从哪屏带到了哪屏。

用法：
  python tools/analyze_session.py --session 20261205_023338
  python tools/analyze_session.py --session 20261205_023338 --diff-threshold 8.0
"""

import argparse
import glob
import json
import os
import sys

import cv2
import numpy as np

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(PROJECT_DIR, 'screenshots', 'samples')
OUT_ROOT = os.path.join(PROJECT_DIR, 'cache', 'analysis')

# 与 src/tasks/BaseEtheriaTask.py 完全一致
FRAME_CHANGE_MIN_DIFF = 8.0
KEEP_THRESHOLD = 0.2
# 一屏至少要连续这么多帧才算「真屏」，1 帧的孤立画面记为 transient（过场/动画中间态）
MIN_CLUSTER_FRAMES = 2


def load_frame(path):
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def small_screen(frame):
    """抄 BaseEtheriaTask.small_screen：1/8 采样的灰度图。"""
    if frame is None or frame.size == 0 or frame.ndim < 2:
        return None
    if frame.ndim == 2:
        return frame[::8, ::8].astype(np.float32)
    return frame[::8, ::8, :3].mean(axis=2)


def screen_diff(a, b):
    """两屏的均差；形状不同视为完全不同（返回 255）。"""
    if a is None or b is None or a.shape != b.shape:
        return 255.0
    return float(np.abs(a - b).mean())


def load_jsonl(session_dir, name):
    rows = []
    path = os.path.join(session_dir, name)
    if not os.path.isfile(path):
        return rows
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def load_clicks(session_dir):
    rows = load_jsonl(session_dir, 'clicks.jsonl')
    # 采样监听的是全局鼠标，标题栏 / 别的窗口的点击也会被记下来（pitfalls #8）：
    # 这里只保留落在客户区内的点击，相对坐标越界的一律丢弃。
    keep = [r for r in rows if 0.0 <= r.get('rel_x', -1) <= 1.0 and 0.0 <= r.get('rel_y', -1) <= 1.0]
    return keep


def frame_times(session_dir):
    """file → 该帧的采样时间（秒）。manifest.jsonl 里 t 是本地时间字符串。"""
    from datetime import datetime
    times = {}
    for row in load_jsonl(session_dir, 'manifest.jsonl'):
        stamp, name = row.get('t'), row.get('file')
        if not stamp or not name:
            continue
        try:
            times[name] = datetime.strptime(stamp, '%Y-%m-%d %H:%M:%S.%f').timestamp()
        except ValueError:
            continue
    return times


def build_ocr():
    from onnxocr.onnx_paddleocr import ONNXPaddleOcr
    # 参数照抄 ok/task/TaskExecutor.py 的 onnxocr 分支（运行时日志实测 use_npu=False）
    return ONNXPaddleOcr(use_angle_cls=False, use_npu=False, use_openvino=False)


def ocr_frame(engine, image):
    height, width = image.shape[:2]
    rows = []
    for line in engine.ocr(image) or []:
        for item in line or []:
            if not item or len(item) < 2:
                continue
            pos, (text, conf) = item[0], item[1]
            text = (text or '').strip()
            if not text or conf < KEEP_THRESHOLD:
                continue
            xs = [p[0] for p in pos]
            ys = [p[1] for p in pos]
            rows.append({
                'text': text,
                'conf': round(float(conf), 4),
                'x1': round(min(xs) / width, 4),
                'y1': round(min(ys) / height, 4),
                'x2': round(max(xs) / width, 4),
                'y2': round(max(ys) / height, 4),
                'h': round((max(ys) - min(ys)) / height, 4),
            })
    rows.sort(key=lambda r: (r['y1'], r['x1']))
    return rows


def cluster_frames(files, thumbs, threshold):
    """按「与当前簇代表帧的均差 < 阈值」聚簇；代表帧固定为该簇第一帧，不滚动。"""
    clusters = []
    for name, thumb in zip(files, thumbs):
        if clusters and screen_diff(clusters[-1]['rep_thumb'], thumb) < threshold:
            clusters[-1]['frames'].append(name)
        else:
            clusters.append({'frames': [name], 'rep': name, 'rep_thumb': thumb})
    for c in clusters:
        c.pop('rep_thumb', None)
    return clusters


def group_logical(clusters, threshold):
    """按稳定文本集合的 Jaccard 相似度把画面簇并成逻辑页（并查集，顺序稳定）。"""
    parent = list(range(len(clusters)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        root_i, root_j = find(i), find(j)
        if root_i != root_j:
            parent[max(root_i, root_j)] = min(root_i, root_j)

    sets = [set(c.get('stable') or []) for c in clusters]
    for i in range(len(clusters)):
        for j in range(i + 1, len(clusters)):
            if not sets[i] or not sets[j]:
                continue
            score = len(sets[i] & sets[j]) / len(sets[i] | sets[j])
            if score >= threshold:
                union(i, j)
    grouped = {}
    for i in range(len(clusters)):
        grouped.setdefault(find(i), []).append(i)
    pages = []
    for page_id, members in enumerate(sorted(grouped.values(), key=lambda m: m[0])):
        frames = []
        for index in members:
            frames.extend(clusters[index]['frames'])
        pages.append({
            'id': page_id,
            'clusters': members,
            'frame_count': len(frames),
            'rep_frame': clusters[members[0]]['frames'][0],
        })
    return pages


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--session', required=True)
    parser.add_argument('--diff-threshold', type=float, default=FRAME_CHANGE_MIN_DIFF)
    parser.add_argument('--no-ocr', action='store_true', help='只做分屏与点击归属，不跑 OCR')
    parser.add_argument('--ocr-min-frames', type=int, default=1,
                        help='帧数达到这个值才对其 OCR（默认 1：过场帧也要有文本，否则独有文本统计会虚高）')
    parser.add_argument('--logical-threshold', type=float, default=0.85,
                        help='文本集合 Jaccard 达到这个值即并成同一逻辑页')
    parser.add_argument('--settle-seconds', type=float, default=1.2,
                        help='点击后多少秒的画面算「点完落到了哪一屏」')
    args = parser.parse_args()

    session_dir = os.path.join(SAMPLES, args.session)
    if not os.path.isdir(session_dir):
        print(f'会话目录不存在：{session_dir}')
        return 2
    out_dir = os.path.join(OUT_ROOT, args.session)
    os.makedirs(out_dir, exist_ok=True)

    files = sorted(os.path.basename(p) for p in glob.glob(os.path.join(session_dir, '*.jpg')))
    if not files:
        print('没有帧文件')
        return 2

    frames = {}
    thumbs = []
    for name in files:
        image = load_frame(os.path.join(session_dir, name))
        if image is None:
            thumbs.append(None)
            continue
        frames[name] = image
        thumbs.append(small_screen(image))
    height, width = next(iter(frames.values())).shape[:2]
    print(f'帧数 {len(files)}  画面 {width}x{height}')

    clusters = cluster_frames(files, thumbs, args.diff_threshold)
    print(f'分屏（阈值 {args.diff_threshold}）: {len(clusters)} 簇，'
          f'其中 {sum(1 for c in clusters if len(c["frames"]) >= MIN_CLUSTER_FRAMES)} 个稳定屏')

    # 帧 → 簇 的映射（用于点击归属与转移图）
    frame_to_cluster = {}
    for index, c in enumerate(clusters):
        for name in c['frames']:
            frame_to_cluster[name] = index

    # 每簇 OCR 两帧：首帧 + 中间帧。只做帧数达标的簇——1 帧的孤簇是动画/过场中间态，
    # 不会成为脚本的判定目标，给它跑 OCR 纯属浪费（0.7 秒/帧）。
    if not args.no_ocr:
        engine = build_ocr()
        for index, c in enumerate(clusters, 1):
            if len(c['frames']) < args.ocr_min_frames:
                continue
            picks = [c['frames'][0]]
            if len(c['frames']) > 2:
                picks.append(c['frames'][len(c['frames']) // 2])
            union = {}
            seen = []
            for name in picks:
                rows = ocr_frame(engine, frames[name])
                seen.append({r['text'] for r in rows})
                for r in rows:
                    union.setdefault(r['text'], r)
            stable = set.intersection(*seen) if len(seen) > 1 else set(seen[0])
            c['ocr_frames'] = picks
            c['texts'] = sorted(union.values(), key=lambda r: (r['y1'], r['x1']))
            c['stable'] = sorted(stable)
            c['dynamic'] = sorted(set(union) - stable)
            print(f'  簇 {index}/{len(clusters)} 帧 {len(c["frames"]):3d} '
                  f'文本 {len(c["texts"]):3d} 稳定 {len(stable):3d}', flush=True)

    # 本屏独有文本：只在这一屏出现过、且在别的屏一次都没出现的
    text_clusters = {}
    for index, c in enumerate(clusters):
        for r in c.get('texts', []):
            text_clusters.setdefault(r['text'], set()).add(index)
    for index, c in enumerate(clusters):
        if 'texts' not in c:
            continue
        c['novel'] = sorted(t for t in c['stable'] if text_clusters[t] == {index})
        c['shared'] = sorted(t for t in c['stable'] if len(text_clusters[t]) > 1)

    # 画面簇 ≠ 逻辑页：同一页换个高亮/滚动位置/悬浮态就是另一簇，但文本一模一样
    # （实测屏 6/7/8 文本集合完全相同，屏 13/19/22 也是）。所以再按文本签名合并一次，
    # 得到的 logical_pages 才是脚本要判的那个「页面」。
    logical = group_logical(clusters, args.logical_threshold)
    page_texts = {}
    for page in logical:
        for index in page['clusters']:
            for text in clusters[index].get('stable') or []:
                page_texts.setdefault(text, set()).add(page['id'])
    for page in logical:
        stable = set()
        for index in page['clusters']:
            stable.update(clusters[index].get('stable') or [])
        page['stable'] = sorted(stable)
        page['novel'] = sorted(t for t in stable if page_texts[t] == {page['id']})
        page['shared'] = sorted(t for t in stable if len(page_texts[t]) > 1)
    for index, c in enumerate(clusters):
        c['logical'] = next((p['id'] for p in logical if index in p['clusters']), None)
    print(f'逻辑页（文本签名合并，阈值 {args.logical_threshold}）: {len(logical)} 个')
    for page in logical:
        print(f"  页{page['id']} 画面簇 {page['clusters']} 帧 {page['frame_count']} "
              f"独有文本 {len(page['novel'])} 个: {' | '.join(page['novel'][:6])}")

    # 点击归属：clicks.jsonl 自带 file（按下那一刻的帧）。但「点完落到哪一屏」不能用 file_up——
    # 那是松手瞬间，界面还没开始切（实测 25 次点击里只有 4 次在 file_up 帧上已换屏）。
    # 正确口径：取按下后 settle_seconds 秒的第一帧，那才是这一下真正切到的屏。
    from datetime import datetime
    times = frame_times(session_dir)
    ordered = sorted(times.items(), key=lambda kv: kv[1])

    def frame_at(ts, fallback=None):
        if ts is None:
            return fallback
        for name, frame_ts in ordered:
            if frame_ts >= ts:
                return name
        return fallback

    clicks = load_clicks(session_dir)

    def text_at(cluster_id, x, y):
        """点击落点命中的文字框（带一点容差；没命中返回 None）。用于核对「坐标点的是哪个字」。"""
        if cluster_id is None:
            return None
        for r in clusters[cluster_id].get('texts', []):
            if r['x1'] - 0.006 <= x <= r['x2'] + 0.006 and r['y1'] - 0.012 <= y <= r['y2'] + 0.012:
                return r['text']
        return None

    click_rows = []
    for rec in clicks:
        before = frame_to_cluster.get(rec.get('file'))
        try:
            press_ts = datetime.strptime(rec['t'], '%Y-%m-%d %H:%M:%S.%f').timestamp()
        except (KeyError, ValueError):
            press_ts = None
        settle_file = frame_at(press_ts + args.settle_seconds) if press_ts else None
        after = frame_to_cluster.get(settle_file) if settle_file else None
        click_rows.append({
            't': rec.get('t'),
            'rel_x': rec.get('rel_x'),
            'rel_y': rec.get('rel_y'),
            'file': rec.get('file'),
            'file_up': rec.get('file_up'),
            'settle_file': settle_file,
            'cluster_before': before,
            'cluster_after': after,
            'changed': before != after and after is not None,
            'text_under': text_at(before, rec.get('rel_x', -1), rec.get('rel_y', -1)),
            'kind': rec.get('kind', 'click'),
        })

    transitions = []
    for row in click_rows:
        if row['cluster_before'] is None or row['cluster_after'] is None:
            continue
        if not row['changed']:
            continue
        transitions.append({'from': row['cluster_before'], 'to': row['cluster_after'],
                            'rel': [row['rel_x'], row['rel_y']], 't': row['t']})

    pages = {
        'session': args.session,
        'frame_size': [width, height],
        'frame_count': len(files),
        'diff_threshold': args.diff_threshold,
        'clusters': [{
            'id': index,
            'frames': c['frames'],
            'frame_count': len(c['frames']),
            'stable_screen': len(c['frames']) >= MIN_CLUSTER_FRAMES,
            'rep_frame': c['frames'][0],
            'ocr_frames': c.get('ocr_frames', []),
            'texts': c.get('texts', []),
            'stable': c.get('stable', []),
            'dynamic': c.get('dynamic', []),
            'novel': c.get('novel', []),
            'shared': c.get('shared', []),
            'logical': c.get('logical'),
        } for index, c in enumerate(clusters)],
        'logical_pages': logical,
        'clicks': click_rows,
        'transitions': transitions,
    }

    out_path = os.path.join(out_dir, 'pages.json')
    with open(out_path, 'w', encoding='utf-8') as fh:
        json.dump(pages, fh, ensure_ascii=False, indent=1)
    print(f'\n落盘: {out_path}')
    print(f"点击 {len(click_rows)} 次（已过滤越界），其中 {sum(1 for r in click_rows if r['changed'])} 次换了屏")
    return 0


if __name__ == '__main__':
    sys.exit(main())
