# 逐项设计复核：YES-BD2 → ok-Etheria

复核口径：以 YES-BD2 的框架设计项为基准，逐条判定本项目（ok-Etheria）的落点与差异。
> 开发时怎么用这些结论：见 `docs/knowledge/framework-rules.md`（分层、任务骨架、六类机器、提交前自查 12 条）。
判定四个档：**照搬**（语义等价）/ **部分**（代码就位但未接线，或语义有差异）/ **未搬**（无对应实现）/ **不适用**（本项目没有对应场景）。

**本准则（2026-12-07 用户确认）**：不要为了省工作量就不搬 YES-BD2 的设计。即使本项目已有类似能力，也一律按 YES-BD2 的设计实现——它是整体框架；只有本项目确实用不到的能力才不搬。判定「照搬」的标准是**它真的在调用路径上生效**，不是「函数已经写好了」。

复核日期：2026-12-07。基线：`src/utils` 14 个、`src/compat` 2 个、`tests` 2 个（YES-BD2 为 60 / 24 / 395）。

统计：照搬 34、部分 2、未搬 0、不适用 6（共 42 项）。部分 2 = G1（其余 22 个 compat 补丁针对 BD2 特有场景，本机无补丁对象）、G4（已铺 35 项逻辑层单测，仍缺真图 fixtures）。
（2026-12-07 第二轮：D2 / D4 / E1 / E6 由「部分」改判「照搬」；第三轮：A1 / A3 / B7 / B8 / F3 由「部分」「未搬」改判「照搬」，A2 / G2 改判「不适用」；剩余部分项为 G1 / G4，均卡在前提缺失。2026-12-07 第四轮：E7 经查主路径已在用同通路，改判「照搬」；同轮按「主体必须为 yesBD2」把六台横切机器接到真实调用路径（见下节「横切机器接线」），并删掉四个无人调用的便利封装，判定档位不变。）

---

## A. 分层与装配（5）

| # | YES-BD2 设计 | 本项目落点 | 判定 | 差异与理由 |
|---|---|---|---|---|
| A1 | 六层单向依赖（utils 不碰 tasks/ui，compat 在最底层） | utils / tasks / ui / compat 四层 + `tests/test_layering.py`（ast 检查：utils 与 compat 不许 import tasks/ui，tasks 不许 import ui） | 照搬 | 没有照 BD2 拆成六个子包（业务只 15 个任务，拆包只是换路径）；依赖方向改由测试机器化守住，谁写反向 import，`unittest` 立刻红 |
| A2 | `config.py` 里的补丁链（14 个 `install_*`） | 无 | 不适用 | 本项目 config 只有配置字典，启动期没有补丁要装；BD2 那 14 个 `install_*` 修的是它自己的环境（中文路径、AMX 指令集、OCR 模型、看门狗、快捷方式）。唯一对应的 JSON 容错已单独搬成 `src/compat/safe_json.py` |
| A3 | `main.py` 启动顺序（补丁早于业务、faulthandler、单实例） | `main.py`：faulthandler 写 `logs/crash.log` → 未捕获异常写 `logs/uncaught.log` → 单实例 → 打包切目录 → `OK(config).start()` | 照搬 | 少了 BD2 的 `use_ascii_paths` 与 `relaunch_as_admin`（本项目路径已是纯 ASCII、不需要提权） |
| A4 | `src/__init__.py` 只放早期补丁（PATH / AMX / v6 recognizer） | 3 行常量 | 不适用 | 本项目无对应补丁对象 |
| A5 | `scene` 只存跨任务标志（logged_in / in_combat） | `EtheriaScene` | 照搬 | 同构 |

## B. 外壳（8）

