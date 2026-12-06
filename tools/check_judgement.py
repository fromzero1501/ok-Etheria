"""判据反证检查器：一条判据文案到底能不能用来判「我在这一页」。

两个方向都查，缺一个都会在生产里出事：

  上界（太宽）—— 这段字在别的页也读得到？读得到就是误命中：脚本会在错的页上
                 判「到了」，然后在错误的页面继续点。实测屏 7（异界邂逅）与
                 主城的「活动」都带「活动」二字，写 contains('活动') 必然出问题。

  下界（太窄）—— 在目标页本身读不到（框被 area 边界压到笔画 → OCR 整行漏检），
                 或字框离 area 边界不足半个字高。判据恒假 = 静默等 600 秒。

它不猜、不跑 OCR：全部读 tools/analyze_session.py 产出的 pages.json。

用法
----
  # 单条判据：这串字能不能代表「页 9」
  python tools/check_judgement.py --session 20261205_023338 --page 9 --text 异界邂逅

  # 带 area：看这个 area 会不会把目标字裁掉、会不会顺带裁掉别的字
  python tools/check_judgement.py --session 20261205_023338 --page 9 --text 拼图任务 --area 0.0,0.17,1.0,0.32

  # 一次盘完全部页的候选判据（每页取独有文本前 3 条）
  python tools/check_judgement.py --session 20261205_023338 --all
"""

import argparse
import json
import os
import re
import sys

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_ROOT = os.path.join(PROJECT_DIR, 'cache', 'analysis')

# 字框离 area 边界留多少余量才算安全：半个字高。实测字高中位数 0.0293（约 24.5px @836），
# 半个字高约 12px——OCR 检测框在被压住时会整行消失，不是识别错字。
SAFE_MARGIN_RATIO = 0.5

# OCR 碎片（"AX" "EV" "Y.." "9" "日"）在统计上确实是「本页独有」，但它们不是判据：
# 换一帧就没了、换个渲染就变样。候选必须先过这一道。
def plausible(text):
    text = text.strip()
    if len(text) < 2:
        return False
    han = sum(1 for ch in text if '\u4e00' <= ch <= '\u9fff')
    if han >= 2:
        return True
    alnum = sum(1 for ch in text if ch.isalnum())
    return alnum >= 4 and ('..' not in text)


def suggest_combo(sets, target_id):
    """没有独有文本的页：用「共用词的组合」唯一锁定它。

    逐步挑「能把候选页压得最少」的那一条，直到只剩目标页。这样得到的是
    「A 且 B 且 C」型的判据，比硬找一句独有字可靠，也天然免疫高亮态差异。
    """
    chosen = []
    remain = set(sets)
    while True:
        best = None
        for text in sets[target_id] - set(chosen):
            if not plausible(text):
                continue
            nxt = {pid for pid in remain if text in sets[pid]}
            if target_id not in nxt:
                continue
            score = len(nxt)
            if best is None or score < best[0]:
                best = (score, text, nxt)
        if best is None:
            return None
        chosen.append(best[1])
        remain = best[2]
        if remain == {target_id}:
            return chosen


def load_pages(session):
    path = os.path.join(OUT_ROOT, session, 'pages.json')
    if not os.path.isfile(path):
        raise SystemExit(f'没有 pages.json：{path}\n先跑 tools/analyze_session.py --session {session}')
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def parse_area(text):
    if not text:
        return None
    parts = [float(v) for v in text.replace('，', ',').split(',')]
    if len(parts) != 4:
        raise SystemExit('--area 要四个归一化值：x1,y1,x2,y2')
    return tuple(parts)


def page_texts(pages, page_id):
    """某个逻辑页上出现过的文本行（取并集，带框）。"""
    page = next((p for p in pages.get('logical_pages') or [] if p['id'] == page_id), None)
    if page is None:
        raise SystemExit(f'没有页 {page_id}；可用页：{[p["id"] for p in pages.get("logical_pages") or []]}')
    rows = []
    seen = set()
    for cluster_id in page['clusters']:
        cluster = next(c for c in pages['clusters'] if c['id'] == cluster_id)
        for row in cluster.get('texts') or []:
            key = (row['text'], round(row['x1'], 3), round(row['y1'], 3))
            if key in seen:
                continue
            seen.add(key)
            rows.append(row)
    return page, rows


def check_text(pages, page_id, pattern):
    """上界：这段字在哪些逻辑页读得到。"""
    compiled = re.compile(pattern)
    hits = {}
    for page in pages.get('logical_pages') or []:
        for text in page.get('stable') or []:
            if compiled.search(text):
                hits.setdefault(page['id'], []).append(text)
    on_target = page_id in hits
    others = {k: v for k, v in hits.items() if k != page_id}
    return on_target, others, compiled


