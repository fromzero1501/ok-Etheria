"""活动主线（奋战之志）：活动 → 异界奇遇记 → 奋战之志 → 逐关推进 → 回主城。

链路来自 2026-12-06 18:13 的界面采样（会话 20261206_181302，218 帧 + 31 次点击，离线逐帧对齐）；
入口段由用户 2026-12-06 口述补齐（那次采样是从活动页开始录的，主城到活动页没录进来）：
  主城左列「活动」→ 活动页左列「异界奇遇记」→ 异界奇遇记主页「奋战之志」
  → 奋战之志主页底部轨道：当前可打的关卡永远在**中间**那一格（ACT-05 / BTL-04 …）
  → 点中间关卡节点 → 剧情关：右上「跳过」→「获得物品」→「点击空白处继续」
                    → 战斗关：右侧详情「前往挑战」→ 配队页「战斗」→（源器未装载确认）
                    → 战斗 → 结算页（等完整态）→ 连点空白回主页
  → 再读中间节点，直到没有可打关卡。

用户口径（2026-12-06）：
  - 「点完关卡节点后，1 秒没出就再点」——关卡节点点击被吞是常态（采样里 ACT-04 点了两次才进），
    所以点完先等 STAGE_CLICK_WAIT=1 秒读屏，还在主页就再点同一处，最多 STAGE_CLICK_TRIES 次。
  - 选活动关卡与战斗结算页都要**先等加载**：结算页要等到完整态（「战斗统计」+「通关时长」），
    入场动画阶段只有「异常排除」大字，那时等级/掉落/BattleID 都还没出，点了没反应
    （采样 18:13:37.6 入场 → 18:13:38.6 才完整 → 18:13:38.9 才开始点得走）。
  - 结算页连点空白不设次数/时长上限：点一次 → 等约 1 秒 → 读屏确认是否已回主页，
    只有用户点停止才退出（沿用项目既有口径，stalls 里那条 12 秒超时的旧写法已废弃）。
  - 可打关卡在中间那一片：不跟用户红框严格一致，只要比单张关卡卡大一点、能圈住中间那格即可
    （TRACK_AREA；左右两侧的 #BTL-0x 已完成/未开放节点因此被排除）。

判据取舍：
  - 主页用「奋战之志」标题 +「通关奖励」两块，且都限在左侧信息区，避免和异界奇遇记 hub 上
    那颗同名「奋战之志」按钮（位置更靠中上）混判。
  - hub 用「超级对对碰」或 hub 区的「奋战之志」按钮识别。
  - 关卡节点用正则 ACT/BTL + 数字，在 TRACK_AREA 内取最靠中心的一个（多个命中时）。
  - 战斗界面用「波次」（配队页/结算页都没有这两个字），不用「自动」——配队页也有。
"""

import re
import time

from ok import CannotFindException

from src.tasks.BaseEtheriaTask import BaseEtheriaTask, contains, exact
from src.tasks.EtheriaOneTimeTask import EtheriaOneTimeTask

CONF_MAX_STAGE = '最多打几关'
CONF_SKIP_STORY = '自动跳过剧情'
CONF_BACK_MAIN = '结束后回主城'
CONF_RESULT_GAP = '结算页连点间隔'

TASK_NAME = '活动主线（奋战之志）'

# ---------------- 坐标（0–1 相对值，按 2026-12-06 18:13 采样帧量取） ----------------