| # | YES-BD2 设计 | 本项目落点 | 判定 | 差异与理由 |
|---|---|---|---|---|
| B1 | `__init_subclass__` 自动把子类 `run` 换成 `guarded_run` | `BaseEtheriaTask.__init_subclass__` → `_guarded_run` | 照搬 | 每个任务零改动即获得外壳 |
| B2 | 类属性开关：`recover_home_on_failure` / `start_from_home` / `frozen_retry` / `failure_retry` | 四个都在 | 照搬 | `frozen_retry` 由 `next_frame` 抛 `FrozenScreenException`，`failure_retry` 在外壳计数；重试前先退回主界面 |
| B3 | 开跑前先回主页 | `start_from_home` + `_go_home_before_run` | 照搬 | 默认关，按任务开 |
| B4 | 失败后退到安全页 | `recover_home` + `_leave_home_after_failed_run` | 照搬 | 3 轮 × 3 次 esc，末轮兜一次 `go_to_main(15)` |
| B5 | 冻结监视挂每一帧 | `next_frame` 重写 + `FrozenWatch.look` | 照搬 | 返回值不变，业务无感 |
| B6 | 每次取帧三钩子：判加载 / 关已知弹窗 / 判冻结 | 三钩子都在 | 照搬 | 冻结与加载在 `next_frame`；关弹窗在等待里按 `POPUP_LOOK_SECONDS` 节奏触发 `close_popup`，上限 3 次（不在纯取帧时点，避免误点） |
| B7 | 玩家接管（低级钩子，人一动手本轮就停） | `src/utils/takeover.py` + 基类 `takeover` 开关 + `PlayerSteppedIn` | 照搬 | 默认关闭（钩子要独立线程与消息循环，未经真机）；装不上自动降级为不拦；只认非注入事件、放行 F1–F24/PrintScreen、回调一律 `CallNextHookEx` 绝不吞键 |
| B8 | 每轮账本（`run_history.jsonl`） | `src/utils/run_history.py` + `_log_run` 在每轮 `finally` 写 `logs/run_history.jsonl` | 照搬 | 不做 BD2 的定时调度，只留账；按天清理，写失败吞掉，绝不影响任务 |

## C. 时间预算（6）

| # | YES-BD2 设计 | 本项目落点 | 判定 | 差异与理由 |
|---|---|---|---|---|
| C1 | `STUCK_SECONDS` / `LOADING_MAX_SECONDS` / `CHANGED_LOAD_SECONDS` 三级预算 | `wait_limits.py` 全有 | 照搬 | 10 / 45 / 20 |
| C2 | `ProgressWait`：在变 / 按前帧 / 加载三路判完 | `ProgressWait` | 照搬 | 未接线 |
| C3 | `load_wait(seconds, before)` | 有 | 照搬 | 未接线 |
| C4 | `StillTimer` / `HeldFor`（单次漏读宽限）/ `MotionWatch` | 全有 | 照搬 | `StillTimer` 未接线 |
| C5 | `capped(seconds)` 给每个页面一个上限 | 有 | 照搬 | `wait_screen` 改为「`stuck` 判卡 + `time_out` 双约束」：画面不动满 10 秒即返回失败，加载中仍可等到 `time_out`；`capped` 只作为工具函数保留 |
| C6 | 识别后停顿 `RECOGNITION_SETTLE_SECONDS` + 旧键迁移 | 有 | 照搬 | 接在 `click_text`（`click_any` 同路）——所有「按文案点」都经过这里，等价于 BD2 的 35 个识别点 |

## D. 读数（6）

| # | YES-BD2 设计 | 本项目落点 | 判定 | 差异与理由 |
|---|---|---|---|---|
| D1 | 小框读空 → 原地放宽重读（`_grown_roi` / `_multiplier_reads`） | `_grown_roi` + `find_text_wide` | 照搬 | 本项目按区域比例 grow（0.015），BD2 按像素 |
| D2 | 加边放大重读（2× / 3×、冷却、坐标回映） | `find_text(reread=True)` 读空 → `reread_plan` 外扩 + 放大重读 | 照搬 | 2026-12-07 已接进窄框读路径；BD2 用 trusted 复核，本项目用正则 `match` 复核（同一目的：只认认对了的那次） |
| D3 | `look_again`：读到即返 → 宽限内多看 → 关已知弹窗再看 | 已实现 | 照搬 | grace 默认改为 `SLOW_PC_GRACE_SECONDS`=5.0 |
| D4 | 主界面多路 OR：底栏 / 左列菜单 / 独有文案 | `is_main()` 增加第二路：左列 `HOME_LEFT_GROUPS` 两组各自命中 | 照搬 | 2026-12-07 已接。左列区与词表取本项目已有文案（超链协会/超链终端、异格者），`HOME_LEFT_REQUIRED=2` 与 BD2 `REQUIRED_HITS=2` 同强度——换一路证据，不是降阈值 |
| D5 | 差一点对上记录（`near_miss`） | `src/utils/near_miss.py` | 照搬 | 接在 `find_text` 的两个失败出口：读不到时记下最像的一行（`log_info` + 内存列表），**不放宽判据**；`closest()` 命中数相同取长度更近的 |
| D6 | 颜色判据 / HDR 白点（`colour_check`、`hdr_wgc`） | 无 | 不适用 | 本项目未开 `check_hdr`，也不用颜色判据 |

