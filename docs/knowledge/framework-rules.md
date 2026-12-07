# 框架开发规范（ok-Etheria）

> 效力：与 `AGENTS.md` 的三条硬规则同级。新任务、改任务、新增原语都按本文走；
> 本文件的判据来自 `BaseEtheriaTask` 与 `src/utils/*` 的实际实现，不是设想。

## 1. 分层与依赖方向

```
ui  →  tasks  →  utils  →  compat
```

- `src/utils/` 与 `src/compat/` **不许** import `src/tasks`、`src/ui`；
  `src/tasks/` **不许** import `src/ui`。`tests/test_layering.py` 用 ast 守住这条线。
- 横切能力只许落在两层：跨任务的判定/等待/存档 → `src/utils/`；外壳与生命周期 → `BaseEtheriaTask`。
- 业务任务里不写「通用」逻辑。业务只回答三个问题：这一页长什么样、这一下该点哪、什么算完成。

## 2. 任务外壳：零改动继承

`BaseEtheriaTask.__init_subclass__` 会把每个子类的 `run` 换进 `_guarded_run`：

1. `run_scope` 开现场记录（`screenshots/problem_report/`）
2. `current_step()` 记「当前阶段」，卡住时一并落盘
3. 首次进游戏时若 `_game_connected()` 为假 → 直接失败并说明「游戏没启动」
4. `start_from_home` 为真 → 先回主城
5. `frozen_retry` 为真且画面冻结 → 退回主城再来一轮（默认 3 轮）
6. `failure_retry` 为真 / 为 N → 业务失败也重跑，计数到上限为止
7. 任何失败 → `problem_report` 存现场 + `failure_reason` 写 60 字内原因 + `recover_home` 退回安全页
8. `run_history` 记一行（任务/开始时间/耗时/结果/原因/阶段）

因此**业务任务不需要**：自己捕获异常、自己截图存档、自己回主页、自己写「今天已完成」。

类属性（写在任务类第一行）：

| 属性 | 含义 | 默认 |
| --- | --- | --- |
| `start_from_home` | 开跑前先回主城（会点返回、按热键） | `False` |
| `recover_home_on_failure` | 失败后退到安全页 | `True` |
| `frozen_retry` | 画面冻结时允许退回重来 | `False` |
| `failure_retry` | 业务失败重跑次数（`True` = 1） | `0` |
| `takeover` | 玩家接管就中止本任务 | `False` |
| `stage_name` | 日志/现场里的任务名 | 取类名 |

## 3. 任务骨架（照抄）

```python
from src.tasks.BaseEtheriaTask import BaseEtheriaTask, contains, exact


class XxxTask(BaseEtheriaTask):
    """一句话：这一趟做完什么。"""

    start_from_home = True          # 开跑前回主城
    frozen_retry = True             # 加载慢/卡帧允许重来

    ENTRY_AREA = (0.30, 0.20, 0.75, 0.45)     # 判据区域：采样 ∪ 真机
    ENTRY = '进入'

    def run(self):
        # 外壳已经把 run 包住（异常、存档、退回主城都由它做），这里不要 try/except 兜底。
        # 只写一个 run 也完全可以；拆出 do_run 只是为了把「入口」和「一趟」分开。
        self.do_run()

    def do_run(self):
        self.stage('进页面')
        self.click_text(contains(self.ENTRY), self.ENTRY_AREA, name='进入')
        self.wait_screen(('已选择',), time_out=10)

        self.stage('领奖')
        if self.has_text(exact('今日已领取')):
            self.done_already('今天已经领过')     # 收工，不报失败
            return

        self.confirm_popup(('确定',), '领取确认')
        if not self.has_text(exact('领取')):
            self.fail('奖励入口不见了')           # 写明原因，外壳负责存档与撤退
```

## 4. 六类机器与用法

### 4.1 等（时间预算）

| 场景 | 用它 |
| --- | --- |
| 等某个文案/页面出现 | `wait_screen(texts, time_out=15, area=None)` |
| 等任意条件成立 | `wait_until(fn, time_out=..)`（框架原语，无节流，别用它等长过程） |
| 等一个「应该会发生」的推进 | `wait_for(check, time_out, poll)`（至少看一次） |
| 点完某区域该变 | `click_until_changed(name, click, area, attempts=2, wait=3.0)` |

`wait_screen` 内部是 `wait_limits.ProgressWait`：画面 10 秒没变就判卡住、读到「加载中」就重开 45 秒预算、
遇到已知弹窗自己关（最多 3 次）。**不要**再在外面套一层 `while`。

### 4.2 读（模糊识别）

- `find_text(pattern, area=None, reread=True)`：窄框读空会自动外扩 + 2×/3× 放大重读，命中率不够时**别**
  去改区域重写逻辑。
