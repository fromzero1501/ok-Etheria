# 已踩过的坑（ok-Etheria）

每条 = **现象 → 根因 → 现用处置 → 反例/别再这样**。报「卡这里 / 又不对」时先按症状在这里 grep，再去翻代码。

- 每条带日期与实测依据。日期是「当时成立」的时间，游戏更新后要复核。
- 只记**会复发**的坑。一次性的笔误不进来。

---

## #1 竞技场大厅被当成主城，任务收尾停在半路

- **现象**：完成后没有回主城，停在竞技场大厅（用户 2026-12-04 报）。
- **根因**：`is_main()` 用 `BOTTOM_NAV=(0,0.85,1,1)` 找 `('主线','挑战','超链协会','竞技之域')`，而大厅右下「挑战」按钮文字在 `y≈0.873`，正好落在这个宽松区间里 → 第一次判据就「已在主城」，两次返回从未发生。
- **现用处置**：新增 `BOTTOM_NAV_STRICT=(0,0.90,1,1)`（主城底栏文字实测 `y≈0.951–0.971`）；`is_main()` 三级判：严格区命中→True；出现「周结算 / 赛季剩余」→False；最后才用宽松区兜底。
- **反例**：不要再靠「某个词出现了」判主城。**判页要用「这一页独有、别的页不出现」的文案，且落在该页专属区域**。

## #2 「波次」在准备页就有 → 进战斗判据立刻成立 → 空等 600 秒

- **现象**：点了「战斗」之后任务无日志、也不报错，直到手动停止（2026-12-05，日志 `02:39:49 left_click 战斗(兜底) (1323,710)` 之后到 `02:40:08` 手动停止之间空白）。
- **根因**：`start_battle` 的进战斗判据用了 `('波次','战斗胜利','战斗失败')`，而准备页本身就写着「波次 1/1」→ 判据立刻通过 → 直接进 `wait_result` 干等 `time_out=600`。
- **现用处置**：改判 `BATTLE_HUD_TEXTS=('X100','自动')` 出现，或 `PREP_TEXTS=('快捷战斗','可上阵人数')` **全部消失**；8 秒内没进就补点「战斗」，最多 3 次，仍不进则 dump 文本并抛异常。
- **反例**：**判据里不许出现「准备页已有的字」**。写判据前先问：这个字符串在当前页存在吗？存在即无效。

## #3 点对手卡被游戏当成拖动 → 列表位移 → 固定 x 全落空

- **现象**：`CannotFindException: 点第 2 张对手卡后没有弹出防守阵容浮层`；截图里列表整体左移（最左卡被切边）。
- **根因**：PostMessage 点击是 `WM_MOUSEMOVE` + `WM_LBUTTONDOWN/UP`，移动与按下间隔极短，游戏判定为拖拽；列表横向被拖动后，写死的 `OPPONENT_X` 就不再对准卡片。
- **现用处置**：①`opponent_card_x(index)` 用 OCR 找「胜利积分」标签、按 x 排序取实测中心，**每轮重试前重新实测**；②点卡后 3 秒没出浮层就**重点同一张卡一次**（用户定的窗口，`POPUP_WAIT=3.0`、`POPUP_RETRY=1`）。
- **反例**：这类「列表可拖动」的页面（对手卡、副本列表、预设列表）**一律实测坐标**，写死只是兜底。

## #4 分段开关的选中态 OCR 判不出，且「已开再点」会关掉

- **现象**：`快捷战斗 关 | 开` 两段文字 OCR 永远同时读到，判不出当前选中；曾怀疑是阈值问题。
- **根因**：选中态靠**底色**区分（白底），不靠文字。实测两段亮度：关 `75.2` / 开 `211.5`（差值 136，阈值 `SWITCH_DELTA=40` 完全够）——所以判不出不是阈值问题，是**读帧的时机**：`executor.frame` 在 `_frame` 非空时不刷新（`ok/task/TaskExecutor.py:376-384`），拿旧帧读就会读到过渡态。
- **现用处置**：`_luma_at()` 强制现抓帧（`executor.next_frame()`），同一帧读两段并打日志 `快捷战斗读数：关段亮度=… 开段亮度=…`。
- **反例**：①不要用 OCR 文字判选中态；②不要在「已开」时再点一次——会把开点成关。参考 YES-BD2 `free_switch.py` 的纪律：**最多只按一次，读不出就不按并报失败**。

## #5 确认框会连弹，只点一次就卡住