# 主城左列「活动」图标（沿用异界纪行/异界邂逅的实测值）
MAIN_ACTIVITY_AREA = (0.02, 0.10, 0.16, 0.28)
MAIN_ACTIVITY_POINT = (0.087, 0.178)
# 活动页左列活动卡（「异界奇遇记」在第二项）
ACTIVITY_LIST_AREA = (0.05, 0.10, 0.24, 0.95)
# 异界奇遇记主页：中排「奋战之志」按钮（文字实测中心 0.348,0.435；图标在文字左侧）
HUB_BATTLE_AREA = (0.24, 0.38, 0.47, 0.50)
HUB_BATTLE_POINT = (0.348, 0.435)
# 奋战之志主页：左侧信息区（「奋战之志」标题 0.10–0.20,0.47–0.50；「通关奖励」0.10–0.21,0.545）
HOME_INFO_AREA = (0.06, 0.46, 0.42, 0.62)
# 底部关卡轨道的中段：ACT-05 实测文字中心 0.433,0.858；左右两侧节点在此区域外
TRACK_AREA = (0.32, 0.77, 0.60, 0.94)
# 剧情页右上「跳过」（实测命中点 0.933,0.050 / 0.915,0.058）
SKIP_AREA = (0.85, 0.02, 1.0, 0.10)
SKIP_POINT = (0.933, 0.050)
# 关卡详情面板右下「前往挑战」
CHALLENGE_AREA = (0.80, 0.71, 0.97, 0.83)
CHALLENGE_POINT = (0.864, 0.767)
# 配队页右下「战斗」（红框按钮文字实测 0.885,0.859）
FIGHT_AREA = (0.84, 0.80, 0.99, 0.91)
FIGHT_POINT = (0.885, 0.859)
# 结算页空白落点：轮换用，全是采样里实测点得走的空白处
RESULT_BLANKS = ((0.571, 0.762), (0.528, 0.758), (0.649, 0.775))
# 「点击空白处继续」行兜底落点
POPUP_TIP = (0.50, 0.855)
# 各页左上返回箭头
BACK_BTN = (0.072, 0.055)

# ---------------- 文案 ----------------

ACTIVITY_CARD = '异界奇遇记'
HUB_ANCHOR = '超级对对碰'
BATTLE_ENTRY = '奋战之志'
HOME_ANCHOR = '通关奖励'
STAGE_PATTERN = re.compile(r'(ACT|BTL)\s*[-—–_]?\s*(\d+)')
SKIP_TEXT = '跳过'
POPUP_ANCHOR = '获得物品'
POPUP_CONTINUE = '点击空白处继续'
DETAIL_ANCHOR = '前往挑战'
PREP_ANCHOR = '可上阵人数'
FIGHT_TEXT = '战斗'
RESULT_MAIN = '战斗统计'
RESULT_SUB = '通关时长'
BATTLE_TEXTS = ('波次',)
LOADING_TEXTS = ('SCRIPTS', 'LOADING')

# ---------------- 等待参数 ----------------

STAGE_CLICK_WAIT = 1.0        # 用户口径：点完关卡节点先等 1 秒
STAGE_CLICK_TRIES = 3
STAGE_ENTER_WAIT = 1.0        # 1 秒后再读一次屏，还在主页就重试（用户口径）
HOME_WAIT = 15.0
STORY_WAIT = 10.0
POPUP_WAIT = 12.0
BATTLE_START_WAIT = 30.0
BATTLE_TRIES = 2
RESULT_WAIT = 90.0            # 结算页从入场动画等到完整态
STAGE_CYCLE_TIMEOUT = 300.0   # 一关从点进到回主页的宽限（防挂死；停止键随时可出）
POLL = 0.6


