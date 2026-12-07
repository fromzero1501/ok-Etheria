# 按 YES-BD2 设计重构 ok-Etheria（框架层）— 复核清单

日期：2026-12-07
范围：框架层（外壳 / 等待 / 读数 / 点击 / 退路 / 报告），**不动**任何已真机验证的业务判据与坐标。
参照：`D:\工作\源码\YES-BD2-main`（BaseBD2Task.py 3146 行 + src/utils 60 个原语 + src/tasks/recovery、problem_report、failure_reason）。

---

## 0. 一句话结论

卡住的根因不是某一个判据写错，而是**没有外壳**：任务自己 `run` 一遍，卡住时既没人发现、也没人留现场、更没人退出来。
这次把 YES-BD2 的六类横切机器搬进基类与 `src/utils`，让 18 个业务任务**不改结构**就获得：自动套壳、卡住自认、退路分级、现场留证、原因可读。

验证状态：编译通过（15 文件）+ 18 项离线单测全绿；**真机未跑，标「已修待验」**。

---

## 1. 落地清单

| 文件 | 职责 | 来源（YES-BD2） | 状态 |
|---|---|---|---|
| `src/utils/screen_unchanged.py` | 1/8 灰度差分，判「画面变了没」 | screen_unchanged.py | 新建 |
| `src/utils/wait_limits.py` | 等待预算：`ProgressWait` 三结局（卡住/加载/已离开）、`StillTimer`、`HeldFor`、`MotionWatch`、弹窗回调 | wait_limits.py 337 行 | 新建 |
| `src/utils/press_confirm.py` | 按一下→限时确认→必要时补按一次，reason 五档 | press_confirm.py 93 行 | 新建 |
| `src/utils/press_next.py` | 「按了没反应」五步补救：多看帧→关弹窗→补按→热键→固定位置 | press_next.py 163 行 | 新建 |
| `src/utils/frozen_screen.py` | 冻结监视：像素不动 10s、连按 3 次不动、加载词/加载环 | frozen_screen.py 243 行 | 新建 |
| `src/utils/ocr_reread.py` | 读空后加边放大 2×/3× 重读，带冷却 | ocr_reread.py 125 行 | 新建 |
| `src/utils/ocr_size.py` | 明确「不预缩」+ 区域外扩 | ocr_size.py | 新建 |
| `src/utils/home_confirmation.py` | 主界面三路旁证（左侧栏成组命中 ≥2、亮度、抽抽乐） | home_confirmation.py 255 行 | 新建 |
| `src/utils/stable_point.py` | 多点共识：连看 6 帧、最后 3 帧必中、中位数中心 | image_utils.py:88-236 | 新建 |
| `src/utils/problem_report.py` | 黑匣子：环形日志 + 失败帧 + 前 5 张小帧 + 摘要 + 去重 | problem_report.py 1161 行 | 新建 |
| `src/utils/failure_reason.py` | 失败原因一句话（`_why` → info.Error → 最后一行日志） | failure_reason.py 132 行 | 新建 |
| `src/utils/recovery.py` | 退路清单与「退一次有没有换页」的判据 | recovery.py 757 行 | 新建 |
| `src/compat/safe_json.py` | 原子写 JSON，坏文件改名 `.corrupt` 留证 | compat/safe_json.py | 新建 |
| `src/tasks/BaseEtheriaTask.py` | 外壳 + 新原语接线（见 §2） | BaseBD2Task.py | 改（只增） |
| `tests/test_utils.py` / `tests/test_guard.py` | 18 项离线单测（不启游戏） | tests/ | 新建 |

---

## 2. BaseEtheriaTask 新增内容（只增，未改任何既有方法体）

类属性（子类声明式开关）：

- `start_from_home = False`：开跑前是否先回主界面
- `recover_home_on_failure = True`：失败后是否分级退回主界面
- `stage_name = ''`：当前阶段

新增方法：

| 方法 | 作用 | 对应 YES-BD2 |
|---|---|---|
| `__init_subclass__` | 把每个子类的 `run` 换成外壳；继承的子类不重复包 | `BaseBD2Task.__init_subclass__`（:798-893） |
| `_guarded_run` | 开跑记现场、失败留证、`TaskDisabledException` 原样穿透 | `guarded_run` |
| `_finish_failed` | 写原因 + 留一帧 + 按需退回主界面 | `_leave_home_after_failed_run` |
| `stage(name)` | 记「现在在哪一步」 | `note_stage` |
| `fail(reason, raise_it=False)` | 显式宣告失败（否则 `return False` 的失败外壳看不见） | `problem_report.note_problem` |
| `next_frame`（重写） | 每帧顺手喂冻结监视 | `capture_frame` 三钩子之一 |
| `still_for()` | 画面已经静止多久 | `FrozenWatch` |
| `_sleep_after_recognition()` | 识别到 → 动手之间留 0.3s（可配 `识别后等待秒数`） | `_sleep_after_recognition`（35 处） |
| `_grown_roi(area, grow)` / `find_text_wide` | 读不到就放宽区域再读（阈值不动） | `_grown_roi` / `_multiplier_reads` |
| `look_again(look, grace, popups)` | 看一眼→框内多看→关弹窗再看 | `look_again`（:1389-1420） |
| `stable_click(find, ...)` | 多点共识取中心再点 | `stabilize_template_match` |
| `wait_progress(seconds, ...)` | 等待有预算，返回 `(ok, why)` | `ProgressWait` / `load_wait` |
| `recover_home(rounds)` | 关弹窗→esc 退回，几轮不行再 `go_to_main` | `recover_to_home` |