- **现象**：点「一键助力」后弹出「是否消耗数据模因×2为超链者助力」，脚本不动了（用户 2026-12-04 报，附截图）。
- **根因**：实现点完就等结果，没人处理确认框；且这个框可能连弹两次。
- **现用处置**：点完立即 `confirm_if_popup(HELP_CONFIRM_TEXT, ...)`，最多确认两次，之后才判 `HELP_DONE_TEXTS=('无法完成助力','数量不足','今日已助力','已达到上限')`。
- **反例**：任何「点了会消耗/会弹确认」的按钮，都要配「确认框处理 + 结果文案」两段，不能只点。

## #6 「获得物品」遮罩没有「确定」键

- **现象**：点「可领取」后全屏遮罩，脚本找不到按钮卡住（2026-12-04）。
- **根因**：遮罩底部只有「点击空白处继续」，没有确定按钮；按常规找「确定/确认」必然失败。
- **现用处置**：`CLAIM_HINTS=('获得物品','点击空白处继续')` → 点空白 `(0.649,0.775)` → 卡片转「今日愿望已达成」。
- **反例**：不要假定所有弹窗都有确定键。**先看该弹窗实际给了什么出口**。

## #7 「已祈愿完成」状态没有发布入口

- **现象**：共助面板卡住（用户 2026-12-04 报「已经祈愿完成的状态，脚本就会卡住」）。
- **根因**：把「点击发布祈愿模组」当强制入口，该文案不存在就抛异常。
- **现用处置**：共助面板四态分派——空槽→发布；「可领取」→领取；「今日愿望已达成」→跳过发布直接助力；「已捐献」→不动。无该文案即跳过。
- **反例**：**把「按钮不存在」当异常**要慎用。日常类面板多数是可跳过状态，缺入口优先当「今天做过了」。

## #8 采样会记下与游戏无关的点击

- **现象**：`clicks.jsonl` 里出现标题栏坐标 `y<0`、`x>1`、以及离屏坐标 `(0.8675,-0.11)`、`(1.1365,0.1364)`。
- **根因**：采样监听的是全局鼠标，用户点窗口标题栏、点别的窗口都会被记录。
- **现用处置**：分析前先过滤 `0≤x≤1 且 0≤y≤1`，再按时间窗截取「游戏段」。用户 2026-12-04 也明确：标题栏的记录不用管。
- **反例**：不要把全部点击直接当游戏操作去对齐。

## #9 采样按会话混目录（已修）

- **现象**：两轮采样会写进同一个 `screenshots/samples/`，`manifest.jsonl`、`clicks.jsonl` 混在一起。
- **现用处置**：`SampleTask` 每次开始建 `samples/<YYYYmmdd_HHMMSS>/`（重名加 `_2`），三份文件都落会话目录。
- **反例**：跨轮对齐点击与帧时，**必须按会话目录分开处理**。

## #10 PowerShell 写 UTF-8 会带 BOM，Python 直接炸

- **现象**：`Out-File -Encoding utf8` 写的 .py 被 Python 读时 `ModuleNotFoundError: No module named 'src'` / 首字符异常。
- **根因**：Windows PowerShell 5.1 的 `utf8` 是「带 BOM 的 UTF-8」。
- **现用处置**：用 `[IO.File]::WriteAllText($p, $text, [Text.UTF8Encoding]::new($false))`，或用 python 自己写；写完 `python -c "open(p, encoding='utf-8').read()"` 验证。
- **反例**：不要用 `Set-Content -Encoding UTF8`。另外控制台中文一律带 `PYTHONIOENCODING=utf-8`，否则 GBK 抛 `UnicodeEncodeError: 'gbk' codec can't encode character '\u0131'`。

## #11 `src.tasks.ArenaTask` 拿到的是类，不是模块

- **现象**：验证脚本里 `import src.tasks.ArenaTask as m` 后 `m.OPPONENT_X` 报 `AttributeError`。
- **根因**：`src/tasks/__init__.py` 里 `from .ArenaTask import ArenaTask` 让包属性 `ArenaTask` 指向**类**，遮蔽了同名子模块。
- **现用处置**：先 `importlib.import_module('src.tasks.ArenaTask')`，再取 `sys.modules['src.tasks.ArenaTask']` 拿模块。
- **反例**：不要对 `path` 做 `rsplit('.')` 去猜模块名。

## #12 ROI 缩略与整屏缩略混着比 → 永远判「画面变了」→ 永不补按

