"""虚烬探索（普通）：自动挑战扫层 → 前往挑战打当前层 → 开宝箱 → 退出关卡。

采样依据：``screenshots/samples/20261206_234912``（2026-12-06 23:49:13–23:51:51）。
那一份采样里 26 次点击的有效间隔 **P25 = 0.579 s**、按压中位 0.11 s，所以「识别到 → 点击」
之间一律等 :data:`CLICK_GAP`；走路 / 开箱 / 开战 / 开功能面板都走**真实键盘**（采样就是真键盘）。

流程与实测坐标（相对客户区，采样 1412×794）::

    主城「挑战」(0.807,0.924) → 页签「试炼挑战」(0.822,0.134) → 卡片「虚烬探索」(0.606,0.421)
    → 「自动挑战」(0.818,0.758) → 弹窗「确定」(0.626,0.612) → 扫层约 10 s
    → 「获得物品」点空白 (0.602,0.836) → 「前往挑战」(0.797,0.756) → 关卡加载
    → 长按 W 走到「卡牌选择」→ 点三张卡 (0.224,0.489)/(0.431,0.514)/(0.594,0.508)
    → 「进入战斗」(0.758,0.816) → 配队页「预设」(0.943,0.733) → 第一套「使用」(0.268,0.281)
    → 配装冲突「确定」→ 按 F 开战 → 演出出「跳过」即点（采样里两次）→ 结算页连点空白
    → 回到地图再长按 W 走到「F 宝箱」→ 按 F 开箱 → 点空白关掉「获得物品」
    → Tab → 「退出关卡」(0.750,0.927) → 「确定」(0.535,0.892) → 关掉「已通关」成就弹窗

用户口径（2026-12-07）：只跑一轮；卡牌固定点前 3 张；预设固定第一套；开箱先按 F；
难度固定「普通」（另一个难度是别的脚本，本任务不碰难度下拉）。

判据的坑（本页专用，别复用别的任务的词）：
* **「自动」不能单独当战斗判据**——配队页（准备页）右上也有「X3 / 自动 / 暂停」，
  两者靠「可上阵人数」分开：准备页有，战斗页没有。
* 演出 CG 期间战斗 HUD（波次 / 自动 / 波次计数）会整块隐藏，画面只剩右上「跳过」，
  所以演出段只认「跳过」，不拿 HUD 判「还在战斗」。
* 左下任务面板里也有「宝箱」，开箱提示必须限域到画面中带，否则一路走来就误判成「到宝箱了」。
"""

import time

from ok import CannotFindException, TaskDisabledException

from src.tasks.BaseEtheriaTask import TAB_AREA, contains, exact
from src.tasks.DungeonTask import RESULT_MARKERS, TABS, DungeonTask

TAB_TRIAL = '试炼挑战'

TASK_NAME = '虚烬探索'

# ---------------- 节奏（采样标定） ----------------
CLICK_GAP = 0.58          # 采样 P25（26 次点击 / 24 个有效间隔）
CARD_GAP = 0.55           # 三张卡实测 0.553 s / 0.579 s
ENTER_GAP = 1.00          # 第三张卡到「进入战斗」实测 1.05 s
RESULT_GAP = 0.28         # 结算页连点空白：采样是成组 0.20–0.33 s，按组还原，不拉平成 CLICK_GAP
SKIP_POLL = 0.15          # 「跳过」只亮一两秒，轮询比采样里那次快
MOVE_POLL = 0.25          # 长按走路时读判据的间隔

# ---------------- 卡死出口（不是配置项） ----------------
AUTO_WAIT = 90.0          # 自动挑战扫层上限（采样扫完 41 层约 10 s）
LOAD_WAIT = 70.0          # 「前往挑战」点完到关卡可走（采样加载 + 第一次走路共 32 s）
WALK_WAIT = 15.0          # 一次长按走路上限；到不了就抬键报错，不无限走
BATTLE_WAIT = 300.0       # 一场战斗上限（含演出）
SKIP_LIMIT = 20           # 一场里最多点这么多下「跳过」，超了说明判据坏了
RESULT_TAPS = 5           # 结算页连点空白次数（采样 5 下）
POPUP_TAPS = 3