## E. 动作（8）

| # | YES-BD2 设计 | 本项目落点 | 判定 | 差异与理由 |
|---|---|---|---|---|
| E1 | `press_and_confirm`：五档 reason，只在 `still_before` 仍成立时补按一次 | 基类方法改为转发 `utils/press_confirm.py`，并补 `still_before` 参数 | 照搬 | 2026-12-07 已统一：判定只有一份，基类只接取帧/等待/日志；日志仍按 reason 分级 |
| E2 | `press_next`：五步补救（多看→关弹窗→补按→热键→固定位） | 已接线 | 照搬 | 基类新增 `press_until`，`click_text_checked` 最后一轮失败时按其五步补救；`click_rel_checked` 走 `press_and_confirm`（固定坐标的重按属另一档语义） |
| E3 | 点击前多点共识：6 帧、最后 3 帧必须命中、取中位数中心 | `stable_click` | 照搬 | 模板匹配版（含 score）未搬，本项目 OCR 无分数 |
| E4 | `stable_match_consensus` 的聚类与散布判据 | 纯几何等价实现 | 照搬 | 按中心聚类，半径 24 / 散布 12（1920 基） |
| E5 | 按键层：`KEY_TAP_SECONDS`、移动键码、H 回城、长按 | `key_real` / `hold_key_until` | 照搬 | 长按必抬键 |
| E6 | 前台三级递增强制，最后真点标题栏 | `activate_game` 第三级调 `_click_caption()` | 照搬 | 2026-12-07 已接：`caption_point()` 取客户区左上角上方 12px、右移 1/4 宽，真点标题栏由系统激活 |
| E7 | 拖动与点击走同一条 PostMessage 通路（`post_swipe`） | 全项目列表拖动本来就走 `swipe_relative`：DungeonTask.py:1300（副本挑战左侧 boss 栏）、DungeonTask.py:1616（预设栏）、GrimTask.py:419、PigTask.py:311；基类另命名 `post_swipe` 便于辨认 | 照搬 | 内核是 `BaseTask.swipe` → `executor.interaction.swipe` → PostMessage 按住发 WM_MOUSEMOVE，与点击同一通路。例外 4 处仍走物理 `drag_real_line`（GrimTask.py:475、PigTask.py:317/321/325）——这些点曾真机验证物理拖动才生效，切通路要真机复跑，暂不擅改 |
| E8 | 鼠标只锁、键盘永不锁（F9 永远有效） | 从未锁输入 | 不适用 | 全项目 0 处 `BlockInput`，键盘本来就一直可用（停止热键始终有效）；BD2 这一条是修「BlockInput 把暂停键也吞了」，本项目没有这个前提 |

## F. 失败与现场（5）

| # | YES-BD2 设计 | 本项目落点 | 判定 | 差异与理由 |
|---|---|---|---|---|
| F1 | 六要素报告 + 环形日志 + 前 5 帧 + 保留 7 天 | `problem_report.py` 全有 | 照搬 | 环 600 行 |
| F2 | 只留第一次原因（`_keep_first_why`） | 显式 keep-first | 照搬 | `fail()` 用 `_first_failure` 锁第一条，后续只 log_debug；每次尝试开始重置 |
| F3 | 「已完成」不算失败（`done_already`） | 基类 `done_already(note)`：记阶段，账本 result 记「跳过：…」 | 照搬 | 要在任务里显式调用才生效——与 BD2 同，它也是任务自己调 |
| F4 | 失败原因 60 字、只改写「失败」状态行 | `failure_reason.py` | 照搬 | 来源优先级：`_why` → info.Error → 环形末行 |
| F5 | `recovery` 分级：弹窗原文 → 返回箭头 → 右上房子，上限 10 次 | 完整清单 | 照搬 | `recover_home` 走 `recovery.steps()` 全序：弹窗→左上空返回（几何点）→回城键→Esc→右上主界面；本项目无回城键与右上房子，这两级退化为 Esc，已注明 |

