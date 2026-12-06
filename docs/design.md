# ok-Etheria 界面设计规范（参照 YES-BD2）

本文是 ok-Etheria 界面的**唯一设计依据**。改界面时照本文执行，不再逐张截图对比。

- 来源：`D:\工作\源码\YES-BD2-main\src\ui\shell\theme.py`（真正的事实来源，项目没有 design.md）+ 真机截图实测像素。
- 参照窗口：1268×794（BD2 首页原图）；本项目真机：1485×800。
- 框架差异：BD2 用 ok-script **2.0.6**，本项目用 **3.0.17**。两者 UI 体系不同，**只借令牌与信息结构，不搬代码**。

---

## 1. 颜色令牌

### 1.1 地面与容器

| 令牌 | 值 | 用途 |
|---|---|---|
| `bg` | `#F4F3F9` | 窗口底色。整窗第一层，卡片之间的空隙露的就是它 |
| `side` | `#EEECF6` | 侧栏面板。比 `bg` 深一档，浮在底色上 |
| `side_line` | `transparent` | 侧栏**无描边**，靠色差分层 |
| `card` | `#FFFFFF` | 卡片底 |
| `card_line` | `#FFFFFF` | 卡片描边与底色同值，等于**无描边** |
| `inset` | `#F6F5FA` | 卡片内嵌块（队列容器、说明区） |
| `line` | `#EEECF6` | 分隔线 |
| `line2` | `#DEDBEA` | 强分隔线（表头、分组） |
| `track` | `#EEECF6` | 进度条轨道 |
| `well` | `#ECEAF3` | 下沉槽（开关轨道、键帽） |
| `hair` | `#EDEDED`（= ink 8% 混白） | 发丝线，hover 用 16% |

### 1.2 文字

| 令牌 | 值 | 用途 |
|---|---|---|
| `ink` | `#1F1D29` | 主文字、标题 |
| `ink2` | `#4A4759` | 次文字 |
| `ink3` | `#5C596B` | 三级文字、副标题、说明 |

### 1.3 主色与状态

| 令牌 | 值 | 用途 |
|---|---|---|
| `primary` / `accent` | `#7467C4` | 主色，按钮、选中、进度 |
| `primary_hover` | `#675AB5` | 主色 hover |
| `accent_soft` | `#EFEDF6` | 主色浅底（标签、胶囊底） |
| `on_primary` / `on_accent` | `#FFFFFF` | 主色上的文字与图标 |
| `ok` / `ok_soft` | `#2E7A70` / `#E4F1EF` | 成功 |
| `warn` / `warn_soft` | `#B98012` / `#FAF0D7` | 警告 |
| `bad` / `bad_soft` | `#D4788C` / `#FAEBEF` | 失败 |
| `shadow` | `#4A3F8C` | 卡片投影色（紫灰，不是黑） |

### 1.4 侧栏专用

| 令牌 | 值 | 用途 |
|---|---|---|
| `nav_icon` | `#4F4B60` | **未选中**项图标：深灰线稿，**无圆底** |
| `nav_on` | `#FFFFFF` | 选中项背景：白色胶囊 |
| `nav_on_ink` | `#1F1D29` | 选中项文字 |
| `nav_on_icon` | `#FFFFFF` | 选中项图标：白色 |
| `nav_on_circle` | `#7467C4` | 选中项图标圆底：紫色实心 |
| `badge` / `badge_ink` | `#EFEDF6` / `#5C596B` | 导航项右侧数字角标 |
| `badge_run_ink` | `#7467C4` | 角标的强调色（如"未跑"） |

> **关键纠正**：彩色圆底**只出现在选中项**。未选中项是纯线稿、无底色。全项加彩圆是错的。

---

## 2. 尺寸令牌

### 2.1 SIZES（px）

| 名称 | 值 | 用途 |
|---|---|---|
| `control_sm / md / lg` | 28 / 32 / 38 | 按钮三档高度 |
| `corner_small` | 8 | 小圆角（标签、角标） |
| `check` | 22 | 勾选框直径 |
| `toggle_w / h` | 44 / 26 | 开关 |
| `slider_track / knob` | 6 / 18 | 滑杆 |
| `gap_xs / sm / md / lg` | 4 / 8 / 12 / 16 | 间距四档，**只用这四个** |
| `text_xs / sm / md / lg` | 11 / 12 / 13 / 14 | 正文字号四档 |

### 2.2 SHAPES

