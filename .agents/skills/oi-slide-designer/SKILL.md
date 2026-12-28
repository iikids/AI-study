---
name: oi-slide-designer
description: Dual-track structured OI (Olympiad in Informatics) courseware design system (V3.1 / 智竞学堂 V5.3: Grammar 4-Step Track + Algorithm Top-Editorial 6-Scene Track with problem_brief/dp_dryrun/graph_dryrun + Active-Thinking Pauses) with minimalist one-idea-per-slide layout, native-editable PptxGenJS export, and 0ms beat-synced pronunciation guard.
---

# OI Slide Designer V3.1 — 双轨结构化教学 × 高赞题解镜头 × 主动思考留白规范

本 Skill 定义 **智竞学堂 V5.3** 面向中小学生与信奥竞赛生的**双轨结构化课程设计规范（语法一套、算法一套高赞题解式）**、**极简清透一页一重点 PPT 规范**、**视频/PPT/讲义三端主动思考留白规范**、**PptxGenJS 原生可编辑导出铁律**，以及 **柔和磁性 0ms 原子节拍口播与多音字防错读标准**。

> 核心原则：**条理极度清晰、简单明了、一眼看懂、直击本质。** 坚决摒弃花哨视觉噪音、牵强编故事、满屏信息拼盘与 AI 营销废话。

---

## 一、核心教学双轨架构（语法一套 × 算法一套）

所有 PPT 与微课顶部均配备**极简克制步骤导航条（Step Ribbon）**，通过 `lesson.track`、`lesson.steps[4]` 与每页/每镜头 `step_index: 0 | 1 | 2 | 3` 柔和亮起当前进度，让学生一眼看清整堂课的逻辑主干。

### 轨 A：语法课（`track: "grammar"`，Phase 0–1 · 零基础 / GESP 1–4 级）
借鉴优质少儿与零基础编程入门体系——学习者年龄偏小或初学编程，**不生硬编故事、不堆砌术语**，追求简单明了、清晰易懂，严格按 4 步推进：

| `step_index` | 顶部步骤标签 | 唯一教学目标 |
| :---: | :--- | :--- |
| `0` | **`① 是什么`** | 用一句最简单的大白话说明白今天学的语法/命令是干嘛的（例：`cout` 就是让电脑把文字或数字印在屏幕上的命令）。 |
| `1` | **`② 怎么写`** | 讲清为什么需要这几行固定格式，把最小骨架拆成清晰积木块，一眼看懂每一块的作用。 |
| `2` | **`③ 看例子`** | 展示 2 个由简到繁的极简可运行小例子（如例 1 原样印文字 → 例 2 对比带引号与直接算术）+ 清晰逐句执行顺序。 |
| `3` | **`④ 避坑`** | 聚焦新手第 1 天最常踩的 1 个高频错点（左错右对）+ 3 句极简口诀与轻量自测收尾。 |

- **前置语法隔离铁律**：Phase 0 第 1 课（`p0_01_computer_env`）全篇严禁出现 `cin`/`scanf`、变量声明、`if`/`for`/`while`，且每个样例 `stdin == ""`。

### 轨 B：算法课（`track: "algorithm"`，Phase 2–5 · GESP 5–8 / CSP-J / S / NOIP / 省选）
借鉴顶级洛谷高赞题解与 OI-Wiki 深度讲法——**以经典模板题直接引入，像题解一样由浅入深，告别牵强生活类比**，严格按 4 步推进：

| `step_index` | 顶部步骤标签 | 唯一教学目标 |
| :---: | :--- | :--- |
| `0` | **`① 模板题·为什么`** | 直接摆出经典模板题题面与数据范围（如 `N <= 10^5, Q <= 10^5`），先给最自然的暴力思路并算清操作量级（如 `10^10` TLE），明确必须优化到 `O(log N)`。 |
| `1` | **`② 核心思想·是什么`** | 用 1 张极简算法结构图（如红蓝分界图）讲清核心性质（单调性/不变量）如何直接砍掉无效搜索空间。 |
| `2` | **`③ 推导与代码·怎么做`** | 直接拿模板题样例手算推演指针/状态收敛过程，再把手算判断逐行翻译成完整 AC 模板代码与极限数据细节（防溢出、无解校验）。 |
| `3` | **`④ 避坑与总结`** | 点破模板题最高频的 1 个死循环/边界失分坑，给出唯一判定口诀 + 时间/空间复杂度结论与自测小题。 |