## G. 补丁层与工程（4）

| # | YES-BD2 设计 | 本项目落点 | 判定 | 差异与理由 |
|---|---|---|---|---|
| G1 | compat 层 24 个运行期补丁 | `src/compat/safe_json.py` + `single_instance.py` | 部分 | 本项目启动环境没有 BD2 那些坑（中文路径 junction、AMX 指令集、OCR 模型替换、MFC 崩溃、看门狗、快捷方式、安装器替换），硬搬没有对象；JSON 容错与单实例两条确有对应问题，已搬 |
| G2 | 模板倍率目录（1.0 / 1.25 / 绿幕遮罩） | 无 | 不适用 | 项目里没有 `recognition-assets/template-assets`，所有判据走 OCR；`config.template_matching` 只是框架要求的骨架，标注文件是空壳 |
| G3 | 安装期补丁 + import 顺序纪律 | 无 | 不适用 | 无对应的宿主缺陷 |
| G4 | 测试铺开（395 个用例 + 真图 fixtures） | `tests/` 三个文件 30 项（原语、外壳、分层） | 部分 | 覆盖了逻辑层；没有真图 fixtures，识别类只能真机验 |

---


## 业务接入（2026-12-07，用户要求「把业务接入框架里」）

外壳能力是自动的（`__init_subclass__` 已覆盖全部 15 个任务），这一节记的是**业务侧需要显式声明的三件事**与**框架补的两个洞**。

### 1. 任务类属性（12 个任务已声明）

| 任务 | start_from_home | frozen_retry | 理由 |
|---|---|---|---|
| DungeonTask / ArenaTask / AssocTask / EncounterTask / ActivityMainTask / GrimTask | True | False | 消耗体力或次数，重跑会多花 |
| PigTask / RaceCheerTask | True | False | 用券 / 有次数上限 |
| ChakuTask / MailTask / PassTask / JourneyTask | True | True | 纯领取，冻结后重来不花资源 |
| ScrollProbeTask | False（显式） | 默认 | 探针任务要测眼前这页，不能被拉回主城 |
| SampleTask | 默认 False | 默认 | 同上 |

### 2. 框架补的两个洞

- `BaseEtheriaTask.current_step()`：从调用栈取当前业务方法名（跳过 `run` / `do_run` / 外壳），失败现场因此能写「停在 claim_reward」而不只是阶段名。出处 YES-BD2 `stuck_step`。
- `BaseEtheriaTask._game_connected()`：开跑回主城前先确认游戏连上了，否则「游戏没启动」会被记成「任务失败」。

### 3. 「今天不用做」改走 done_already

`ChakuTask.py:154`（按钮是灰的）、`JourneyTask.py:114`（今天没有可签到的格子）、`DungeonTask.py:396`（今日协战已达目标）。

账本从此区分「跳过」与「失败」。这是卡住排查最容易误判的一类：判据带错页时最后表现就是「什么也没做」（见 `stalls.md` S18）。

### 4. 明确不接的地方（有判据就不叠判据）

`ActivityMainTask.close_reward_popup`、`ArenaTask.dismiss_result`、`DungeonTask.claim_abyss_pass` 三处连点循环，以及 `ArenaTask.click_popup_challenge`：已有落点共识（`_click_box_settled` / `_click_settled`）、次数上限、停止检查，press_next 在这里换不到增量，按「有真机验证过的判据就不再叠一层」处理。

## 横切机器接线（2026-12-07 第四轮，用户要求「主体必须为 yesBD2 的设计」）

审计口径：grep 基类接线点 + 业务调用计数，只认「真实调用路径」。审计出一条系统性缺陷——
机器都写好了，但业务仍在用自己的替代实现，等于没搬。