---

## 3. 全局生效点与副作用（必须知道）

1. **所有子类 `run` 都被包了一层**（`__init_subclass__`）。
   副作用：异常时多一次 `failure_reason.ensure` + 一次落盘（失败帧最多 1 张 1920 宽 + 5 张 480 宽）+ 一次 `recover_home`（最多 3 轮，每轮 3 次 esc，约 3–6s）。
   关掉某个任务的退回：在该任务类里写 `recover_home_on_failure = False`。
2. **`next_frame` 每帧多一次 192×108 缩放 + 差分**（约 0.2ms），不改变返回值。
3. **正常完成与用户停止不落盘**（`DONE`/`STOPPED` 不写现场），避免噪音。
4. `fail()` 之后正常 `return` 的失败**会**落盘（`scope.result` 已置 FAILED，`_guarded_run` 不再覆盖）。

---

## 4. 待接线（业务侧，本轮未动）

按价值排序，接一处改一处，每处都只在「点一下/等一会儿」这类位置上替换：

1. `DungeonTask` / `ArenaTask`：把「点挑战 → 立刻读下一页」改成 `press_and_confirm(...)` 或 `stable_click(...)`（S46/S37 的形状）。
2. 所有 `except Exception`：前面补 `except TaskDisabledException: raise`（S25 的坑）。
3. 读一次就判的判据 → `look_again`（S51 页签行入场、S14 右侧竖排）。
4. 小框判据 → `find_text_wide` / 读空重读（S16/S18 切字）。
5. 固定 `sleep(2)` / `while` 死等 → `wait_progress(...)`（S34/S38/S42/S54）。
6. 资源为 0 的循环 → `fail()` 出口（S22/S49）。
7. `start_from_home = True` 只在「从哪都能开」的任务上开（如 `AssocTask`、`MailTask`）。

---

## 5. 真机复核清单（勾选用）

前置：`ok-Etheria` 用 bundled python 跑；真机开游戏、分辨率 1414×794 与 1920×1080 各跑一次。

- [ ] 启动后随便跑一个任务，日志出现 `run_scope` 挂上的痕迹（无异常不落盘属正常）。
- [ ] 手动把游戏切到结算页卡住，任务 10s 内判定「卡住」，并在 `screenshots/problem_report/<日期>/` 下生成一份目录，含 `summary.txt`、`record.json`、`frame.png`。
- [ ] `summary.txt` 里「卡在」「读到」「原因」三段都有内容，不是 `-`。
- [ ] 失败后任务没有停在半路，回到了主界面（或日志写明「退回主界面没成功」）。
- [ ] 用户按停止 → 任务立刻停，**不**生成 problem_report 目录。
- [ ] `press_and_confirm` 接线处：点完等 3s 内确认；点空时日志出现 `not-confirmed` 并补按一次，不是一路点下去。
- [ ] `stable_click` 接线处：浮层滑入时点中的位置与停稳后一致（对比日志里的 center 与最终位置，差 ≤ 8px）。
- [ ] `wait_progress` 接线处：加载中不被判成「卡住」（日志显示 `loaded` 而不是 `stuck`）。
- [ ] 冻结监视误报检查：战斗中技能特效持续变化，不应触发「卡住」（若误报，把 `FROZEN_SCREEN_SECONDS` 从 10 调到 15）。
- [ ] 两个分辨率各跑一次，主界面判定与退路都不误判（S18/S23 的形状）。
- [ ] `safe_json` 接线后（如写配置处）断电模拟：把 json 改成半截，启动不崩、生成 `.corrupt` 留证。

差分探针（证明修/未修不同）：

- 把 `RECOGNITION_SETTLE_SECONDS` 临时改 0，同一点击位置连跑 3 次，统计「点空」次数；恢复 0.3 再跑 3 次，点空次数应下降。
- 把 `FROZEN_SCREEN_SECONDS` 临时改 3600，复现「卡住」场景，任务应一直等到超时；恢复 10 后应 10s 内判卡住。

---

## 6. 回滚

只增不改，回滚等价于删两处：

1. `src/tasks/BaseEtheriaTask.py`：删掉 `import functools` 后新加的 `from src.utils import ...` 两行、`RECOGNITION_SETTLE_*` / `RECOVERY_ROUNDS` 常量块、以及 `class BaseEtheriaTask` 里 `# ---------------- 外壳开关` 起、`def recover_home` 结束的整段。
2. 删除新增文件：`src/utils/{screen_unchanged,wait_limits,press_confirm,press_next,frozen_screen,ocr_reread,ocr_size,home_confirmation,stable_point,problem_report,failure_reason,recovery}.py`、`src/compat/`、`tests/`。

改前未建 `.bak`（本轮为新建文件 + 基类只增），回滚以本清单为准；`git diff` 可核对改动范围。

---

## 7. 未验证 / 风险

- 真机未跑：外壳的 `recover_home` 在真实页面上的 escalation 顺序还没验证过（尤其「esc 会不会退出战斗并掉奖励」）。
- `recover_home_on_failure` 默认 True，对「失败后需要人工看一眼现场」的任务可能多余——先跑一轮，误退的任务逐个关掉。
- `stable_click` 每次多花约 0.6–1s，只在「点错就卡死」的按钮上接。
- `press_next` / `press_confirm` 已就绪但业务侧尚未调用，属于「有能力未接线」。
- HDR 与 OCR 加速（YES-BD2 的 hdr_wgc / ocr_models / ocr_memory 补丁）不在本次范围。