class ActivityMainTask(EtheriaOneTimeTask, BaseEtheriaTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = TASK_NAME
        self.description = '活动 → 异界奇遇记 → 奋战之志：逐关推进（剧情跳过 / 战斗打完），打到没有可打关卡为止'
        self.default_config.update({
            CONF_MAX_STAGE: 0,
            CONF_SKIP_STORY: True,
            CONF_BACK_MAIN: True,
            CONF_RESULT_GAP: 1,
        })
        self.config_type.update({
            CONF_MAX_STAGE: {'min': 0, 'max': 200},
            CONF_RESULT_GAP: {'min': 1, 'max': 5},
        })
        self.config_description.update({
            CONF_MAX_STAGE: '本轮回合最多推进几关；0 = 打到没有可打关卡为止',
            CONF_SKIP_STORY: '剧情关直接点右上「跳过」；关掉则等剧情自己播完',
            CONF_RESULT_GAP: '结算页每次点空白后等多久再读屏（秒）',
            CONF_BACK_MAIN: '打完点返回退回主城；关掉则停在奋战之志主页',
        })

    # ---------------- 入口 ----------------

    def run(self, *args, **kwargs):
        super().run(*args, **kwargs)
        try:
            self.do_run()
        except CannotFindException as error:
            self.record_failure(error)
            self.log_error('活动主线任务中断', error)
        except Exception as error:
            self.record_failure(error)
            self.log_error('活动主线任务异常结束', error)

    def do_run(self):
        cap = int(self.config.get(CONF_MAX_STAGE, 0) or 0)
        self.log_info(f'开始：最多打 {cap} 关（0=不限）'
                      + ('，剧情自动跳过' if self.config.get(CONF_SKIP_STORY, True) else '，剧情不跳过'))
        self.go_to_main()
        self.open_battle_home()
        done = self.run_stages(cap)
        self.log_info(f'本次推进 {done} 关')
        if self.config.get(CONF_BACK_MAIN, True):
            self.exit_to_main()
        self.log_info(f'{TASK_NAME}任务结束')

    # ---------------- 读屏小工具 ----------------

    def _rel_center(self, box):
        width = float(getattr(self, 'width', 0) or 0) or 1.0
        height = float(getattr(self, 'height', 0) or 0) or 1.0
        cx = (float(getattr(box, 'x', 0) or 0) + float(getattr(box, 'width', 0) or 0) / 2.0) / width
        cy = (float(getattr(box, 'y', 0) or 0) + float(getattr(box, 'height', 0) or 0) / 2.0) / height
        return cx, cy

    def _box_in(self, pattern, area):
        """在一次读屏里按框中心落在 area 里找文本（走 OCR 缓存，不重新裁像素）。"""
        boxes = self._screen_boxes()
        x1, y1, x2, y2 = area
        for box in boxes:
            if not pattern.search(getattr(box, 'name', '') or ''):
                continue
            cx, cy = self._rel_center(box)
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                return box
        return None

    def _wait(self, check, time_out, tag, poll=POLL):
        """出现即走；等到头就返回 False。期间可被停止键打断，并周期打日志。"""
        start = time.time()
        deadline = start + time_out
        last_log = start
        while True:
            if self.stop_requested():
                self.log_info(f'等「{tag}」时收到停止，退出等待')
                return False
            if check():
                return True
            now = time.time()
            if now >= deadline:
                return False
            if now - last_log >= 10.0:
                self.log_info(f'等「{tag}」中…… 已等 {now - start:.0f}/{time_out:g} 秒')
                last_log = now
            self.sleep(poll)

    # ---------------- 认页 ----------------

    def on_story_page(self):
        """剧情/对白页：右上角「跳过」+「自动」成对出现。"""
        return self._box_in(exact(SKIP_TEXT), SKIP_AREA) is not None \
            or self.has_text(contains(SKIP_TEXT), SKIP_AREA)

    def on_detail_panel(self):
        """关卡详情面板：「前往挑战」。"""
        return self.has_text(contains(DETAIL_ANCHOR), CHALLENGE_AREA) or self.has_text(contains(DETAIL_ANCHOR))

    def on_prep_page(self):
        """配队/战斗准备页：「可上阵人数」。"""
        return self.has_text(contains(PREP_ANCHOR))

    def on_battle_ui(self):
        """打斗中：左上「波次 1/1」（配队页与结算页都没有）。"""
        return self.has_any(BATTLE_TEXTS)

    def on_result_page(self):
        """结算页（含入场动画态）。"""
        return self.has_text(contains(RESULT_MAIN)) or self.has_text(contains(RESULT_SUB))

    def on_result_ready(self):
        """结算页完整态：等级/掉落/BattleID 都出来了，这时点才走得掉。"""
        return self.has_text(contains(RESULT_MAIN)) and self.has_text(contains(RESULT_SUB))

    def on_loading(self):
        return self.has_any(LOADING_TEXTS)

    def on_hub(self):
        """异界奇遇记主页：中排「奋战之志」按钮 / 右下「超级对对碰」。"""
        if self._box_in(contains(BATTLE_ENTRY), HUB_BATTLE_AREA) is not None:
            return True
        return self.has_text(contains(HUB_ANCHOR))

    def on_battle_home(self):
        """奋战之志主页：左侧信息区有「通关奖励」（或「奋战之志」标题），且不在剧情/详情/配队/结算页。"""
        if self.on_result_page() or self.on_detail_panel() or self.on_story_page() or self.on_prep_page():
            return False
        if self.has_text(contains(HOME_ANCHOR), HOME_INFO_AREA):
            return True
        return self._box_in(contains(BATTLE_ENTRY), HOME_INFO_AREA) is not None

    # ---------------- 走到奋战之志主页 ----------------

    def open_battle_home(self):
        if self.on_battle_home():
            self.log_info('已经在奋战之志主页')
            return True
        if self.on_hub():
            return self.enter_from_hub()
        if not self.has_text(contains(ACTIVITY_CARD), ACTIVITY_LIST_AREA):
            if not self.is_main():
                self.go_to_main()
            box = self._box_in(exact('活动'), MAIN_ACTIVITY_AREA)
            if box is not None:
                self.click(box, after_sleep=1.2, name='主城活动')
            else:
                self.log_info('主城左列没读到「活动」，用兜底坐标点入口')
                self.click_rel(*MAIN_ACTIVITY_POINT, after_sleep=1.2, name='主城活动(坐标)')
            if not self._wait(lambda: self.has_text(contains(ACTIVITY_CARD), ACTIVITY_LIST_AREA),
                              HOME_WAIT, '活动页'):
                self.dump_texts('没进活动页，当前屏幕文本')
                raise CannotFindException('点「活动」后没看到活动列表')

        for attempt in range(1, STAGE_CLICK_TRIES + 1):
            box = self._box_in(contains(ACTIVITY_CARD), ACTIVITY_LIST_AREA)
            if box is None:
                self.dump_texts('活动列表没读到「异界奇遇记」，当前屏幕文本')
                raise CannotFindException('活动列表没找到「异界奇遇记」卡（可能被滚动走了）')
            name = '异界奇遇记' if attempt == 1 else f'异界奇遇记(第{attempt}次)'
            self.click(box, after_sleep=1.5, name=name)
            if self._wait(self.on_hub, HOME_WAIT, '异界奇遇记主页'):
                break
        else:
            self.dump_texts('没进异界奇遇记，当前屏幕文本')
            raise CannotFindException('点「异界奇遇记」后没进主页')
        return self.enter_from_hub()

    def enter_from_hub(self):
        for attempt in range(1, STAGE_CLICK_TRIES + 1):
            box = self._box_in(contains(BATTLE_ENTRY), HUB_BATTLE_AREA)
            if box is not None:
                name = '奋战之志' if attempt == 1 else f'奋战之志(第{attempt}次)'
                self.click(box, after_sleep=1.5, name=name)
            else:
                self.log_info('hub 上没读到「奋战之志」文字框，用兜底坐标点入口')
                self.click_rel(*HUB_BATTLE_POINT, after_sleep=1.5, name=f'奋战之志(坐标,第{attempt}次)')
            if self._wait(self.on_battle_home, HOME_WAIT, '奋战之志主页'):
                return True
        self.dump_texts('点「奋战之志」后没进主页，当前屏幕文本')
        raise CannotFindException('点「奋战之志」后没进奋战之志主页')

    # ---------------- 读中间关卡 ----------------

    def stage_label(self, box):
        match = STAGE_PATTERN.search(getattr(box, 'name', '') or '')
        if not match:
            return '?'
        return f'{match.group(1)}-{int(match.group(2)):02d}'

    def read_stage_node(self):
        """中间轨道上当前可打的关卡节点：多个命中时取最靠区域中心的那个。"""
        boxes = self._screen_boxes()
        x1, y1, x2, y2 = TRACK_AREA
        mid = (x1 + x2) / 2.0
        best = None
        for box in boxes:
            if not STAGE_PATTERN.search(getattr(box, 'name', '') or ''):
                continue
            cx, cy = self._rel_center(box)
            if not (x1 <= cx <= x2 and y1 <= cy <= y2):
                continue
            distance = abs(cx - mid)
            if best is None or distance < best[0]:
                best = (distance, box)
        return best[1] if best else None

    # ---------------- 主循环 ----------------

    def run_stages(self, cap):
        done = 0
        tried = set()
        while True:
            if self.stop_requested():
                self.log_info('收到停止，结束推进')
                break
            if cap and done >= cap:
                self.log_info(f'已打满配置上限 {cap} 关，结束推进')
                break
            if not self.on_battle_home():
                if not self._wait(self.on_battle_home, HOME_WAIT, '奋战之志主页'):
                    self.dump_texts('没回到奋战之志主页，当前屏幕文本')
                    raise CannotFindException('打完/加载完没回到「奋战之志」主页')
            box = self.read_stage_node()
            if box is None:
                self.log_info('中间轨道上没有可打的 ACT/BTL 关卡：活动主线这一轮打完了')
                break
            label = self.stage_label(box)
            if label in tried:
                self.log_warning(f'{label} 已打过一轮却仍停在中间：关卡没推进（可能体力不够/未解锁），结束避免空转')
                break
            tried.add(label)
            self.log_info(f'打第 {done + 1} 关：{label}')
            if not self.enter_stage(box, label):
                self.log_warning(f'点 {label} 三次都没进关，结束避免空转')
                break
            if not self.handle_stage(label):
                break
            done += 1
        return done

    def enter_stage(self, box, label):
        """点关卡节点：点完等 1 秒，还在主页就再点（用户口径）。"""
        px, py = self._rel_center(box)
        for attempt in range(1, STAGE_CLICK_TRIES + 1):
            name = f'关卡 {label}' if attempt == 1 else f'关卡 {label}(第{attempt}次)'
            self.click_rel(px, py, after_sleep=STAGE_CLICK_WAIT, name=name)
            if self._wait(lambda: not self.on_battle_home(), STAGE_ENTER_WAIT, f'{label} 进关'):
                if attempt > 1:
                    self.log_info(f'{label} 点了 {attempt} 次才进关：前一次点下去界面还没就绪（不是坐标问题）')
                return True
        self.dump_texts(f'点关卡 {label} 没反应，当前屏幕文本')
        return False

    def handle_stage(self, label):
        """进关后的分支：剧情跳过 / 详情→战斗 / 直接配队 / 演出等待，直到回到主页。"""
        deadline = time.time() + STAGE_CYCLE_TIMEOUT
        last_log = time.time()
        while time.time() < deadline:
            if self.stop_requested():
                self.log_info('收到停止，放弃本关')
                return False
            if self.on_battle_home():
                self.log_info(f'{label} 这一关走完，回到主页')
                return True
            if self.on_result_page():
                # 结算页先等完整态（等级/掉落/BattleID 都出来）再连点，入场动画阶段点不动
                if not self._wait(self.on_result_ready, RESULT_WAIT, f'{label} 结算页完整'):
                    self.log_warning(f'{label} 结算页一直停在入场态，仍按连点处理')
                if not self.finish_battle(label):
                    return False
                continue
            if self.on_story_page():
                self.skip_story(label)
                continue
            if self.on_detail_panel():
                self.click_challenge(label)
                continue
            if self.on_prep_page():
                self.fight_battle(label)
                continue
            if self.on_battle_ui():
                self.sleep(1.0)          # 打斗中，不点
                continue
            now = time.time()
            if now - last_log >= 10.0:
                self.log_info(f'{label} 等待中（加载/演出），已等 {now - (deadline - STAGE_CYCLE_TIMEOUT):.0f} 秒')
                last_log = now
            self.sleep(POLL)             # 加载或纯演出，等它自己走
        self.dump_texts(f'{label} 超时没走完，当前屏幕文本')
        self.log_warning(f'{label} 一关等了 {STAGE_CYCLE_TIMEOUT:g} 秒还没回主页，放弃本关')
        return False

    # ---------------- 剧情 ----------------

    def skip_story(self, label):
        if not self.config.get(CONF_SKIP_STORY, True):
            self.log_info(f'{label} 是剧情段，按配置不跳过：等它自己播完')
            self._wait(lambda: not self.on_story_page(), STAGE_CYCLE_TIMEOUT, f'{label} 剧情播完')
            return True
        for attempt in range(1, STAGE_CLICK_TRIES + 1):
            box = self._box_in(contains(SKIP_TEXT), SKIP_AREA)
            if box is not None:
                name = '跳过剧情' if attempt == 1 else f'跳过剧情(第{attempt}次)'
                self.click(box, after_sleep=1.0, name=name)
            else:
                self.log_info('剧情页没读到「跳过」文字框，用兜底坐标点')
                self.click_rel(*SKIP_POINT, after_sleep=1.0, name=f'跳过剧情(坐标,第{attempt}次)')
            if self._wait(lambda: not self.on_story_page(), STORY_WAIT, f'{label} 剧情结束'):
                return self.close_reward_popup(label)
            self.log_info(f'{label} 点了「跳过」后剧情页还在，再点一次')
        self.dump_texts(f'{label} 剧情跳不掉，当前屏幕文本')
        self.log_warning(f'{label} 连点 {STAGE_CLICK_TRIES} 次「跳过」剧情页仍在，继续往下走')
        return False

    # ---------------- 弹窗 ----------------

    def popup_open(self):
        return (self.has_text(contains(POPUP_ANCHOR))
                or self.has_text(contains(POPUP_CONTINUE)))

    def close_reward_popup(self, label):
        """「获得物品 / 点击空白处继续」：等到就点掉，最多三轮。"""
        if not self._wait(self.popup_open, POPUP_WAIT, f'{label} 奖励弹窗'):
            self.log_info(f'{label} 没出现「获得物品」弹窗，继续')
            return False
        for _ in range(3):
            if not self.popup_open():
                return True
            box = self._box_in(contains(POPUP_CONTINUE), (0.0, 0.0, 1.0, 1.0))
            if box is not None:
                self.click(box, after_sleep=0.8, name='点击空白处继续')
            else:
                self.click_rel(*POPUP_TIP, after_sleep=0.8, name='关奖励弹窗(坐标)')
            self.invalidate_ocr()
            self.sleep(0.3)
        still = self.popup_open()
        if still:
            self.log_warning(f'{label} 奖励弹窗没关掉，继续往下走')
        return not still

    # ---------------- 战斗 ----------------

    def click_challenge(self, label):
        box = self._box_in(contains(DETAIL_ANCHOR), CHALLENGE_AREA)
        if box is None:
            box = self._box_in(contains(DETAIL_ANCHOR), (0.0, 0.0, 1.0, 1.0))
        if box is not None:
            self.click(box, after_sleep=1.5, name=f'{label} 前往挑战')
        else:
            self.log_info('详情面板没读到「前往挑战」文字框，用兜底坐标点')
            self.click_rel(*CHALLENGE_POINT, after_sleep=1.5, name=f'{label} 前往挑战(坐标)')

    def fight_battle(self, label):
        clicked = False
        for attempt in range(1, BATTLE_TRIES + 1):
            if not self.on_prep_page():
                break
            box = self._box_in(exact(FIGHT_TEXT), FIGHT_AREA)
            name = f'{label} 战斗' if attempt == 1 else f'{label} 战斗(第{attempt}次)'
            if box is not None:
                self.click(box, after_sleep=1.0, name=name)
            else:
                self.log_info('配队页没读到「战斗」文字框，用兜底坐标点')
                self.click_rel(*FIGHT_POINT, after_sleep=1.0, name=f'{name}(坐标)')
            clicked = True
            if self.wait_battle_start(BATTLE_TEXTS, time_out=BATTLE_START_WAIT):
                self.log_info(f'{label} 战斗已开始')
                break
            self.log_warning(f'{label} 点「战斗」后 {BATTLE_START_WAIT:g} 秒没进战斗界面')
        if not clicked:
            self.log_warning(f'{label} 没在配队页（可能已在战斗中或加载中），直接等结算')
        if not self._wait(self.on_result_page, RESULT_WAIT, f'{label} 结算页'):
            self.dump_texts(f'{label} 没等到结算页，当前屏幕文本')
            raise CannotFindException(f'{label} 打完后没出现结算页')
        if not self._wait(self.on_result_ready, RESULT_WAIT, f'{label} 结算页完整'):
            self.dump_texts(f'{label} 结算页一直是入场态，当前屏幕文本')
            self.log_warning(f'{label} 结算页没等到「战斗统计/通关时长」，仍按连点处理')
        return True

    def finish_battle(self, label):
        """结算页连点空白回主页：无次数/时长上限，只由读屏确认或停止键退出。"""
        gap = float(self.config.get(CONF_RESULT_GAP, 1.0) or 1.0)
        clicks = 0
        while True:
            if self.stop_requested():
                self.log_info(f'收到停止，退出结算页（已点 {clicks} 次）')
                return False
            if self.on_battle_home():
                self.log_info(f'{label} 结算页点空白 {clicks} 次后回到主页')
                return True
            point = RESULT_BLANKS[clicks % len(RESULT_BLANKS)]
            self.click_rel(point[0], point[1], after_sleep=gap, name=f'结算空白(第{clicks + 1}次)')
            clicks += 1
            if clicks % 10 == 0:
                self.log_info(f'结算页已连点 {clicks} 次还没回主页：继续点（点一次→等 {gap:g} 秒→读屏）')

    # ---------------- 收尾 ----------------

    def exit_to_main(self):
        for _ in range(5):
            if self.is_main():
                return True
            self.click_rel(*BACK_BTN, after_sleep=1.4, name='返回')
            self.sleep(0.4)
        if not self.is_main():
            self.log_info('点返回没回到主城，改用 go_to_main 兜底')
            return self.go_to_main()
        return True