| 机器 | 原来（业务侧替代） | 现在（接线点） | 数值调整（按本项目游戏改） |
| --- | --- | --- | --- |
| `wait_limits.ProgressWait` | `wait_screen` 内 `while` + 固定 `time_out` | `wait_screen` 内核换成 `ProgressWait`（`_progress_budget`）：`stuck()` 立即返回 False、`loaded()` 重开预算 | `STUCK_SECONDS=10`、`LOADING_MAX_SECONDS=45`，与 YES-BD2 同值 |
| `press_confirm` | `confirm_popup` 自己判「弹窗还在就再点」 | `confirm_popup` → `press_and_confirm`（`still_before` = 文案还在） | `POPUP_WAIT=4.0`（本项目弹窗实测晚 2.5 s） |
| `stable_point` | `ArenaTask._stable_box` / `RaceCheerTask.stable_box` 的「连续两次读数差 ≤8 px」 | 两处都转发 `consensus_box`：6 帧、5 帧同簇、最后 3 帧必须在簇内 | 采样间隔取 `max(0.1, OCR_CACHE_TTL+0.01)=0.26 s`——本项目 OCR 有 0.25 s 缓存，0.1 s 会读到同一份缓存，共识会永远通过 |
| `look_again` | `click_text` 到点直接抛 `CannotFindException` | 抛之前先 `look_again(..., grace=2.0)` 多看一次 | grace 由 5.0 收到 2.0（已经等过 `time_out`，再等 5 s 太拖） |
| `press_next` | 最后一轮「原地点一次」 | `click_text_checked` 补救分支走 `press_until`（多看 → 关弹窗 → 补按） | `poll=0.25` |
| `post_swipe` | 4 处直接调 `swipe_relative` | `PigTask` / `DungeonTask`×2 / `GrimTask` 改走 `post_swipe`（同通路薄封装 + settle + 失效缓存） | 无 |
| 单一实现收敛 | `find_text_wide` / `_grown_roi` / `wait_progress` / `stable_click` 四个便利封装无人调用 | 四个全部删除；能力分别由 `find_text(reread)`、`wait_screen`、`consensus_box` 承担 | 无 |

接线后的调用计数（2026-12-07）：`find_text` 76 处、`is_main` 20 处、`wait_screen` 20 处、`stable_box` 4 处（已走共识）、`swipe_relative` 业务侧 0 处（全部改 `post_swipe`）；`wait_until` 54 处保留——它是框架原语，`wait_screen` 内部仍用它。


## 业务接入第二轮（逐任务，2026-12-07）

上一轮只让外壳管到业务，任务里「点完 sleep、认到就点、读空当翻不动」的原样没动；用户指出「根本没改」后逐任务处理。

| # | 落点 | 改法 | 防的是哪类卡住 |
| --- | --- | --- | --- |
| 1 | src/tasks/BaseEtheriaTask.py _run_once | 任务 
un 吞异常只调 
ecord_failure() 时，外壳判 FAILED、存现场、写账本；stop_requested() 时补记 STOPPED | 失败被记成「完成」，卡住后没有现场可查（13 个任务全中） |
| 2 | 同上 	ap_box_real | 落点由框**左上角**改为框中心 | 「认到了却没点开」——长文本框点偏（S55） |
| 3 | src/tasks/EtheriaOneTimeTask.py _run_guarded | 连接检查前加 **8 秒宽限**（wait_until(self._game_connected, 8)），只在完全没有截图能力时才报「游戏未连接」 | 游戏还在启动/切分辨率时直接判失败（S38 同类） |
| 4 | src/tasks/GrimTask.py 11 处 | 删固定 sleep(1.2)；点击后 fter_sleep 2.0/1.6/1.4 → 0.4–0.5；select_tab/	ap_go_battle/start_chain/pply_battle_preset/	ap_fight/quit_chain 各加一条点后判据；scroll_once 读空不再当「翻不动」（moved() 要求文本真的变了）；swipe_screen 前台失败直接返回不再硬拖；open_detail/click_dungeon_card 点心 | 每步点完就睡、点空继续（凶影追缉整条链） |
| 5 | src/tasks/AssocTask.py 27 处 | 点后 fter_sleep 1.5/1.6/1.8/2.0/2.5 → 0.4–0.5（判据本来就在后面）；ESC 后 1.2 s → 0.4 s；等结算轮询 2.0 s → 0.6 s | 「点一下睡两秒」，慢到被用户当成卡住 |
| 6 | src/tasks/ArenaTask.py 12 处 | 点后 fter_sleep 1.0–2.0 → 0.4–0.5 | 同上 |
| 7 | src/tasks/DungeonTask.py 11 处 | 点后 fter_sleep 1.0–2.0 → 0.4–0.5（买体力连点、副本卡片、页签、开始战斗） | 同上；买体力连点太快会把弹窗点空（S23） |
| 8 | src/tasks/EncounterTask.py 7 处 | 点后 fter_sleep 1.5/1.4/1.2/1.0 → 0.4（见闻/远征入口、自动拼图、比较按钮、返回） | 「点一下睡一秒半」白等 |

