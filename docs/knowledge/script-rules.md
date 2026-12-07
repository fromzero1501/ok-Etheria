# 业务脚本编写规则

> 2026-12-07 定稿。适用于 `src/tasks/` 下所有任务脚本（含以后新增的）。
> 上位规则：`AGENTS.md`「框架优先：新任务只写业务判据」；框架能力清单：`framework-rules.md`；
> 已发生的卡住案例：`stalls.md`（S1–S56）。本文件只讲「怎么写才不卡」，不复述框架有哪些方法。

---

## 0. 三条铁律

1. **每个循环都要有一个不依赖游戏配合的出口**（超时、轮数、停止请求），且出口必须在正常路径之外可达。
2. **每一次「识别 → 动作」都要有动作后的判据**；判据只看画面/文字，不看「我刚才点过了」。
3. **读不到 ≠ 没变化 ≠ 可以做下一步**。读空要单独处理，不能掉进"相同内容"分支，也不能当成"到底了"。

违背这三条中的任何一条，逻辑再对也算没写完——这类脚本在真机上不会报错，只会安静地停在某个页面。

---

## 1. 十二类卡住模式（全量检查中反复出现的）

| 编号 | 症状 | 现场判据 | 正确写法 | 反例 |
| --- | --- | --- | --- | --- |
| P1 | 无限滑 / 无限等 | `while` 体里只有「读到目标就 return」，读空时计数不增长 | `if now == before or not moved: stuck += 1`，读空按「没变」算，满 N 次 `dump_texts` + 抛 `CannotFindException` | `if now and now == before`（S56、PigTask 原 242 行） |
| P2 | 后台拖拽被丢掉，误判「到底」 | `ensure_foreground()` 单独一行、不看返回值 | `if not self.ensure_foreground(): return False`（或计数为无效滑） | PigTask 原 `drag_list_once` |
| P3 | 第二遍跑不领奖 / 重复做 | `__init__` 里的 dict/list 在 `run`/`do_run` 开头没清 | 每轮入口 `clear()` 或重新赋值；确实要跨轮的写进 `note` 并注释理由 | PigTask `_ticket_miss` |
| P4 | 按了停止还在做下一步 | `except TaskDisabledException:` 后只 `log_info` | `log_info` 之后 `raise`，交给外壳统一收口（`_run_once` 已置 STOPPED） | 7 个任务的 `run()`（2026-12-07 已修） |
| P5 | 点完没反应，一直等 | `click`/`tap_*` 后直接 `sleep(2)` | 点后 1 秒内先判「直接结果是否消失」（`wait_until(lambda: not has_text(...), 1)`），再进长等待 | ArenaTask `_popup_challenge_gone` 是对的写法（S44） |
| P6 | 浮层滑动中被点，落空 | 单帧读框就点 | `consensus_box`（6 帧、最后 3 帧必中）或 `_stable_box`（两次中心差 ≤ 8） | S46：734 → 476，差 258 px |
| P7 | 卡片被拖走 / 列表跳动 | 在卡片文字或可滚列表上起手点击 | 拖拽只走 `post_swipe`/`swipe_relative`；点击走 `tap_real`；起手点避开文字（S19/S27） | PigTask `jump` 分支（已删） |
| P8 | 字读不到就降阈值，误命中 | 判据 `threshold` 被调低 / 放宽区域 | `find_text(reread=True)`（外扩 + 2×/3× 放大）；区域按「采样 ∪ 真机」放宽，不降阈值 | S12「主线」被聊天点亮、S16 把自己切掉 |
| P9 | 卡在动画中间帧 | 点前只读一次坐标 | 入场/翻页容器先 `consensus_box` 再点；页签行用 `wait_until` 重试 | S14 进 hub 1.58 s 就点、S51 页签只读一次 |
| P10 | 任务吞异常，外壳记「完成」 | 业务 `run` 里 `except Exception: record_failure(e)` 后不抛 | 保持现状即可（`_run_once` 已收口为 FAILED 并存现场）；但**不许** `except Exception: pass` | S55 之前的十三个任务 |
| P11 | 转场没结束就判失败 | 固定 `sleep(1.0~2.0)` 后立刻判定 | 换 `wait_screen`（含卡住判定、加载豁免）；确有必要的固定等待必须写理由 | S38 进关转场 3 s 而窗口 1.0 s |
| P12 | 资源为 0 仍循环点 | 灰按钮/次数 0 时仍进连点循环 | 进循环前先读余量，余量为 0 记「正常收工」；连点上限 3 次后 `OutOfAttempts` | S49 次数 0 照打、灰按钮点到死循环 |