- **现象**：`press_and_confirm` 单测里「没确认 + 画面没动」本应「补按一次后放弃」，实际直接返回 `moved-on`、只按了一次。
- **根因**：基线用 `thumb(area)`（ROI 步进采样，shape 例如 23×150），比较时用 `small_screen(frame)`（整屏 `[::8,::8]`，shape 25×38）——**尺度不同 → `shape != shape` → 判定「变了」**。参考项目里 `still_before` 与比较用的是同一种尺度，所以没这个坑。
- **现用处置**：`press_and_confirm` 内部统一用 `small_screen(self.grab())` 取基线，不再接受外部传缩略图；`watch=False` 语义是「永不补按」，已同时把 `retries` 归零。
- **反例**：拿两种不同缩略方式的结果互比。要比就必须**同一个函数、同一尺度**。

## #13 `watch=False` 只去掉判据、没去掉重试次数

- **现象**：单测里 `watch=False`（会消耗资源的按钮）仍然按了两次。
- **根因**：只把 `baseline` 置 None，`moved` 恒 False，重试循环照跑。
- **现用处置**：在 `press_and_confirm` 里 `if not watch: retries = 0`。
- **反例**：关掉一个开关时，要把**由它派生的分支**一起关，而不是只关判据。

## #14 采样日志里没有「F 键」

- **现象**：BOSS 页「前往挑战」按钮带 F 角标，但采样里没有任何对应键盘记录，只有一次空点。
- **根因**：采样任务只监听 ESC 等关键键，普通游戏内快捷键不入日志；而且真人按 F 与脚本点按钮是两条不同路径。
- **现用处置**：以「点击按钮文字」为准（OCR 定位），不依赖 F。
- **反例**：不要把「采样里没有这个动作」当成「这个动作不是必要的」。

## #15 `wait_until` 默认 `time_out=0` 会变成框架默认值

- **现象**：调用 `wait_screen('xxx')` 不带超时，等得比预期久。
- **根因**：`ok/task/task.py:516` 的签名是 `wait_until(condition, time_out=0, ...)`，`0` 走执行器默认（可能很长）。
- **现用处置**：所有等待显式给秒数；长等场景（如整场战斗）才用 `ANCHOR_TIMEOUT=900` 这类明确值。
- **反例**：不要靠默认值。

## #16 单发点击没有回执

- **现象**：`click_rel` 发一次就 sleep，点被吞（动画中、窗口未激活）时无人知道，后面一路空等。
- **现用处置（已做一半）**：`click_rel_checked / click_text_checked` —— 点完等 `expect`，没等到补点一次，仍不行返回 `False` 交调用方决定；**会消耗资源的按钮仍是单点**（一键助力、选属性/选卡、开始战斗、结算点空白）。
- **反例**：不要对所有按钮无脑加重试——重复点会多消耗次数、双开战。

---

### #20 「底栏区任一命中」会被聊天栏点亮
主城判据原先只要求 `BOTTOM_NAV_STRICT` 里读到「主线/挑战/超链协会/竞技之域」任意一个。选对手页左下角【模拟战】聊天滚出「联动主线最后一关大佬们」，框中心 y≈0.939 正好落在带内 → `page_key()` 按 `PAGES` 顺序先命中主城，任务抛「开打前不在选对手页（实际「主城」）」退出（`stalls.md` S12）。
修法：底栏这类**会被滚动内容穿透的区域**，必须两组文案同时命中（`超链协会/超链终端/异格者` + `竞技之域/挑战/主线`），再把页面上独有的那句文案（`请选择挑战对手`）放进 `forbids`。

### #21 一步里重复读屏，把 OCR 耗时叠成「每步两秒」
同帧 1487×836 实测：全屏 OCR **585–604 ms**、底栏 78 ms、右下 48 ms。`has_any` 原先是「每个候选文案各跑一次全屏 OCR」（主城 4 文案 = 4 次 ≈ 2.4 秒），`page_key` + `dump` 再各一次。
修法：`BaseEtheriaTask` 加 0.25 秒同帧 OCR 复用（`_screen_boxes()` / `invalidate_ocr()`），`has_any` 改一次读屏 + 本地匹配，`click_rel` / `click_text` / `grab` 点完即失效。实测同一窗口内 4 次读屏只做 1 次 OCR。

**全软件统一口径（2026-12-05 落地）**：新增 `names_in(area, boxes)` / `screen_texts()`——范围过滤按框中心**本地筛**，不重新 OCR；`has_text` / `has_any` / `ocr_texts` 全部共用同一次读屏；缓存时间戳必须取 OCR **返回之后**（取开跑前等于刚写完就过期，第二句判据又重读）。判据里禁止出现 `has_text(A) or has_text(B)` 这种链式写法，一律 `has_any((A, B))`；循环体里先把 `names = self.screen_texts()` 取一次，再在本地判多件事。

