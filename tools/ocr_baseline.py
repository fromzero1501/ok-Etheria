"""离线基线读数：对一次采样会话逐帧做「全屏 OCR」，量化单帧耗时与同名重复文本。

用途：给三个下游能力定地基——
  1) 离线回放器要知道「一次判据 = 多少次全屏 OCR、每次多少毫秒」；
  2) 判据反证要知道「哪些文本在不同屏幕上都出现」（同名多处候选）；
  3) 页面层要知道「这一趟到底经过了几屏」（用文本集合指纹去重）。

纪律：
  - 只读采样帧，不连游戏、不点鼠标、不改任务代码。
  - OCR 参数与运行时一致：onnxocr / use_angle_cls=False / use_npu=False /
    use_openvino=False / 不指定 rec_image_shape（onnxocr 内部默认 "3, 48, 320"），
    也不做 target_height 缩放（项目未配 ocr.target_height）。
  - 输出只落 cache/analysis/<session>/，可反复重跑，结果幂等。

用法：
  python tools/ocr_baseline.py --session 20261205_023338
  python tools/ocr_baseline.py --session 20261205_023338 --limit 20
"""

import argparse
import glob
import hashlib
import json
import os
import sys
import time

import cv2
import numpy as np

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLES = os.path.join(PROJECT_DIR, 'screenshots', 'samples')
OUT_ROOT = os.path.join(PROJECT_DIR, 'cache', 'analysis')

# 与 ok/task/task.py:741 self.ocr_default_threshold = 0.2 对齐；
# 这里额外给一个更高的工作阈值，因为「判据反证」关心的是稳定可读的文本，不是勉强达标的碎字。
KEEP_THRESHOLD = 0.2


def load_frame(path):
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def build_ocr():
    from onnxocr.onnx_paddleocr import ONNXPaddleOcr
    # 参数照抄 ok/task/TaskExecutor.py 的 onnxocr 分支（日志实测 use_npu=False）
    return ONNXPaddleOcr(use_angle_cls=False, use_npu=False, use_openvino=False)


def ocr_frame(engine, image):
    """返回 [(text, conf, x1, y1, x2, y2 归一化)]。"""
    height, width = image.shape[:2]
    rows = []
    result = engine.ocr(image)
    for line in result or []:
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
    return rows


def signature(rows):
    """屏幕指纹：文本集合排序后取哈希（不看坐标，只看「这屏有哪些字」）。"""
    key = '\n'.join(sorted(r['text'] for r in rows))
    return hashlib.md5(key.encode('utf-8')).hexdigest()[:12]


def summarize(frames, elapsed):
    """把逐帧结果压成：耗时、屏数、同名重复清单。"""
    times = [f['ms'] for f in frames]
    times_sorted = sorted(times)
    n = len(times_sorted)

    def pct(p):
        if not n:
            return 0.0
        idx = min(n - 1, int(round(p / 100 * (n - 1))))
        return round(times_sorted[idx], 1)

    # 同名重复：一个文本出现在多少个不同「屏」上
    sig_of_frame = {f['file']: f['sig'] for f in frames}
    text_to_frames = {}
    for f in frames:
        for r in f['rows']:
            text_to_frames.setdefault(r['text'], set()).add(f['file'])
    text_to_sigs = {}
    for text, files in text_to_frames.items():
        text_to_sigs[text] = {sig_of_frame[fl] for fl in files}

    repeated = [
        {'text': t, 'frames': len(files), 'screens': len(sigs),
         'sample': sorted(files)[:3]}
        for t, sigs in text_to_sigs.items() if len(sigs) >= 2
    ]
    repeated.sort(key=lambda item: (-item['screens'], -item['frames'], item['text']))

    screens = {}
    for f in frames:
        screens.setdefault(f['sig'], []).append(f['file'])

    return {
        'frames': len(frames),
        'total_seconds': round(elapsed, 1),
        'ms_per_frame': {'mean': round(sum(times) / len(times), 1) if times else 0,
                         'median': pct(50), 'p95': pct(95), 'max': max(times) if times else 0,
                         'first': round(times[0], 1) if times else 0},
        'distinct_screens': len(screens),
        'texts_total': len(text_to_frames),
        'repeated_texts': repeated,
        'screens': [{'sig': s, 'frames': files, 'texts': sorted({
            r['text'] for f in frames if f['sig'] == s for r in f['rows']})}
            for s, files in sorted(screens.items(), key=lambda kv: -len(kv[1]))],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--session', required=True)
    parser.add_argument('--limit', type=int, default=0)
    parser.add_argument('--reuse', action='store_true', help='已有 frames_ocr.json 时直接复算摘要')
    args = parser.parse_args()

    session_dir = os.path.join(SAMPLES, args.session)
    if not os.path.isdir(session_dir):
        print(f'会话目录不存在：{session_dir}')
        return 2
    out_dir = os.path.join(OUT_ROOT, args.session)
    os.makedirs(out_dir, exist_ok=True)
    cache_path = os.path.join(out_dir, 'frames_ocr.json')

    if args.reuse and os.path.isfile(cache_path):
        with open(cache_path, encoding='utf-8') as fh:
            frames = json.load(fh)
        print(json.dumps(summarize(frames, 0.0), ensure_ascii=False, indent=2)[:4000])
        return 0

    files = sorted(os.path.basename(p) for p in glob.glob(os.path.join(session_dir, '*.jpg')))
    if args.limit:
        files = files[:args.limit]
    if not files:
        print('没有帧文件')
        return 2

    engine = build_ocr()
    frames = []
    started = time.time()
    for index, name in enumerate(files, 1):
        image = load_frame(os.path.join(session_dir, name))
        if image is None:
            continue
        t0 = time.time()
        rows = ocr_frame(engine, image)
        ms = (time.time() - t0) * 1000
        frames.append({'file': name, 'w': image.shape[1], 'h': image.shape[0],
                       'ms': round(ms, 1), 'sig': signature(rows), 'rows': rows})
        if index % 10 == 0 or index == len(files):
            print(f'[{index}/{len(files)}] {name} {ms:.0f}ms  texts={len(rows)}', flush=True)
    elapsed = time.time() - started

    with open(cache_path, 'w', encoding='utf-8') as fh:
        json.dump(frames, fh, ensure_ascii=False, indent=1)

    summary = summarize(frames, elapsed)
    summary_path = os.path.join(out_dir, 'baseline_summary.json')
    with open(summary_path, 'w', encoding='utf-8') as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2)

    print('\n===== 基线 =====')
    print(f"帧数 {summary['frames']}  总耗时 {summary['total_seconds']}s  "
          f"单帧 中位 {summary['ms_per_frame']['median']}ms / p95 {summary['ms_per_frame']['p95']}ms")
    print(f"不同屏幕（文本指纹去重）: {summary['distinct_screens']}   文本总数 {summary['texts_total']}")
    print(f"同名多处文本（出现在 2 屏以上）: {len(summary['repeated_texts'])} 条")
    for item in summary['repeated_texts'][:25]:
        print(f"  {item['screens']} 屏 / {item['frames']} 帧  「{item['text']}」")
    print(f'\n落盘: {cache_path}\n     {summary_path}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