---

## 2. 任务骨架

```python
class XxxTask(EtheriaOneTimeTask, BaseEtheriaTask):
    # 行为声明：四个类属性必须显式写，不许依赖默认值去猜
    start_from_home = True      # 开跑前先回主城（需要从任意页面开始的写 True）
    frozen_retry = False        # 画面冻结时是否退回重来（可重试的写 True）
    failure_retry = 0           # 业务失败重试次数（会消耗资源的保持 0）
    recover_home_on_failure = True
    stage_name = 'xxx'

    def run(self, *args, **kwargs):
        super().run(*args, **kwargs)          # 放行框架前置（新框架里是空实现，保留调用以示链路）
        self.bring_game_front()               # 需要前台的任务（物理点击/拖拽）才写
        try:
            self.do_run()
        except TaskDisabledException:
            self.log_info('已按手动停止')
            raise                              # P4：停止穿透
        except Exception as error:
            self.record_failure(error)         # 交外壳记 FAILED + 存现场
            self.log_error('xxx 异常退出', error)

    def do_run(self):
        ...                                    # 只出现：判据、上表原语、fail / done_already / stage
```

约束：

- `do_run` 里**不允许**出现自己写的 `while True` + `sleep`；要么用 `wait_screen`，要么写成「有硬 deadline + stop 检查」的循环。
- 每个阶段的边界调 `self.stage('阶段名')`，出问题时 `stuck_step()` 与 `problem_report` 才能指出停在哪。
- 「今天不用做」调 `self.done_already('说明')`，不要 `return False`。
- 「做不了」调 `self.fail('原因')`（不抛）或抛 `CannotFindException`（要中断），不要只写日志。

---

## 3. 等待分级

| 类型 | 写法 | 上限 | 备注 |
| --- | --- | --- | --- |
| 等页面/等文案 | `wait_screen(texts, time_out=...)` | 默认 15 s，卡住由 `ProgressWait` 判 | 内含加载豁免、关弹窗 |
| 等任意条件 | `wait_until(check, time_out=...)` | 必须给 `time_out` | 至少看一次 |
| 点后确认 | `press_and_confirm` / `press_until` | 3 s 确认 + 1 次补按 | 花钱动作 `watch=False` |
| 转场 | `wait_screen` 或 `sleep(0.4~0.6)` | 转场 ≤ 1 s 时可接受 | 必须写理由 |
| 战斗内降频 | `sleep(1~3)` | 刻意 | 注释写「战斗降 OCR」，不许被后续改动当成可优化项 |
| 失败退避 | `sleep(3.0)` | 仅限连续失败重试前 | 写清「退避，避免立刻重试」 |

规则：固定等待 ≥ 1.5 s 且后面没有判据接住，一律视为缺陷；扫描器会报（`tools/scan_task_hazards.py`）。

---

## 4. 点击与拖拽

- 点文本用 `click_text`；要知道成不成用 `click_text_checked`；点框用 `tap_box_real`（内部取框中心）。
- 会动的东西用 `consensus_box`，点 `result.center`，不要点单帧坐标。
- 拖列表用 `post_swipe(x1, y1, x2, y2, duration=秒)`；`duration` 单位是**秒**（框架 `swipe` 内 ×1000），0.6 = 600 ms。
- 物理拖拽（`drag_real_line`）只在「PostMessage 合成消息不被消费」时用，用前必须确认前台成功。
- 落点前先判资源余量（次数/体力/票），为 0 是正常收工，不进循环。

---

## 5. 读数

- 窄框读空先外扩（`grow_area`）再放大（2×/3×），已封装在 `find_text(reread=True)`，不要手写第二份。
- 整屏读（`_screen_boxes`）不重读：本来就框得松，重读只多花 0.6 秒。
- 读空时如果要判「列表没动」，必须显式写 `now == before or not now`（P1），不要用 `now and now == before`。
- 差一点对上（`near_miss`）只记日志，不放宽判据；看到「差一点对上」先查区域是否切掉了字。

---

## 6. 异常与停止