| 名称 | 值 | 用途 |
|---|---|---|
| `card` | 20 | 卡片圆角 |
| `button` | 0 | 按钮圆角为 0 = **全圆 pill** |
| `inset` | 14 | 内嵌块圆角 |
| `side_inset` | 10 | 侧栏离窗口边的内缩 |
| `round_icons` | True | 图标容器是圆的 |
| `shadow` | 0.11 | 卡片投影总不透明度 |

### 2.3 字号与字重

- 大标题（页面标题）：28px，`bold`
- 卡片大数字（进度环内、指标值）：36–40px，`bold`
- 分区标题：20px，`bold`
- 正文：13px，`normal`
- 副标题/说明：12–13px，`normal`，`ink3`
- 极小注记：11px，`normal`

> **字重铁律**：`BOLD_MIN_PX = 20`。中文 **20px 以下不加粗**（笔画会糊），`body_weight()` 在小于 20px 时强制返回 `Normal`。所以 13px 的正文、12px 的说明都不加粗，靠颜色分层（`ink` → `ink2` → `ink3`）。

---

## 3. 布局骨架

```
┌─────────────────────────────────────────────────┐
│  窗口（bg #F4F3F9，圆角 20）                       │
│  标题栏：与 bg 同色，无独立色带，只有右侧窗口按钮        │
│ ┌──────────┐  ┌──────────────────────────────┐  │
│ │ 侧栏      │  │ 内容区                        │  │
│ │ side     │  │ bg                           │  │
│ │ 圆角 20   │  │                              │  │
│ │ 内缩 10   │  │                              │  │
│ └──────────┘  └──────────────────────────────┘  │
└─────────────────────────────────────────────────┘
```

实测值（1268×794）：

| 项 | 值 |
|---|---|
| 侧栏宽度 | 209px |
| 侧栏外内缩 | 10px（左右下同） |
| 侧栏到内容区间隙 | ≈34px（含内容区左内边距） |
| 侧栏圆角 | 20px |
| 内容区左边界 | x ≈ 258 |
| 卡片网格 | 8 列，列间距 16px |
| 卡片圆角 | 20px，无描边 |

**窗口标题栏**：与 `bg` 同色，**没有独立色带**（实测 BD2 y=4–60 全为 `#F4F3F9`）。侧栏从窗口顶一直贯通到底，只被 10px 内缩包围。

---

## 4. 组件规范

### 4.1 侧栏

```
┌──────────────────────┐
│ (logo) YES-BD2       │  ← 品牌区：圆 logo 40 + 名字 15 粗 + 副标题 11 ink3
│        BD2 自动日常   │
│                      │
│ [图标] 首页       ●  │  ← 选中：白胶囊 + 紫圆 + 白图标
│  图标  今日报表  2/12 │  ← 未选中：灰线稿，右侧数字角标
│  图标  任务设定       │
│  ⋯                   │
│  ──────────────      │  ← line2 分隔线
│  图标  使用说明 [必看] │
│  图标  设置           │
│  图标  关于           │
│                      │
│ [淡紫] [深色]         │  ← 主题切换：两个胶囊
│ ┌──────────────────┐ │
│ │ (圆) 未连接游戏    │ │  ← 状态卡：白底圆角，两行
│ │      开始时会自动连接│ │
│ └──────────────────┘ │
└──────────────────────┘
```

- 导航项高 36px；图标 18×18；图标与文字间距 12；左内边距 16
- 选中项：白色胶囊，圆角 = 项高一半（pill），图标外垫 18×18 紫圆（`nav_on_circle`），图标白色
- 未选中项：无底色、无圆，图标 `#4F4B60`
- 右侧角标：`#EFEDF6` 底、`#5C596B` 字、圆角 8、字号 11，右内边距 12
- 分组**不写分组标题**（BD2 没有"运行"这种分组标签），靠分隔线分区
- 底部状态卡：白底、圆角 14、内边距 12，第一行 13px `ink`、第二行 11px `ink3`

### 4.2 卡片

```
┌────────────────────────────┐  圆角 20
│  标题（13 ink2，带 16px 图标）│  内边距 16~20
│  主体（大数字 36 bold / 正文）│  无描边
│  脚注（11 ink3）             │  投影 blur 24 / offset(0,4) / shadow 0.11
└────────────────────────────┘
```

- 卡片之间间距 16px，**必须留够**——阴影要向四周扩散 10~12px，间距小于 12 时投影会被邻卡裁掉，看起来就像没加
- 卡片上的文字层级：标题 `ink2` 13px → 主体 `ink` → 脚注 `ink3` 11px

### 4.3 按钮