# ---------------- 区域（0–1 相对坐标） ----------------
AUTO_AREA = (0.70, 0.70, 1.00, 0.82)          # 右下「自动挑战」/「前往挑战」
ABYSS_TITLE_AREA = (0.03, 0.13, 0.34, 0.27)   # 左上「虚烬探索」大标题 + 「普通」下拉
CARD_PICK_AREA = (0.10, 0.02, 0.90, 0.30)     # 卡牌选择浮层（标题实测在 y≈0.058）
LINEUP_AREA = (0.02, 0.60, 0.45, 0.85)        # 配队页左下「可上阵人数」
PRESET_USE_AREA = (0.05, 0.15, 0.62, 0.42)    # 预设浮层左列第一套的「使用」
SKIP_AREA = (0.84, 0.01, 0.99, 0.09)          # 右上「跳过」
STAGE_TASK_AREA = (0.02, 0.20, 0.34, 0.55)    # 关卡内任务面板（实测 y≈0.31–0.42）
BOX_AREA = (0.40, 0.50, 0.78, 0.72)           # 走到宝箱旁才出现的「F 宝箱」提示（实测 y≈0.576）
PANEL_AREA = (0.55, 0.02, 1.00, 0.98)         # Tab 打开的右侧功能面板

# ---------------- 落点 ----------------
CHALLENGE_CARD = (0.606, 0.421)
AUTO_POINT = (0.818, 0.758)        # 「自动挑战」
AUTO_CONFIRM = (0.626, 0.612)      # 弹窗「确定」（区域兜底也走 OCR）
AUTO_BLANK = (0.602, 0.836)        # 扫层结束「获得物品」点空白
GO_CHALLENGE = (0.797, 0.756)      # 「前往挑战」
CARD_POINTS = ((0.224, 0.489), (0.431, 0.514), (0.594, 0.508))
ENTER_BATTLE = (0.758, 0.816)      # 「进入战斗」
PRESET_ICON = (0.9469, 0.7191)     # 配队页右下「预设」（采样原值，点了浮层会开）
PRESET_FIRST = (0.268, 0.281)      # 预设浮层第一套的「使用」
BATTLE_BTN = (0.920, 0.907)        # 右下「战斗」按钮（带 F 角标，文字实测中心 (0.887,0.909)）
RESULT_BLANK = (0.583, 0.736)      # 结算页空白
CHEST_BTN = (0.815, 0.806)         # 右下角宝箱按钮（F 没反应的兜底）
PANEL_QUIT = (0.750, 0.927)        # 功能面板「退出关卡」
QUIT_CONFIRM = (0.535, 0.892)      # 「确定」
ACHIEVE_BLANK = (0.669, 0.791)     # 成就弹窗空白处