- 停止（`TaskDisabledException`）必须穿透；只允许在 `finally` 里做清理（`pin_game_top(False)`、`stop_record()`）。
- 业务异常：`record_failure(error)` 后不再抛（外壳收口）；要立刻中断就抛 `CannotFindException`。
- 派生物（战报写盘、配置保存、探针采集）失败只记日志，不许打断主流程——但注释里要写「派生物，失败不阻断」。
- `except Exception: pass` 只允许出现在「探针/监听器清理」与「释放资源」两类，其它一律改成 `log_debug`。

---

## 7. 跨轮状态

- `__init__` 里建的可变状态（dict/list/set）默认视为**跨轮残留风险**：在 `run` 或 `do_run` 开头清空。
- 确实要跨轮（例如账号偏好、上次成功的记录）必须：写进 `note`、注释写明「跨轮保留的理由」、并在 `reload_config` 时校正。
- 计数器（`_count`、`_fail_streak`）每轮入口归零；探针的 `lines` 也归零（ScrollProbeTask 2026-12-07 修）。

---

## 8. 提交前自检（可执行）

```powershell
# 1) 结构问题（循环出口 / 静默异常 / 无上限等待）
python tools/scan_task_hazards_deep.py

# 2) 模式问题（读空短路 / 忽略前台 / 裸吞异常 / 大固定等待 / 可变实例状态）
python tools/scan_task_hazards.py

# 3) 编译与单测
python -m compileall -q src tests
python -m unittest discover -s tests
```

人工过一遍：

1. `do_run` 里每个 `while` 都有 deadline/轮数/`stop_requested` 三者之一。
2. 每个 `click` / `tap_*` / `swipe` 后面 5 行内能找到判据（`wait_until` / `wait_screen` / `has_text`）。
3. 每个 `except` 要么 `raise`，要么留下 `record_failure` / `fail` / `log_*`。
4. 每个 `ensure_foreground()` 的返回值都被使用。
5. 每个 `run` 开头都清了本任务的实例状态。
6. 新增的每个常量都在注释里写了来源（采样、实测日期、用户原话）。

扫描器的已知误报（不要照着改）：

- `while cond:` 由条件自身退出（如 `while os.path.exists(...)` 里 `name` 递增）——看条件，不看 `break`。
- `except TaskDisabledException: raise` 被算作「只记日志」——v2 已按 `raise` 识别，v1 有误报。
- `press_and_confirm()` 不传 `time_out`——基类默认 `CONFIRM_TIMEOUT_SECONDS=3.0`。
- 配置声明 `self.default_config = dict()`——`__init__` 里的空容器不都是状态。
- `ActivityMainTask` 的 `_click` / `_tap` 包装层——`click_rel` / `tap_real` 写在包装里，判据在调用方。
- `ArenaTask` 结算连点空白、`EncounterTask` 竖排图标连点——成组连点按采样还原（AGENTS 第 5 条），
  判据在循环头；新加的「直点未跟判据」只抓「点 → `self.sleep`」的确定形态，循环推进不算。

---

## 9. 业务层迁移进度与门禁（2026-12-07）

业务层还没有全部交出 while / sleep / except。已经做掉的是「让它不能再偷偷退回去」：

- 基类记账：`click_text` / `click_rel` / `tap_real` 每次裸点都记「未确认点击」；
  带判据的入口（`click_text_checked` / `click_rel_checked` / `press_until` / `press_and_confirm`）
  在 `expects()` 作用域里不算裸点。每轮结束把「未确认点击 N 次」写进账本。
- 严格模式：任务类写 `confirm_clicks = True` 之后，裸点直接抛 `UnconfirmedClick`。
  迁移一个任务就开一个，不追求一次全开。
- 门禁：`python tools/check_task_rules.py` 与基线 `tools/task_rules_baseline.json` 比较，
  任何指标变差即非零退出；修好一处就 `--write` 收紧一次。

当前欠账（2026-12-07）：sleep 90、while 31、except 97、`except: pass` 7、`while True` 11。
这些数字只允许降。剩下的 while 大多是有 deadline / stop_requested 的分支动作型循环，
真正的欠账是「分支动作型循环里没有总预算」与「except 只记日志不重抛」。

## 11. 本轮新增原语（2026-12-07 第五轮）

以下四个原语照搬 YES-BD2 的同名设计与签名，业务脚本**不许再自己写一遍**。

### 11.1 `wheel_client_real(relative_point, notches, interval=0.12, after_sleep=0.0, name=None)`