def check_area(rows, area):
    """area 对这批字框做了什么：裁掉的、贴边的、目标字的余量。"""
    if area is None:
        return None
    x1, y1, x2, y2 = area
    cut, tight, inside, outside = [], [], [], []
    for row in rows:
        height = row['y2'] - row['y1']
        margin_x = min(row['x1'] - x1, x2 - row['x2'])
        margin_y = min(row['y1'] - y1, y2 - row['y2'])
        need = max(SAFE_MARGIN_RATIO * height, 0.002)
        center_in = x1 <= (row['x1'] + row['x2']) / 2 <= x2 and y1 <= (row['y1'] + row['y2']) / 2 <= y2
        if not center_in:
            # 整个字框都在 area 外：这本来就不该被这次的 OCR 看到，不算问题。
            outside.append(row['text'])
            continue
        if margin_x < 0 or margin_y < 0:
            cut.append((row['text'], margin_x, margin_y, center_in))
        elif min(margin_x, margin_y) < need:
            tight.append((row['text'], min(margin_x, margin_y), need, center_in))
        else:
            inside.append((row['text'], min(margin_x, margin_y)))
    return {'cut': cut, 'tight': tight, 'inside': inside, 'outside': outside}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--session', required=True)
    parser.add_argument('--page', type=int)
    parser.add_argument('--text')
    parser.add_argument('--area')
    parser.add_argument('--all', action='store_true', help='盘所有页，每页取独有文本前 3 条当候选判据')
    args = parser.parse_args()

    pages = load_pages(args.session)
    area = parse_area(args.area)

    if args.all:
        sets = {p['id']: set(p.get('stable') or []) for p in pages.get('logical_pages') or []}
        for page in pages.get('logical_pages') or []:
            candidates = [t for t in (page.get('novel') or []) if plausible(t)][:3]
            if not candidates:
                combo = suggest_combo(sets, page['id'])
                if combo:
                    print(f"\n页 {page['id']}（画面簇 {page['clusters']}）：无独有文本 → 组合判据："
                          + ' 且 '.join(f'「{t}」' for t in combo))
                else:
                    print(f"\n页 {page['id']}（画面簇 {page['clusters']}）：**无独有文本，且组合也锁不住**"
                          f"（{len(page.get('stable') or [])} 条稳定文本全是公共词）→ 该页不能只靠文本判定，"
                          f"要么补一帧更完整的采样，要么用图像特征")
                continue
            print(f"\n页 {page['id']}（画面簇 {page['clusters']}）：")
            for text in candidates:
                _, others, _ = check_text(pages, page['id'], re.escape(text))
                verdict = '可用' if not others else f"太宽（也出现在页 {list(others)}）"
                print(f'  「{text}」→ {verdict}')
        return 0

    if args.page is None or not args.text:
        parser.error('需要 --page 与 --text（或用 --all）')

    page, rows = page_texts(pages, args.page)
    on_target, others, compiled = check_text(pages, args.page, args.text)
    print(f"页 {args.page}（画面簇 {page['clusters']}，{page['frame_count']} 帧）")
    print(f"判据 \"{args.text}\"：目标页{'读得到' if on_target else '**读不到**'}")

    problems = []
    if not on_target:
        problems.append('下界失败：目标页上读不到这串字，判据恒假')
    if others:
        listed = '；'.join(f"页 {k}: {' / '.join(v[:3])}" for k, v in others.items())
        problems.append(f'上界失败：别的页也读得到 → {listed}')

    if area:
        result = check_area(rows, area)
        print(f'area {area}：页内字框 {len(rows)} 个，其中 {len(result["outside"])} 个整个在 area 外（本次看不到，正常），'
              f'框中心在内但被边界压住的 {len(result["cut"])} 个，贴边（余量 < 半个字高）{len(result["tight"])} 个')
        target_rows = [r for r in rows if compiled.search(r['text'])]
        for row in target_rows:
            height = row['y2'] - row['y1']
            margin_x = min(row['x1'] - area[0], area[2] - row['x2'])
            margin_y = min(row['y1'] - area[1], area[3] - row['y2'])
            need = SAFE_MARGIN_RATIO * height
            status = '被裁' if (margin_x < 0 or margin_y < 0) else (
                '贴边' if min(margin_x, margin_y) < need else '安全')
            print(f"  「{row['text']}」框 ({row['x1']:.3f},{row['y1']:.3f})-({row['x2']:.3f},{row['y2']:.3f})"
                  f" 字高 {height:.4f}  余量 x={margin_x:+.4f} y={margin_y:+.4f}  需 {need:.4f} → {status}")
            if status != '安全':
                problems.append(f'下界失败：「{row["text"]}」{status}，OCR 会整行漏检')
        for text, mx, my, center_in in result['cut'][:6]:
            if compiled.search(text):
                continue
            problems.append(f'area 还会裁掉「{text}」（余量 x={mx:+.4f} y={my:+.4f}）'
                            + ('，中心仍在范围内' if center_in else ''))

    print('\n结论: ' + ('合格' if not problems else '不合格'))
    for item in problems:
        print('  - ' + item)
    return 0 if not problems else 1


if __name__ == '__main__':
    sys.exit(main())