- 主按钮：`#7467C4` 实心 + 白字，高 38，全圆 pill，左右内边距 20
- 次按钮：白底 + `hair` 发丝描边 + `ink` 字，高 32–38，pill
- 危险/停止：`accent_soft` 浅紫底 + `primary` 字（不是红色），或 `bad` 红字
- 图标按钮：32×32，无底，hover 才给 `fill`

### 4.4 进度环

- 环粗 10px（对标 BD2），轨道 `#EEECF6`，进度 `#7467C4`
- 环内文字：大数字 36–40px `bold` `ink` + 小字 `/ 12` 13px `ink3`
- 环左侧与卡片内边距对齐，环与右侧文字间距 24

### 4.5 任务卡（今日任务）

- **宽横卡**，不是窄竖卡。单卡约 160×96，一行 7 张
- 内部：左侧 32×32 图标（`accent_soft` 圆角 10 底 + 紫图标）→ 右上勾选控件 → 标题 13px `ink` → 状态行 11px `ink3`
- 勾选控件：未选 = 22×22 空心圆 `#DEDBEA`；已选 = **22×22 紫色实心圆 + 白对勾**
- 卡片本身白底圆角 20；"已打开"的卡可用 `accent_soft` 底区分

### 4.6 图例（列表右侧）

用文字图例，不用筛选 pill：

```
✓ 已完成    ⟳ 未完成    ○ 不在一键日常里
```

图标 12px，文字 11px `ink3`，项间距 16。

### 4.7 状态徽章

- 小胶囊：高 22，圆角 11，内边距 8
- 成功态：`ok_soft` 底 + `ok` 字，11px
- 主色态：`accent_soft` 底 + `primary` 字

---

## 5. 落地映射（ok-script 3.0.17）

框架 kit 位于 `site-packages\ok\ui\qt\kit\`，**只读、不改**。以下是被验证过的手法：

| 需求 | 手法 | 为什么 |
|---|---|---|
| 窗口底色、侧栏面板 | 应用级 `QApplication.setStyleSheet()` | 控件级样式表只作用于该子树，`QMainWindow` 与侧栏在页面之外，挂页面里匹配不到 |
| 侧栏选中胶囊 | 侧栏自身再挂一份 `setStyleSheet()` | 控件级样式表优先于应用级，不补这份会被 kit 的侧栏样式盖掉 |
| 把 `#F7F7F8` 换成 `#F4F3F9` | 在生成好的 CSS 文本上**定点替换** | `theme.tokens()` 每次从 `LIGHT_TOKENS` 复制返回，改不动原表；`theme.color('window')` 拿到实际值后替换大小写两种写法 |
| 卡片投影 | 控件层 `QGraphicsDropShadowEffect` | QSS 画不了阴影 |
| 图片圆角 | `QPainterPath` + `setClipPath` 裁剪出圆角 pixmap | QSS 的 `border-radius` 对 QLabel 里的 pixmap 无效，图片仍是直角 |
| 图标换色 | monkeypatch `NavItem._icon_pixmap` | kit 里颜色写死 `accent` / `text_secondary`，无对外入口 |
| 滚动区透明 | `QScrollArea > QWidget > QWidget { background: transparent }` **只放页面级** | 放应用级会把侧栏内部的 QScrollArea 子树也刷透明，导航项看不见 |
| 侧栏项选择器 | 用 `QPushButton` 而不是 `NavItem` | 自定义类名作 QSS 选择器在 PySide 里匹配不稳；限定在侧栏作用域才不会波及页面按钮 |
| 数字角标 | 需自建 QLabel（`NavigationView.set_badge` 只会显示 7px 圆点） | 框架没有数字角标能力 |

**三层样式表职责**：

1. `QApplication` → `_retint(theme.stylesheet()) + build_global()`：窗口底色、侧栏面板
2. `window.navigation` → 上面那份 + `build_sidebar()`：白胶囊、项内边距
3. 每个页面 → `_retint(theme.stylesheet()) + build()` + `install_shadows()`：卡片、inset、字重、滚动区、投影

---

## 6. 已确认的偏差（不再改）

以下与 BD2 不同是**用户拍板保留**的，改界面时不要"顺手对齐"：