物理滚轮。业务只描述「在哪个点、滚几格」，每格之间的间隔由原语给。
对应 BD2 `BaseBD2Task.wheel_client_real`。内部做：`clear_pressed()` → 光标移到相对点 → 0.08 s 落点停 → 逐格
`mouse.scroll(0, ±1)` + `sleep(interval)` → `sleep(after_sleep)` → finally 复位光标。返回 True/False。

```python
if not self.wheel_client_real((0.46, 0.58), clicks, interval=0.02, after_sleep=0.12):
    self.log_warning('滚轮没发出去，下一轮改用其它手段')
```

### 11.2 `wheel_post_real(relative_point, notches, interval=0.12, after_sleep=0.0, name=None)`

后台滚轮（PostMessage WM_MOUSEWHEEL，每 3 格一次）。窗口失焦时优先用它，避免把鼠标抢过来。

### 11.3 `drag_client(start, end, duration=0.7, after_sleep=0.0, name=None)`

拖一行。参数是相对坐标（0–1），内部转客户区像素走 `drag_real_line`。
**不许在卡片文字上起手**（S19 / S27：会被识别成点卡片，或者被并成拖动）。

### 11.4 `wait_value(read, time_out=None, poll=None, label='')`

读到真值就返回它，超时返回 None；`TaskDisabledException` 穿透，其它异常按「没读到」继续等。
`wait_for` 只回答「有没有」，`wait_value` 回答「是什么」——需要拿到读数时用它，不要再手写 `while` 轮询。

```python
node = self.wait_value(self.read_stage_node, time_out=6.0, poll=0.4, label='轨道节点')
if not node:
    raise CannotFindException('轨道节点一直没刷出来')
```

### 11.5 类属性：接管与重试

所有任务默认 `takeover = True`（玩家一动鼠标/键盘即停本轮，BD2 默认行为）；
领奖类幂等任务（Mail / Pass / Chaku / Journey）`failure_retry = 1`，失败自动重跑一次。
战斗类**不要**开 `failure_retry`（重跑会再消耗一次次数）。

### 11.6 轮询节流：`WAIT_POLL = 0.2`

`BaseEtheriaTask` 重写了框架的 `wait_until`：条件每评估一次补一拍（默认 0.2 秒，可用 `poll=` 覆盖）。
框架原实现是 `while not exit_event: pre_action(); next_frame(); condition()`，中间没有 sleep——
条件里读的又多是 0.25 秒的 OCR 缓存，于是每秒空转十几次，CPU 与风扇就是这么来的。
需要更密的轮询（例如等一个 0.1 秒就消失的弹窗）时显式传 `poll=0.05`，不要改全局常量。

### 11.7 连点类动作的承担方

`click_until_changed` 已删除（零调用）。需要「点一下看一次、直到画面变」时用 `press_until`
（多看 → 关弹窗 → 补按），或 `click_text_checked`（内含 press_until 补救）。
不要另写 `for _ in range(N): click(); sleep()`。

### 11.8 账本自动清理

`run_history` 是 jsonl 追加，没人清理会一直长。`_log_run` 每 50 轮调一次 `run_history.clean()`，
删掉 30 天前的行；清理失败只 `log_debug`，不影响记账与任务。不要另写定时清理。

### 11.9 哪些「点击后没包 expects」是允许的

`expects` 的唯一作用是**豁免未确认点击记账**，不是判据本身。以下两种形态允许保留：

1. **点击后紧跟判据**：`self.tap_real(...)` 下一行就是 `if self.wait_xxx():` / `if self.has_text(...):`。
   PigTask 领券、砸金猪都是这种形态，改成 `press_and_confirm` 只会把「一次读」变成「轮询里反复读」。
2. **点击本身就是降级尝试**：例如 `_enter_foreground` 里试前台，失败还有后备路径。

不允许的形态是「点完 `sleep(1)` 就当成了」——扫描器会把它记为未确认点击，账本里能看到次数。

### 11.10 `confirm_clicks` 严格模式

`confirm_clicks = True` 会让未确认点击直接抛 `UnconfirmedClick`。**只给新任务开**，存量任务不要开：
它们大量使用「点击 + 下一行判据」，强开会在第一次点击就中断，属于为了指标破坏功能。
新任务写完后先开一天，账本里 `未确认点击` 为 0 再交付。

## 10. 变更记录

- 2026-12-07：首版；基于 13 个任务脚本全量检查（PigTask 三处、7 处停止穿透、ScrollProbeTask 跨轮）；
  扫描器 `tools/scan_task_hazards.py`、`tools/scan_task_hazards_deep.py` 同日落地。
