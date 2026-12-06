"""把 pages.json 变成「页面目录草稿」——四件事里第 ④件的地基数据，不动任务代码。

每一页要回答三个问题：
  1 怎么认出这一页（判据）—— 一句独有文本，或几条公共文本的组合；锁不住就如实标 unresolved
  2 从这一页能去哪（转移边）—— 来自录像里真实发生过的点击，带平均相对坐标与落点文字
  3 叫什么名字 —— OCR 字面不可信（"AX" "INIMUSTRAIN" 这类碎片），留空由人填
输出 cache/analysis/<session>/page_catalog.json，以及可直接粘进代码的 _PAGES 草稿文本。
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_judgement import plausible, suggest_combo  # noqa: E402

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ROOT = os.path.join(PROJECT_DIR, 'cache', 'analysis')


def build(session):
    path = os.path.join(OUT_ROOT, session, 'pages.json')
    with open(path, encoding='utf-8') as fh:
        pages = json.load(fh)

    logical = pages.get('logical_pages') or []
    sets = {p['id']: set(p.get('stable') or []) for p in logical}
    cluster_to_page = {}
    for page in logical:
        for cluster_id in page['clusters']:
            cluster_to_page[cluster_id] = page['id']

    # 转移边：用点击的 cluster_before → cluster_after，坐标取 rel_x/rel_y
    edges = {}
    for click in pages.get('clicks') or []:
        if not click.get('changed'):
            continue
        src = cluster_to_page.get(click.get('cluster_before'))
        dst = cluster_to_page.get(click.get('cluster_after'))
        if src is None or dst is None or src == dst:
            continue
        key = (src, dst)
        row = edges.setdefault(key, {'to': dst, 'count': 0, 'points': [], 'anchors': []})
        row['count'] += 1
        row['points'].append((click['rel_x'], click['rel_y']))
        if click.get('text_under'):
            row['anchors'].append(click['text_under'])

    catalog = []
    for page in logical:
        novel = [t for t in (page.get('novel') or []) if plausible(t)]
        combo = None if novel else suggest_combo(sets, page['id'])
        if novel:
            judge = {'mode': 'unique-text', 'texts': novel[:3]}
        elif combo:
            judge = {'mode': 'combo', 'texts': combo}
        else:
            judge = {'mode': 'unresolved', 'texts': []}
        out = []
        for (src, _dst), row in sorted(edges.items()):
            if src != page['id']:
                continue
            n = len(row['points'])
            out.append({
                'to': row['to'],
                'count': row['count'],
                'click': [round(sum(p[0] for p in row['points']) / n, 3),
                          round(sum(p[1] for p in row['points']) / n, 3)],
                'anchor': row['anchors'][-1] if row['anchors'] else None,
            })
        catalog.append({
            'id': page['id'],
            'name': '',                  # 人填：OCR 字面不能当页名
            'clusters': page['clusters'],
            'frame_count': page['frame_count'],
            'rep_frame': page.get('rep_frame'),
            'judge': judge,
            'stable_count': len(page.get('stable') or []),
            'transitions': sorted(out, key=lambda r: -r['count']),
        })
    return pages, catalog


def render_draft(catalog):
    lines = ['_PAGES = [']
    for page in catalog:
        judge = page['judge']
        if judge['mode'] == 'unique-text':
            predicate = f"文本含 {judge['texts'][0]!r}"
        elif judge['mode'] == 'combo':
            predicate = ' 且 '.join(f'含 {t!r}' for t in judge['texts'])
        else:
            predicate = '判据未定（需图像特征或补采样）'
        lines.append(f"    #{page['id']} {predicate}  # 簇 {page['clusters']} {page['frame_count']} 帧")
    lines.append(']')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--session', required=True)
    args = parser.parse_args()
    pages, catalog = build(args.session)

    out_path = os.path.join(OUT_ROOT, args.session, 'page_catalog.json')
    with open(out_path, 'w', encoding='utf-8') as fh:
        json.dump({'session': args.session, 'frame_size': pages.get('frame_size'),
                   'pages': catalog}, fh, ensure_ascii=False, indent=2)

    resolved = [p for p in catalog if p['judge']['mode'] != 'unresolved']
    print(f'页 {len(catalog)} 个：能用文本判定 {len(resolved)}（独有 {sum(1 for p in catalog if p["judge"]["mode"] == "unique-text")}，'
          f'组合 {sum(1 for p in catalog if p["judge"]["mode"] == "combo")}），'
          f'锁不住 {len(catalog) - len(resolved)}')
    print(f'转移边 {sum(len(p["transitions"]) for p in catalog)} 条\n')
    for page in catalog:
        judge = page['judge']
        label = {'unique-text': '独有', 'combo': '组合', 'unresolved': '锁不住'}[judge['mode']]
        texts = ' 且 '.join(judge['texts']) if judge['texts'] else '—'
        print(f"页 {page['id']:>2} [{label}] {texts}")
        for edge in page['transitions']:
            print(f"        → 页 {edge['to']:>2} × {edge['count']} 点 {edge['click']} 落点 {edge['anchor']}")
    print('\n' + render_draft(catalog))
    print(f'\n落盘 {out_path}')


if __name__ == '__main__':
    main()