class AbyssTask(DungeonTask):
    takeover = True          # 玩家一动鼠标/键盘就停本轮（BD2 默认行为）
    """继承 DungeonTask 只为复用页面原语（开挑战页、切页签、配装冲突确认、结算判据），
    流程入口与配置全部换成本任务自己的。继承方式与 ScrollProbeTask 一致。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = TASK_NAME
        # 用户口径：只跑一轮、无参数可调 → 设置页不出现任何配置项
        self.description = ('挑战 → 试炼挑战 → 虚烬探索（普通）：自动挑战扫层 → 前往挑战打当前层 → '
                            '选三张卡 → 套第一套预设 → 自动战斗（跳过演出）→ 开宝箱 → 退出关卡'
                            '（前台任务：走路要用真实键盘，运行期间别把游戏切到后台）')
        self.default_config = {}
        self.config_type = {}
        self.config_description = {}

    # ---------------- 入口 ----------------

    # 不覆盖 run()：DungeonTask.run 已经做了「守卫 + 调 self.do_run() + 异常收口」，
    # 再套一层 run() 会把 do_run 跑两遍（MRO 里 super().run() 就是它）。

    def do_run(self):
        # 走路 / 开箱 / 开战都要真实键盘，必须前台（和鸿运金猪同理）
        self.stage(type(self).__name__ + ' · 开始')
        self.bring_game_front()
        self.log_info('虚烬探索按前台方式运行：走路 / 开箱 / 开战都要真实键盘')
        if not self.ensure_foreground():
            self.log_warning('游戏没拿到前台：长按 W 大概走不动（任务开始时已提前台）')
        self.go_to_main()
        self.enter_abyss()
        self.auto_challenge()
        self.enter_stage()
        self.walk_to_trigger()
        self.pick_cards()
        self.load_preset()
        self.start_battle()
        self.finish_battle()
        self.walk_to_chest()
        self.open_chest()
        self.quit_stage()
        self.log_info('虚烬探索一轮完成')
        self.go_to_main()

    # ---------------- 认页 ----------------

    def on_abyss_page(self):
        """虚烬探索页：左上大标题「虚烬探索」+ 下方「普通」难度。"""
        return (self.has_text(contains('虚烬探索'), ABYSS_TITLE_AREA)
                and self.has_text(contains('普通')))

    def on_challenge_page(self):
        return self.has_any(TABS, TAB_AREA)

    def on_stage_map(self):
        """关卡内地图：左下任务面板出现「从出口离开」或「击败敌人」。"""
        return (self.has_text(contains('从出口离开'), STAGE_TASK_AREA)
                or self.has_text(contains('击败敌人'), STAGE_TASK_AREA))

    def card_pick_ready(self):
        return self.has_text(contains('卡牌选择'), CARD_PICK_AREA)

    def on_lineup_page(self):
        """配队（战斗准备）页：有「可上阵人数」。

        战斗页**没有**这一行——这是本任务区分准备页与战斗页的唯一硬判据，
        不能拿「自动」（两页右上都有）或「波次」（两页都有）来判。
        """
        return self.has_text(contains('可上阵人数'), LINEUP_AREA)

    def in_battle(self):
        """战斗 HUD：有「波次」且「可上阵人数」已消失。演出期间 HUD 会整块隐藏，这时返回 False。"""
        return (self.has_any(('波次', '自动')) and not self.on_lineup_page())

    def on_result_page(self):
        """结算页（复用 DungeonTask 的判据词：异常排除 / 点击空白处返回 …，再加胜负大字）。"""
        names = self.screen_texts()
        markers = RESULT_MARKERS + ('战斗胜利', '战斗失败')
        return any(marker in name for marker in markers for name in names)

    def skip_box(self):
        return self.find_text(exact('跳过'), SKIP_AREA)

    def chest_prompt(self):
        """走到宝箱旁边才会出现「F 宝箱」。限域到中带：左下任务面板里也有「宝箱 x/1」。"""
        return self.has_text(contains('宝箱'), BOX_AREA)

    # ---------------- 1. 进虚烬探索 ----------------

    def enter_abyss(self):
        if self.on_abyss_page():
            self.log_info('已经在虚烬探索页')
            return
        self.open_challenge()                                  # 复用：点底栏「挑战」并等页签
        self.select_tab(TAB_TRIAL)                             # 复用：点「试炼挑战」
        self.wait_until(self.on_challenge_page, time_out=8.0)
        # 卡片上的文字是关卡名（01-意识回廊…），没有「虚烬探索」四个字，所以这里点采样落点，
        # 再用左侧大标题 + 「普通」确认真的进了列表页。
        self.tap_real(CHALLENGE_CARD[0], CHALLENGE_CARD[1], after_sleep=1.2,
                      name='虚烬探索卡片')
        if not self.wait_until(self.on_abyss_page, time_out=20.0):
            self.dump_texts('点了「虚烬探索」卡片后没进关卡列表，当前屏幕文本')
            raise CannotFindException('点了「虚烬探索」卡片也没进关卡列表')

    # ---------------- 2. 自动挑战扫层 ----------------

    def auto_challenge(self):
        box = self.find_text(contains('自动挑战'), AUTO_AREA)
        if box is not None:
            self.tap_box_real(box, after_sleep=CLICK_GAP, name='自动挑战')
        else:
            self.tap_real(AUTO_POINT[0], AUTO_POINT[1], after_sleep=CLICK_GAP,
                          name='自动挑战(坐标)')
            self.invalidate_ocr()
            if not self.has_text(contains('自动挑战')) and not self.has_text(contains('自动挑战中')):
                self.log_warning('没读到「自动挑战」按钮，可能没有可自动挑战的层')
        # 确认弹窗：「当前可自动挑战至普通难度第 N 区域，是否开始」
        if self.wait_until(lambda: self.has_text(contains('当前可自动挑战')),
                           time_out=6.0):
            confirm = self.find_text(exact('确定'))
            if confirm is not None:
                self.tap_box_real(confirm, after_sleep=CLICK_GAP, name='自动挑战-确定')
            else:
                self.log_info('弹窗没读到「确定」文字，用采样坐标点')
                self.tap_real(AUTO_CONFIRM[0], AUTO_CONFIRM[1], after_sleep=CLICK_GAP,
                              name='自动挑战-确定(坐标)')
        else:
            self.log_info('点「自动挑战」没弹确认框：可能已经没有可自动挑战的层')
        # 扫层结束：出现「获得物品」或按钮变「前往挑战」
        if not self.wait_until(lambda: (self.has_text(contains('获得物品'))
                                        or self.has_text(contains('前往挑战'))),
                               time_out=AUTO_WAIT):
            self.dump_texts('自动挑战扫层没有结束，当前屏幕文本')
            raise CannotFindException('自动挑战扫层超时，没看到「获得物品 / 前往挑战」')
        for attempt in range(POPUP_TAPS):
            if not self.has_text(contains('获得物品')):
                break
            self.tap_real(AUTO_BLANK[0], AUTO_BLANK[1], after_sleep=CLICK_GAP,
                          name=f'扫层奖励空白({attempt + 1})')
        self.log_info('自动挑战扫层完成')

    # ---------------- 3. 前往挑战进关 ----------------

    def enter_stage(self):
        box = self.find_text(contains('前往挑战'), AUTO_AREA)
        if box is not None:
            self.tap_box_real(box, after_sleep=CLICK_GAP, name='前往挑战')
        else:
            self.log_info('没读到「前往挑战」，用采样坐标点')
            self.tap_real(GO_CHALLENGE[0], GO_CHALLENGE[1], after_sleep=CLICK_GAP,
                          name='前往挑战(坐标)')
        if not self.wait_until(lambda: (self.on_stage_map() or self.card_pick_ready()),
                               time_out=LOAD_WAIT):
            self.dump_texts('点「前往挑战」后没进关卡，当前屏幕文本')
            raise CannotFindException('点「前往挑战」后既没进关卡也没到卡牌选择')

    # ---------------- 4. 走到卡牌触发点 ----------------

    def walk_to_trigger(self):
        if self.card_pick_ready():
            self.log_info('已经在卡牌选择')
            return
        if not self.on_stage_map():
            self.log_warning('还没看到关卡任务面板，仍然按「长按 W 等卡牌选择」走')
        hit = self.hold_key_until('w', self.card_pick_ready, time_out=WALK_WAIT,
                                  poll=MOVE_POLL, name='W 前进到卡牌触发点')
        if not hit:
            self.dump_texts('长按 W 没走出「卡牌选择」判据，当前屏幕文本')
            raise CannotFindException(f'长按 W {WALK_WAIT:.0f} 秒仍没出现「卡牌选择」')

    # ---------------- 5. 选三张卡 ----------------

    def pick_cards(self):
        if not self.wait_until(self.card_pick_ready, time_out=8.0):
            raise CannotFindException('卡牌选择浮层没出现')
        for index, (rel_x, rel_y) in enumerate(CARD_POINTS):
            self.tap_real(rel_x, rel_y, after_sleep=CARD_GAP, name=f'卡牌 {index + 1}')
        box = self.find_text(contains('进入战斗'), CARD_PICK_AREA)
        if box is not None:
            self.tap_box_real(box, after_sleep=ENTER_GAP, name='进入战斗')
        else:
            self.tap_real(ENTER_BATTLE[0], ENTER_BATTLE[1], after_sleep=ENTER_GAP,
                          name='进入战斗(坐标)')
        if not self.wait_until(self.on_lineup_page, time_out=20.0):
            self.log_warning('点「进入战斗」后没看到配队页，再点一次')
            self.tap_real(ENTER_BATTLE[0], ENTER_BATTLE[1], after_sleep=1.2,
                          name='进入战斗(第2次)')
            if not self.wait_until(self.on_lineup_page, time_out=15.0):
                self.dump_texts('没能进入配队页，当前屏幕文本')
                raise CannotFindException('点「进入战斗」后没进配队页')

    # ---------------- 6. 套第一套预设 ----------------

    def load_preset(self):
        self.tap_real(PRESET_ICON[0], PRESET_ICON[1], after_sleep=CLICK_GAP, name='预设图标')
        if not self.wait_until(lambda: self.has_text(exact('使用')), time_out=6.0):
            self.log_warning('预设浮层没出来，不套预设直接开战（不做第二次尝试，避免乱点）')
            return
        box = self.find_text(exact('使用'), PRESET_USE_AREA)
        if box is not None:
            self.tap_box_real(box, after_sleep=CLICK_GAP, name='第一套预设-使用')
        else:
            self.tap_real(PRESET_FIRST[0], PRESET_FIRST[1], after_sleep=CLICK_GAP,
                          name='第一套预设-使用(坐标)')
        # 可能弹「该预设中的配装已被其他角色装备，是否继续使用？」→ 点确定（复用 DungeonTask）
        self.confirm_preset_popup_fast()
        if not self.wait_preset_popup_gone(time_out=4.0):
            self.log_warning('配装冲突弹窗没关掉，预设可能没套上，继续开战')
        else:
            self.log_info('第一套预设已套用')

    # ---------------- 7. 开战 ----------------

    def start_battle(self):
        """开战：采样是点右下「战斗」按钮（按钮带 F 角标），所以先点按钮，没动静再按 F。

        点完可能弹「源器或智壳空位未装载，是否确定进入战斗」——出现就点确定。
        """
        box = self.find_text(exact('战斗'), (0.82, 0.86, 0.99, 0.97))
        if box is not None:
            self.tap_box_real(box, after_sleep=CLICK_GAP, name='战斗')
        else:
            self.tap_real(BATTLE_BTN[0], BATTLE_BTN[1], after_sleep=CLICK_GAP, name='战斗(坐标)')
        if self.wait_until(lambda: self.has_any(('源器或智壳空位未装载', '是否确定进入战斗')),
                           time_out=2.0):
            self.click_popup_confirm('源器空位确认')
        if not self.wait_until(lambda: (self.in_battle() or self.skip_box() is not None
                                        or self.on_result_page()), time_out=20.0):
            self.log_warning('点「战斗」后没进战斗，改按 F')
            self.key_real('f', down_time=0.08, after_sleep=CLICK_GAP, name='F 开战')
            if self.wait_until(lambda: self.has_any(('源器或智壳空位未装载', '是否确定进入战斗')),
                               time_out=2.0):
                self.click_popup_confirm('源器空位确认(补)')
            if not self.wait_until(lambda: (self.in_battle() or self.skip_box() is not None
                                            or self.on_result_page()), time_out=20.0):
                self.dump_texts('没能进入战斗，当前屏幕文本')
                raise CannotFindException('点「战斗」/ 按 F 都没进战斗')

    # ---------------- 8. 战斗中：跳过演出 → 结算 ----------------

    def finish_battle(self):
        """一直盯右上「跳过」：出现就点，点到它消失；读到结算页就进结算。"""
        skips = 0
        deadline = time.time() + BATTLE_WAIT
        while time.time() < deadline:
            if self.stop_requested():
                raise TaskDisabledException()
            if self.on_result_page():
                self.log_info(f'战斗结束（这场点了 {skips} 次「跳过」）')
                break
            box = self.skip_box()
            if box is not None:
                if skips >= SKIP_LIMIT:
                    self.log_warning(f'「跳过」已点 {skips} 次仍在，判据可能失效，不再点')
                    self.sleep(0.5)
                    continue
                skips += 1
                self.tap_box_real(box, after_sleep=SKIP_POLL, name=f'跳过({skips})')
                continue
            self.sleep(SKIP_POLL)
        else:
            self.dump_texts('等战斗结算超时，当前屏幕文本')
            raise CannotFindException(f'等战斗结算超过 {BATTLE_WAIT:.0f} 秒')
        self.leave_result()

    def leave_result(self):
        """结算页连点空白（采样 5 下成组，间隔 0.2–0.3 s），直到回地图。"""
        for index in range(RESULT_TAPS):
            if not self.on_result_page():
                break
            self.tap_real(RESULT_BLANK[0], RESULT_BLANK[1], after_sleep=RESULT_GAP,
                          name=f'结算空白({index + 1})')
        if not self.wait_until(self.on_stage_map, time_out=15.0):
            self.dump_texts('连点结算页空白后没回到关卡地图，当前屏幕文本')
            raise CannotFindException('结算页没退回关卡地图')

    # ---------------- 9. 走到宝箱并开箱 ----------------

    def walk_to_chest(self):
        hit = self.hold_key_until('w', self.chest_prompt, time_out=WALK_WAIT,
                                  poll=MOVE_POLL, name='W 前进到宝箱')
        if not hit:
            self.dump_texts('长按 W 没走到宝箱，当前屏幕文本')
            raise CannotFindException(f'长按 W {WALK_WAIT:.0f} 秒仍没出现「宝箱」提示')

    def open_chest(self):
        self.key_real('f', down_time=0.08, after_sleep=0.6, name='F 开箱')
        if self.wait_until(lambda: self.has_text(contains('获得物品')), time_out=6.0):
            self.log_info('开箱成功')
        else:
            self.log_warning('按 F 没弹「获得物品」，改点右下角宝箱按钮')
            self.tap_real(CHEST_BTN[0], CHEST_BTN[1], after_sleep=1.0,
                          name='宝箱按钮(兜底)')
            if not self.wait_until(lambda: self.has_text(contains('获得物品')), time_out=6.0):
                self.dump_texts('开箱后没看到「获得物品」，当前屏幕文本')
                raise CannotFindException('按 F / 点宝箱按钮都没开出「获得物品」')
        for attempt in range(POPUP_TAPS):
            if not self.has_text(contains('获得物品')):
                break
            self.tap_real(AUTO_BLANK[0], AUTO_BLANK[1], after_sleep=CLICK_GAP,
                          name=f'开箱奖励空白({attempt + 1})')

    # ---------------- 10. 退出关卡 ----------------

    def quit_stage(self):
        self.key_real('tab', down_time=0.08, after_sleep=CLICK_GAP, name='Tab 打开功能面板')
        if not self.wait_until(lambda: self.has_text(contains('退出关卡'), PANEL_AREA),
                               time_out=10.0):
            self.dump_texts('按 Tab 没看到「退出关卡」，当前屏幕文本')
            raise CannotFindException('按 Tab 后没出现「退出关卡」')
        box = self.find_text(contains('退出关卡'), PANEL_AREA)
        if box is not None:
            self.tap_box_real(box, after_sleep=CLICK_GAP, name='退出关卡')
        else:
            self.tap_real(PANEL_QUIT[0], PANEL_QUIT[1], after_sleep=CLICK_GAP,
                          name='退出关卡(坐标)')
        if self.wait_until(lambda: self.has_text(contains('确定')), time_out=6.0):
            confirm = self.find_text(exact('确定'))
            if confirm is not None:
                self.tap_box_real(confirm, after_sleep=1.2, name='退出关卡-确定')
            else:
                self.tap_real(QUIT_CONFIRM[0], QUIT_CONFIRM[1], after_sleep=1.2,
                              name='退出关卡-确定(坐标)')
        if not self.wait_until(self.on_abyss_page, time_out=25.0):
            self.dump_texts('退出关卡后没回到虚烬探索页，当前屏幕文本')
            raise CannotFindException('退出关卡后没回到关卡列表')
        self.dismiss_achievement()

    def dismiss_achievement(self):
        """「已通关 虚烬探索」成就弹窗：挡着列表就点掉，不挡也就没有这一步。"""
        for attempt in range(POPUP_TAPS):
            if not self.has_text(contains('已通关')):
                return
            self.tap_real(ACHIEVE_BLANK[0], ACHIEVE_BLANK[1], after_sleep=CLICK_GAP,
                          name=f'成就弹窗空白({attempt + 1})')