---

## 二、极简视觉铁律：一页一重点 × 双主题减法

1. **一页一个重点（One Slide = One Idea）**：
   - 每页幻灯片只解决 **1 个问题**、保留充足留白与舒适大字号；
   - **禁止** 4 格信息塞满的 Bento 拼盘页、禁止顶部彩虹渐变条、禁止霓虹外发光描边、禁止装饰性英文假角标（`KEYNOTE`、`RED-BLUE INVARIANT`、`ZERO OVERFLOW`、`LIVE CODE`、`PRO TIP`）。
2. **聚光灯减法（Spotlight Subtraction）**：
   - 讲代码时，同一页只高亮 **1–2 行**核心代码，其余行柔和压暗；
   - 讲数组推演时，已淘汰区域柔和灰化退后，仅亮起当前候选窗口与中点。
3. **零 AI 营销废话**：
   - 严禁：`降维打击`、`极限飙车`、`硬核锚点`、`彻底终结玄学`、`一秒测出`、`神器`、`保姆级`、`暴力瓶颈`、`痛点引入`、`综上所述`、`总而言之`、`不难发现`、`由此可见`、`众所周知`、`极大地提升`、`范式`、`赋能`、`闭环`、`AcWing`。
4. **双极简主题**：
   - **`clean_light`（Phase 0–1 语法轨）**：暖白纸底 `#FFFDF9` + 纯白卡片 `#FFFFFF`（`1pt #E2E8F0` 轻边）+ 主色晴空蓝 `#2563EB` + 辅助暖橙 `#EA580C`，代码块深石板 `#1E293B`。
   - **`clean_dark`（Phase 2–5 算法轨）**：沉静深墨 `#0F172A` + 克制卡片 `#162033`（`1pt #26344B` 轻边）+ 单一高光天青 `#38BDF8`，代码块极净暗底 `#0B1120`。

---

## 三、V5.3 题解式微课镜头与三端主动思考留白规范

1. **算法课 6 镜一题到底（绝不凭空冒数字、绝不报菜名）**：
   - **第 1 镜 `problem_brief`（`step_index: 0`）**：开场直接把经典模板题端上屏幕（`badge`、`title`、`statement`、`io_summary`、`constraints[]`、`sample_in`、`sample_out`、`sample_explain`，可选 `highlight_seq`/`highlight_indices` 或 `420×240` `diagram_svg`），按 `focus.stage`（`statement` / `sample` / `constraints`）分拍讲清题意与小样例答案。
   - **第 2 镜 `concept_visual`（`mode: "compare"`, `step_index: 0`）**：紧承第 1 镜同一道题和数据范围，对比朴素暴力/错贪心为何超时或算错。
   - **第 3 镜 同一小样例动态推演（`step_index: 1`）**：
     - **`dp_dryrun`**：用于 DP/表格递推，携带 `array`、`dp_meaning`、每拍 `focus: { dp[], active_idx, predecessors[], best_prev, ans, formula, caption }`。
     - **`graph_dryrun`**：用于图论/树论/搜索，携带 `directed`、`nodes[{id,label,x,y}]`（`420×240` 坐标系）、`edges[{u,v,w}]`、`source`、每拍 `focus: { active_node, settled_nodes[], active_edge, dist{}, prev_dist{}, updated_nodes[], heap[], caption }`。
     - 数组/二分/指针类沿用 `array_dryrun` 或 `concept_visual`。
     - **铁律**：第 3 镜必须手算推演第 1 镜**完全相同的小样例**！
   - **第 4 镜 `code_walkthrough`（`step_index: 2`）**：写出完整 C++17 AC 模板核心代码，右窗印出与第 1 镜完全一致的 `sample_out`；所有完整代码必须通过 `g++ -std=c++17 -O2 -Wall -Wextra` 0 警告编译且实跑精确匹配 `sample_in -> sample_out`。
   - **第 5 镜 `pitfall_fix` + 第 6 镜 `summary_close`（`step_index: 3`）**：聚焦本题最致命 1 个考场真坑 + 3 句复盘（次要拓展算法仅在结尾轻提一句）。