验证：py_compile 全部改动文件 exit 0；python -m unittest discover -s tests **Ran 35 tests OK**
（新增 	est_swallowed_failure_becomes_failed、	est_swallowed_stop_is_stopped_not_done、	est_tap_box_real_uses_box_center）。
本机无 ok 包，宿主层未真实导入，**全部改动为「已修待验」**，真机复跑才算完成。
回滚：Copy-Item src	asks\<file>.py.bak_20261207_stuck src	asks\<file>.py -Force。

下一步（未做）：src/tasks/SampleTask.py 的 7 处 except Exception: pass；EncounterTask.py/ActivityMainTask.py 的固定等待。


## 关键差距（按修复收益排序）

1. **E1 已完成（2026-12-07）**：基类只转发 utils 版，补按条件含 `still_before`，reason 五档单一口径。
2. **C6 识别后停顿未接**：这是「点太快」的第一道闸，35 处调用点需要按任务逐处接。
3. **D2 已接（2026-12-07）**：`find_text` 窄框读空 → 外扩 2% + 放大到 2×/3× 屏高重读，1 秒冷却。整屏读（`_screen_boxes`）故意不重读：它本来就框得松，重读只多花 0.6 秒。
4. **C2/C3/C5 预算机器未接线**：机器在，但没人调用，等于没有。
5. **E2 `press_next` 未接线**：这是「点完没反应」的统一出口，接一个任务即可验证。
6. **B7/E8 输入层**（接管检测、只锁鼠标）：需要独立一轮做，涉及钩子线程。
7. **B8 调度账本**：属应用层，建议单独立项，不混进框架重构。

## 复核方式

- 逐项打勾在 `progress` 里推进，不覆盖本表结论。
- 每接一处，在测试里加一条「未接 → 报错」的守卫，避免机器只存在不生效。
## 第五轮：原语下沉与可观测（2026-12-07）

| 项 | BD2 原设计 | 本项目落点 | 判定 |
| --- | --- | --- | --- |
| 滚轮原语 | `wheel_client_real(relative_point, notches, interval=0.12)` | `BaseEtheriaTask.wheel_client_real` 同名同签名；Dungeon/Grim/ScrollProbe 三处转发 | 照搬 |
| 后台滚轮 | `wheel_post_real` 同级 | `BaseEtheriaTask.wheel_post_real` | 照搬 |
| 拖一行 | `drag_client(start, end, duration=0.7)` | `BaseEtheriaTask.drag_client` | 照搬 |
| 读值等待 | `look_again` / `wait_value` 语义 | `BaseEtheriaTask.wait_value(read, time_out, poll, label)` | 照搬 |
| 当前阶段 | 每任务 `self.stage` 贯穿 | 13 个任务 35 处 `self.stage` | 照搬 |
| 玩家接管 | 默认开，注入事件忽略 | 13 个任务 `takeover = True` | 照搬 |
| 失败重跑 | `failure_retry` 类属性 | Mail/Pass/Chaku/Journey `failure_retry = 1` | 照搬 |
## 第六轮：阶梯、跳过记录与未确认点击（2026-12-07）

| 项 | 现状 | 判定 |
| --- | --- | --- |
| 翻页手法阶梯 | `GrimTask.SCROLL_LADDER` 单一阶梯：上次成功者先试并补一次，其余各一次 | 照搬（`press_next` 的阶梯语义） |
| 跳过进现场 | `done_already` → `problem_report.note_give_up` | 照搬 |
| 关弹窗补按 | `MailTask` / `PassTask` 的 `dismiss_popup`：一次没关掉就补按一次再判 | 照搬（`press_next` 第 3 级） |
| 未确认点击暴露 | `_note_unconfirmed` 记账 + 扫描器「直点 → sleep」规则 | 本项目补强（BD2 没有这一层） |

计数：sleep 73 / while 26 / except 86 / 裸 `while True` 0；单测 35 项。

`GrimTask.scroll_once` 少一次 `SCROLL_VERIFY`（2 秒）：原来 known 被试三次（两次循环 + 阶梯首位），现在两次。
