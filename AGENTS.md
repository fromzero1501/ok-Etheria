# ok-Etheria 项目准则

## 卡住必须留档

任何「脚本停住 / 点不动 / 点错 / 判据不成立 / 任务报错中断 / 用户说它不动了」的事故，**当轮**写进
`docs/knowledge/stalls.md`，六段齐全：现象（含用户原话）、证据（日志/坐标/OCR 框）、根因、
处置（文件+函数）、复检（桩测/真帧/真机，结论如实）、教训。

- 只收「卡住」这一类；时长、颜色、字号等「能跑完但结果不对」的故障不进这个文档。
- 结论被推翻时追加「更正记录」，不改写历史；编号只增不改。
- 汇报时点名「已记 Sxx」。
- 完整准则：`docs/knowledge/stalls.md` → 「记录准则（项目规则）」。

## 点击节奏必须沿用采样（硬规则）

按采样写脚本时，「识别到控件」不等于「可以立刻点」。已发生的卡死里相当一部分是点得太快：浮层还在滑入、
列表还在入场、页面还在淡入，读到的坐标是动画中间帧，点下去就落空，还顺带把可拖列表拖走（S46 就是
浮层从 x=734 滑到 x=476 期间被点）。

1. **先量再写**：每份采样目录的 `clicks.jsonl` 里 `t` 是按下时间戳、`t_up` 是抬起时间戳，进去算两样：
   - 相邻点击间隔取 **25 分位 P25**（不要用中位数/均值，里面混着战斗与加载的长空隙，会把基线抬到 2 秒以上）；
   - 单次按压时长取中位数，合成点击的 `down_time` 不低于它的一半，且不低于 0.03 s。
   换算配方：
   ```python
   import json
   ts = [c['t'] for c in map(json.loads, open(path, encoding='utf-8')) if c.get('t')]
   gaps = sorted(b - a for a, b in zip(ts, ts[1:]) if 0.05 <= b - a <= 30)
   p25 = gaps[max(0, int(len(gaps) * 0.25) - 1)] if gaps else None
   ```
2. **识别到 → 点击之间留人速**：等待取 `max(0.30, min(1.20, P25))`，显式写进动作（`after_sleep` 或点击前的
   `sleep`），注释里标明来源，例如「按采样 P25=0.4 s」。该动作没有采样就沿用同页面最近一次的 P25；
   仍然没有才用 0.6 s 兜底，并在日志里写明「无采样基线，用兜底 0.6 s」。
3. **点完不靠固定等待**：点后一律「判据轮询（`wait_until`/`wait_screen`）+ 1 秒内先判直接结果消失」双段，
   不允许「点一下 → sleep(2)」这种猜时长。
4. **动画/列表类控件必须先判位置稳定**：浮层、横向纵向列表、翻页容器，读框要连续两次读数中心差 ≤ `STABLE_PX=8`
   才点（`BaseEtheriaTask._stable_box` 一族即是），入场动画期的坐标一律不可用。
5. **成组连点要照抄采样**：采样里出现间隔 < 0.3 s 的成组点击（例如结算页连点空白推进），按组还原，不要拉平；
   反之采样是「一下一下点」，脚本也不许连发。

复核口径：一个新脚本交上来，先看每个「识别→点击」的间隔是否落在该页采样区间内，再看点后有没有判据。
违反本条的脚本，逻辑再对也算没写完。

## 框架优先：新任务只写业务判据（硬规则）

`BaseEtheriaTask` 已经把横切能力做完了（外壳、时间预算、点击确认、位置共识、模糊识别、补救阶梯、现场存档）。
新任务、改任务一律只写业务；下表的能力**不许自己再实现一遍**：

| 要做的事 | 用它 | 禁止 |
| --- | --- | --- |
| 等画面 / 等文案 | `wait_screen`（内含卡住判定、加载豁免、关弹窗） | 自己 `while` + `sleep(固定秒数)` |
| 点文本 / 点确认框 | `click_text`、`click_text_checked`、`confirm_popup` | 「找到就点、点完 sleep(2)」 |
| 点会动的东西 | `consensus_box`（6 帧共识）或沿用 `_stable_box` / `stable_box` | 单帧坐标直接点（S46 浮层 734→476） |
| 拖列表 | `post_swipe`（PostMessage 同通路） | 另写一套拖拽；在卡片文字上起手（S19 / S27） |
| 读不到字 | `find_text(reread=True)`（外扩 + 2×/3× 放大） | 一边放宽容差一边降阈值（S12 / S16） |
| 点了没到位 | `press_until`（多看 → 关弹窗 → 补按） | 原地点第二次 |
| 失败 / 今天不用做 | `fail(原因)` / `done_already(说明)` | `return False` 了事、`except Exception: pass` |
| 回主界面 | `go_to_main` / `recover_home` | 发一次 esc 就假定成功 |

任务类必须用类属性声明行为：`start_from_home`、`frozen_retry`、`failure_retry`、
`recover_home_on_failure`、`takeover`、`stage_name`。`do_run` 里只允许出现判据、上表原语、
以及 `fail` / `done_already` / `stage`。

新增原语前先 grep 全项目：已有同类能力就接过去，不加第二份实现——「写了没人调」等于没搬。
复核口径：能力必须在**真实调用路径**上生效，不是「函数存在」。

## 脚本编写规则（硬规则）

新增/修改 `src/tasks/` 下任一脚本前，先读 `docs/knowledge/script-rules.md`。三条不许破：

1. 每个循环必须有**不依赖游戏配合**的出口（超时 / 轮数 / `stop_requested`），且出口在正常路径之外可达。
2. 每次「识别 → 动作」之后必须有判据；判据只看画面与文字，不看「我刚才点过了」。
3. **读不到 ≠ 没变化**：读空必须单独处理，不许落进「内容相同」分支，也不许当成「到底了 / 没有这个页面」。

改完必须跑：`python tools/scan_task_hazards_deep.py`（循环出口 / 静默异常 / 无上限等待）、
`python tools/scan_task_hazards.py`（读空短路 / 忽略前台 / 裸吞异常 / 大固定等待）、
`python -m unittest discover -s tests`。扫描器的已知误报写在规则文件第 8 节，不要照着改。

详细规范与代码骨架：`docs/knowledge/framework-rules.md`；业务脚本编写规则：`docs/knowledge/script-rules.md`；
逐项判定：`docs/knowledge/refactor-yesbd2-matrix.md`。