2. **三端主动思考留白（Active-Thinking Pauses）**：
   - **视频微课**：每节在最关键转折拍给对应 `beat` 配置 `think_prompt: "先停 2 秒想一想：..."` 与 `think_pause_ms: 1800`；`scripts/generate_vibe_audio.py` 自动在人声结束后拼入精确 `think_pause_ms` 毫秒真实静音并写入 `beat.speech_end_ms`（使 `duration_ms = speech_ms + think_pause_ms`），前端在静音思考段自动点亮思考胶囊与「暂停细想」按钮，下一拍平滑揭晓答案。
   - **PPT 课件**：第 8 页 `summary_takeaway.summary.think_question` 附 1 道「先别翻页·想一想」变式思考题，网页端默认折叠隐藏答案，点击交互后才展开解析；PPTX 导出保留原生可编辑思考题卡。
   - **文字讲义**：每节 `knowledge_md` 末尾统一追加 2 道「合上讲义想一想」费曼自检思考题（第 1 题追问「为什么这样写」、第 2 题追问「改条件会怎样」），使用标准 `<details><summary>...</summary>...</details>` 默认折叠答案与提示。

3. **Schema 兼容**：
   - 顶层每节课保留 `track: "grammar" | "algorithm"`、`steps: string[4]`、`step_index: 0 | 1 | 2 | 3`，PPT 沿用 6 种聚焦版式，微课向下兼容全部 6 种原有镜头与 `problem_brief` / `dp_dryrun` / `graph_dryrun` 3 种 V5.3 题解镜头。

---

## 四、PptxGenJS 原生可编辑导出（`scripts/build_pptx_v5.mjs`）

1. **16:9 宽屏画布**：`13.333" × 7.500"`，顶部渲染极简 4 步 Step Ribbon，底部仅留极细页码与课名，零彩虹横条。
2. **100% 原生可编辑文本框**：标题、步骤条、模板题卡、代码行、旁注、数组推演单元格与总结全部使用 `slide.addText(...)` + 原生矢量形状生成，PowerPoint / WPS 打开即可逐字编辑。
3. **HiDPI 图解**：极简 SVG 经 `@resvg/resvg-js`（`loadSystemFonts: true`, `Microsoft YaHei`）以 `1720px` 宽度输出透明 PNG 置入，箭头一律用显式 `<polygon>`。

---

## 五、柔和磁性声音与 0ms 原子节拍防错读规范

1. **主音色选型（柔和 + 磁性 + 不低沉）**：
   - 经 `voice_audition/` 三组实耳对比，主音色采用 **`zh-CN-YunyangNeural`**（`pitch="+1Hz"`，语法课 `rate="+6%"` / 算法课 `rate="+13%"`）：柔和知性、微带磁性、条理清透且告别低沉压抑；同时保留 `YunxiNeural`（清朗年轻）与提亮 `YunjianNeural` 试音样片供按需切换。
2. **0ms 原子节拍拼接与思考留白**：
   - 每个 `beat`（3–5.5 秒）独立合成、经 FFmpeg `-48dB` 去除 Edge-TTS 尾部死静音并补自然呼吸（普通节拍 `180ms` / 换镜 `340ms` / 收尾 `450ms`；含 `think_pause_ms > 0` 的思考拍拼入精确 `think_pause_ms` 真实静音并记录 `speech_end_ms`），精确回写 `start_ms` / `speech_end_ms` / `end_ms` / `duration_ms`，算法题解课总长控制在 **95–115 秒**，语法入门课控制在 **75–100 秒**。
3. **双轨文本 + 多音字与同音歧义守护（`scripts/tts_pronunciation_guard.py`）**：
   - `subtitle` 供屏幕展示规范代码与数学记号；`tts_text` 专供口播，严禁直喂原始 C++ 符号/缩写（`<<`、`mid`、`cout`、`O(log N)` 等）、严禁高危多音字（如 `新的一行` 误读 `xíng`、`单调性` 在 Yunyang 下误读 `dān tiáo xìng` → 改为 `有序性`/`升序性质`、`分子` 易误读 `fèn zǐ` → 改为 `差值加一`）与同音歧义（如 `按是什么` 易听成 `暗示什么`、`十亿页` 易听成 `十一页`），必须通过脚本 0 告警并经亲耳试听验收。
