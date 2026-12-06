"""看 pages.json 的人眼视图：每屏独有文本、共享文本、进出它的点击。

写任务的流程里这一步最常用——先看「这一趟到底经过哪几屏、每屏能拿什么字当判据」，
再决定页面层怎么切，而不是一帧一帧翻图。

用法：
  python tools/inspect_pages.py --session 20261205_023338
  python tools/inspect_pages.py --session 20261205_023338 --full
"""

import argparse
import json
import os
import sys

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ROOT = os.path.join(PROJECT_DIR, 'cache', 'analysis')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--session', required=True)
    parser.add_argument('--full', action='store_true', help='打出每屏全部稳定文本')
    parser.add_argument('--novel', type=int, default=16, help='每屏独有文本打几条')
    args = parser.parse_args()

    path = os.path.join(OUT_ROOT, args.session, 'pages.json')
    if not os.path.isfile(path):
        print(f'没有 pages.json：{path}\n先跑 tools/analyze_session.py --session {args.session}')
        return 2
    with open(path, encoding='utf-8') as fh:
        pages = json.load(fh)

    clusters = pages['clusters']
    print(f"会话 {pages['session']}  帧 {pages['frame_count']}  画面 {pages['frame_size'][0]}x{pages['frame_size'][1]}")
    print(f"分屏 {len(clusters)}  稳定屏 {sum(1 for c in clusters if c['stable_screen'])}  "
          f"点击 {len(pages['clicks'])}  换屏点击 {sum(1 for c in pages['clicks'] if c['changed'])}")

    by_id = {c['id']: c for c in clusters}
    for c in clusters:
        if not c['texts']:
            print(f"\n[屏 {c['id']}] {c['frame_count']} 帧（过场，未 OCR） {c['rep_frame']}")
            continue
        print(f"\n[屏 {c['id']}] {c['frame_count']} 帧  稳定文本 {len(c['stable'])}  "
              f"动态文本 {len(c['dynamic'])}  代表帧 {c['rep_frame']}")
        print('  独有: ' + (' | '.join(c['novel'][:args.novel]) or '（无）'))
        if c['shared']:
            print('  共有: ' + ' | '.join(c['shared'][:12]))
        if args.full:
            print('  全部稳定: ' + ' | '.join(c['stable']))

    print('\n=== 点击（按下时所在屏 → 1.2 秒后所在屏）===')
    for r in pages['clicks']:
        arrow = f"{r['cluster_before']} → {r['cluster_after']}"
        flag = '换屏' if r['changed'] else '原地'
        print(f"  {r['t']}  ({r['rel_x']:.3f},{r['rel_y']:.3f})  {arrow:12s} {flag}  "
              f"命中文字={r['text_under'] or '—'}")

    print('\n=== 转移图 ===')
    edges = {}
    for r in pages['transitions']:
        key = (r['from'], r['to'])
        edges.setdefault(key, []).append(r)
    for (src, dst), rows in sorted(edges.items()):
        labels = [f"{r['rel'][0]:.3f},{r['rel'][1]:.3f}" for r in rows[:3]]
        src_text = (by_id[src]['novel'][:2] if by_id[src]['novel'] else [f'屏{src}'])
        dst_text = (by_id[dst]['novel'][:2] if by_id[dst]['novel'] else [f'屏{dst}'])
        print(f"  屏{src}{src_text} --{len(rows)}次 {labels}--> 屏{dst}{dst_text}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