| 编号 | 项 | 决定 |
|---|---|---|
| B2 | 侧栏导航项数量与分组 | 保持本项目 4 页 + 设置，不搬 BD2 的 7 项 |
| C1 | 首页右上角元素 | 保留「已连接」状态徽章，不做 BD2 的账号下拉 |
| C2 | Hero 卡右侧按钮形态 | 保持开始/暂停/停止三按钮，不改成「一键完成 + 开关列表」 |
| C3 | 进度环粗细与数字排版 | 保持现有细环 + 小字 |
| C4 | Hero 内的小标签与「已暂停」行 | 保持现状 |
| D | 指标卡与任务项的业务内容 | 按本项目实际数据，不套 BD2 的字段 |

---

## 7. 验收判据

改完必须在**真机**上看这几项（离屏只用于布局自检，字体与投影以真机为准）：

1. 整图取色：`#F4F3F9` 占比 34%~40%；不应出现 `#F7F7F8`
2. 侧栏取色：`#EEECF6`；选中项内为 `#FFFFFF`
3. 卡片下缘向下 12px 的灰度序列应单调过渡到底色，而不是一条 255 直线（无投影）
4. 侧栏只有选中项有彩色圆底；未选中项为 `#4F4B60` 纯线稿
5. 标题栏无独立色带，与 `bg` 同色
6. 卡片间距 ≥ 16px（否则投影被裁）

---

## 附：本次改造的改动点

- `src/ui/style.py`：`WINDOW_BG` / `SIDEBAR_BG`、`_retint()`、`app_stylesheet()`、`install_shadows()`、三层样式表
- `src/ui/app.py`：`install_global()` 调用、`_style_sidebar()`、`_sync_nav_pills()`、`_fuse_title_bar()`、`_install_brand()`、`_install_bottom_status()`、`_install_nav_badges()`、`_float_sidebar()`、`_move_run_button()`
- `src/ui/dungeon_page.py`：`_pixmap_rounded()`、`_layout_plan()`（列数与卡宽自适应）
- `src/ui/page.py`：`install_extra()` 挂载点、`total_width()`

---

## 8. 第二批落地（2026-12-04：A1/A2/B1/B3/B4/B5/C5/C6/C7/C8/C9）

| 编号 | 改法 | 落点 |
|---|---|---|
| A1 标题栏融合 | 在 kit 已挂的标题栏样式表**末尾追加** `#kitTitleBar { background: transparent; }`，保留三个原生窗口按钮 | `app.py::_fuse_title_bar` |
| A2 侧栏品牌位 | 往 `nav._sections_layout` 顶部 `insertWidget(0, ...)` 插「应用名 + 副标题」 | `app.py::_install_brand` |
| B1 去分组标题 | `add_page()` 不再传 `SECTION_RUN`，自然不再生成「运行」分组行 | `app.py::_install` |
| B3 数字角标 | 每个 `NavItem` 布局末尾加 QLabel，3 秒轮询真实计数（今日报表条数 / 任务数 / 队列数） | `app.py::_install_nav_badges` + `_refresh_nav_badges` |
| B4 图标着彩 | 只给选中项紫色圆底 + 白图标；未选中统一 `#4F4B60` 线稿 | `app.py::_sync_nav_pills` |
| B5 底部区域 | 「启动自动化」插到收起按钮上方（原在收起下方），其上方加状态卡：就绪 / 运行中·任务名 / N 项排队 | `app.py::_move_run_button` + `_install_bottom_status` |
| C5 任务项 | 磁贴墙改成**一行一条**的横卡：左勾选方块 22px（选中填紫浮白勾）+ 名称与状态 + 右侧图标 | `widgets.py::TaskTile`、`home.py::_build_grid` |
| C6 图例 | 三个 Pill 换成纯文字图例「○ 未选择　● 未完成　✓ 已完成」，12px `ink3` | `home.py::_build_section_header` |
| C7 投影 | `install_shadows()` 遍历 `hero_card / metric_card / task_tile / log_card` 挂 `QGraphicsDropShadowEffect`（blur 24 / offset (0,4) / alpha 0.16，幂等） | `style.py::install_shadows` |
| C8 底色残留 | `install_extra()` 改用 `_retint(theme.stylesheet())`，页面内不再残留 `#F7F7F8` | `style.py::install_extra` |
| C9 底部卡 | 「最近日志」改「执行说明」：固定说明句 + 只留最后 2 行日志 | `home.py::_build_log_card` |

**新增 QSS 钩子**：侧栏作用域（`build_sidebar()`）加 `#brand_name` `#brand_sub` `#side_status` `#side_status_title` `#side_status_sub` `#nav_badge`；页面作用域（`build()`）加 `#legend_text` `#log_note`。

**未做**：B6 侧栏宽度（实测 216 vs 209，差 7px，判为可忽略）。