- 一次读屏多判据：`names_in(area)` / `has_any(texts, area)`，别一个文案跑一遍 OCR。
- 判据没命中会记一条「差一点对上」（`near_miss`），用来改区域，**不用来放宽判定**。
- 区域纪律：取「采样区域 ∪ 真机区域」，只放宽不放低阈值（S53）；判据区域切到字边就整块外扩（S16）。

### 4.3 点（确认与共识）

| 动作 | 用它 | 注意 |
| --- | --- | --- |
| 点文本 | `click_text` | 超时前会 `look_again` 多看 2 秒 |
| 点完要看到结果 | `click_text_checked` | 最后一轮走 `press_until` 补救 |
| 点居中确认框 | `click_popup_confirm` / `confirm_popup` | 补按只在文案还在时发生 |
| 点会动的东西 | `consensus_box` / `_stable_box` | 6 帧、5 帧同簇、最后 3 帧必须在簇内 |
| 会花钱/改状态的按钮 | `press_and_confirm(..., watch=False)` | 永不补按 |

`click()` 是唯一入口：自动补发抬起、`down_time` 抬到 0.05 s、点亮前留 `HUMAN_CLICK_GAP=0.4`（采样 P25）。
不要直接调 `super().click()` 或 `tap_real` 绕过它——除非该页采样明确是前台物理点击（见 S19/S27）。

### 4.4 拖（PostMessage 同通路）

`post_swipe(x1, y1, x2, y2, duration=0.6, settle_time=0.2)`：与点击同一条合成消息通路，`duration` 单位秒。
起手点不要落在卡片文字上（会被游戏判成拖动、把列表拖走，S19/S27）；必须前台物理拖时用 `drag_real_line`，
并在注释里写明为什么不能用 PostMessage。

### 4.5 收尾（失败与「今天不用做」）

| 情况 | 写法 |
| --- | --- |
| 业务条件不成立、这一趟算失败 | `self.fail('原因')` |
| 今天确实已经做完 / 无收益 | `self.done_already('说明')` |
| 需要人工介入（账号异常、活动结束） | `self.fail('原因', raise_it=True)` |

`fail()` 只留第一次原因；外壳负责截图、写 `summary.txt`/`record.json`、退主城、记 `run_history`。
禁止 `except Exception: pass`、禁止把失败 `return False` 静默吞掉——外壳拿不到原因就写不出现场。

### 4.6 回主界面

`go_to_main(time_out=45)`（弹窗 → esc 四轮）→ `recover_home(rounds=3)`（完整退路清单）。
只发一次 esc 就往下走，是 S21/S40 的成因。

## 5. 原语新增流程

1. `grep -rn "<能力名>" src tests`：已有就接过去，不加第二份。
2. 纯逻辑的判定放 `src/utils/`（可单测、不碰游戏）；外壳相关放 `BaseEtheriaTask`，且只增不改既有方法体。
3. 加一条单测（`tests/`），并把「未接 → 报错」的守卫写进测试，避免只存在不生效。
4. 改完 `compileall src tests` + `python -m unittest discover -s tests`，再在 `refactor-yesbd2-matrix.md` 里改判定。

## 6. 反例（本项目踩过的）

| 现象 | 根因 | 编号 |
| --- | --- | --- |
| 点了像把卡片滑了一下 | 合成点击 UP 丢失 + 点在卡片文字上 | S4 / S19 / S27 |
| 浮层点偏 258 px | 读到入场动画中间帧 | S46 |
| 判据一直被「主线」点亮 | 判据区域混进聊天滚动区 | S12 / S18 |
| 弹窗没消失就继续点 | 点完不确认 | S8 / S44 |
| 灰按钮点到死循环 | 次数为 0 仍循环点 | S49 |
| 等 300 秒什么也没发生 | 只认一个页面、无第三出口 | S30 / S50 |
| 缓存帧当新帧 | 用 `self.frame` 判状态 | S54 |

## 7. 提交前自查（12 条）

1. 任务没有自己的 `while` 等画面；等待都走了 `wait_screen` / `wait_for`。
2. 每个「识别 → 点击」之间有人速间隔，且注释写明采样来源。
3. 会动的控件走共识，不是单帧坐标。
4. 点了之后有判据，不是固定 `sleep`。
5. 判据区域是「采样 ∪ 真机」，没有为了通过而改文案或降阈值。
6. 所有失败都带原因（`fail`），没有静默吞异常。
7. 「今天已做」走 `done_already`，不算失败。
8. 拖拽起手点不在文字上。
9. 花钱/改状态的动作 `watch=False` / `harmless=False`。
10. 新增能力只有一份实现，且在真实调用路径上。
11. 停住/点错的事故已写 `docs/knowledge/stalls.md`（当轮）。
12. `compileall` + `unittest` 通过；真机未验的写明「已修待验」。