### #22 「特殊排除」按读到的相性图标判 → 图标没读到时永不生效
`is_excluded(name, attrs)` 里第一句就是 `if not name or not attrs: return False`。而相性图标
（`ATTR_AREA` 那三个小图标）经常只读到 0–1 个——2026-12-06 实测「席琳丝」读到 `attrs: []`，
按「暗」上阵拿了 2820 分、写进排除表 `席琳丝=暗`，下一场照样被选中（日志「检查第 1 个 boss：席琳丝 → 可用」）。
修法：黑名单要拿**本场实际要用的预设**去比，不是拿读到的图标——`judge()` 先定 `preset`
（无图标 / 单图标 → `SINGLE_PRESET`，两图标含暗 → `TWO_ATTR_PRESET`，三图标 → 允许组合），
再用 `excluded_combo(name, preset)` 比对；`attrs` 只写进日志当证据（`（相性图标读到：无）`）。

---
## 附：参考项目里值得抄的兜底写法

| 手法 | 出处 | 落在我们哪里 | 状态 |
|---|---|---|---|
| `press_and_confirm`：没确认**且画面还停在按之前**才补按；补按前先再看一眼（慢机器已生效 → `late`） | YES-BD2 `src/utils/press_confirm.py` | `BaseEtheriaTask.press_and_confirm(name, press, confirmed, watch=True, time_out=3.0, retry_after=1.5, retries=1)`，返回 `confirmed / confirmed-after-retry / late / moved-on / not-confirmed` | **原语已落地**（桩单测过），任务未接线 |
| `small_screen()`（1/8 灰）+ `screen_changed()`（均值差 ≥ 8.0） | YES-BD2 `src/utils/screen_unchanged.py` | `BaseEtheriaTask.py` 模块级 `small_screen(frame)` / `screen_changed(before, after)`，`FRAME_CHANGE_MIN_DIFF=8.0` | **已落地** |
| 开关：先读→0.5s 复读取 max→**最多按一次**→按完反而变暗就按回去 | YES-BD2 `src/utils/free_switch.py` | `BaseEtheriaTask.ensure_switch_on(name, measure, press, on_above)` | **原语已落地**（桩单测过），`ArenaTask.ensure_quick_battle` 仍走旧 `read_switch_state` |
| `_click_until_changed`：基线取**第一次点击之前**的帧，点后 ROI 变化才算生效 | YES-BD2 `src/tasks/claim_page.py:364-395` | `BaseEtheriaTask.click_until_changed(name, click, area, attempts=2, wait=3.0)` + `thumb/thumbs_changed`（`CHANGE_CELL_DELTA=24.0`） | **原语已落地**（桩单测过），任务未接线 |
| `retry_on_action(action, reset_action, attempt=3)`：失败先复位再重来 | ok-nte `src/tasks/BaseNTETask.py:936` | 进页失败后的复位重进（`leave_to_main` + 重进） | 未落地 |
| `wait_click_confirm`：`wait_until(not find_confirm, pre_action=每 2 秒点一次)` | ok-nte `src/tasks/BaseNTETask.py:964` | 确认框连弹/遮罩（pitfalls #5 #6） | 未落地 |

> 状态（2026-12-05）：前四条已作为**原语**写进 `BaseEtheriaTask` 并通过桩单测；**尚未接进各任务**。接线属于改行为，先给方案再动。

---
## #23 协战列表的量：一格 19.5px、一行 5 格、一屏 40 格（2026-12-06 实测）

**测法**：真实采样（`screenshots\samples\20261206_133128`，51 次滚轮 + 11 次点击）里，
用户每点一次 boss 就滚 5 格，10 段间隔**全部是 5 格**。

| 量 | 实测 | 怎么量的 |
|---|---|---|
| 一格滚轮 | 19–20 px（均值 19.5） | 相邻帧（0.3s）模板匹配，位移远小于半行，无歧义 |
| 一行 boss 卡 | **5 格 ≈ 97 px** | 用户点击间隔固定 5 格；OCR「协战人数」中心间距 95 px 互证 |
| 一屏（794 px 客户端） | **约 41 格 ≈ 8 行** | 794 / 19.5 |

**陷阱**：直接量「两次点击帧之间移了多少」只有 +1~+2 px —— 不是没滚，而是每行版式一样、
行周期 ≈ 97 px，滚 5 格正好一整行，模板匹配锁到了下一行。**判位移只能用小于半行的跨度。**

**处置**：`WHEEL_ONE_ROW = 5`、`WHEEL_ONE_SCREEN = 40`；要滚 N 格就连发 N 个单格事件
（`WHEEL_NOTCH_GAP = 0.02`），一次塞一个大 delta 会被引擎吞；单行模式不递增（不滚 10/15）。
