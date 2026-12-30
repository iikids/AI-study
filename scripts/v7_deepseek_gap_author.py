"""V7.1 DeepSeek-Flash Local Targeted Gap-Fill Coding Problem Authoring Engine.

Generates up to 142 high-craft original OI problems (71 shards x 2 problems) closing exact
curriculum & exam-reserved coverage gaps across Phases 0, 3, 4, and 5 using ONLY
`deepseek-flash` (native reasoning enabled, constant SYSTEM_PROMPT for maximum prefix cache
hits, API key read strictly from `DEEPSEEK_API_KEY` env var — ZERO hardcoded secrets!):

  - `gap_p0_01..04` ( 4 shards /  8 problems): `p0_02_var_types` (4 exam_reserved 0% CF + 4 public)
  - `gap_p3_01..27` (27 shards / 54 problems): 9 CSP-S exam-blank nodes x 6 exam_reserved (0% CF)
  - `gap_p4_01..25` (25 shards / 50 problems): ALL 10 NOIP P4 nodes x 5 (3 exam_reserved + 2 public)
  - `gap_p5_01..15` (15 shards / 30 problems): ALL 6 Provincial P5 nodes x 5 (3 exam_reserved + 2 public)

Hard 4-Gate + Independent Fresh-Session Reviewer Pipeline:
  1. Per-problem authoring via `deepseek-flash` + immediate `verify_single_coding_problem`
     (`g++ -O2 -std=c++17` + ASan/GLIBCXX_DEBUG + token similarity <= 0.88 + ZIP <= 250 KB)
     with up to 2 targeted auto-retries carrying exact verifier error traces.
  2. Shard-level verification via `scripts/v7_verify_coding_batch.py`.
  3. Compact review digest via `scripts/v7_compact_review_view.py build-digest`.
  4. Independent fresh-session `deepseek-flash` OI Senior Reviewer checking math soundness,
     boundary coverage, multi-solution diversity, difficulty calibration, and originality.
     Writes `gap_*.reviewed.ok` ONLY on explicit `"APPROVED"`!

Usage:
    set DEEPSEEK_API_KEY=...
    python scripts/v7_deepseek_gap_author.py --workers 6 --deadline 2026-12-30T08:40:00+08:00
    python scripts/v7_deepseek_gap_author.py --limit 1
    python scripts/v7_deepseek_gap_author.py --check-manifest
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from v7_verify_coding_batch import (  # noqa: E402
    check_solutions_structure_and_diversity,
    check_statement_quality,
    verify_single_coding_problem,
)

BJ_TZ = timezone(timedelta(hours=8))
LOCKED_MODEL = "deepseek-flash"
CODING_DIR = _REPO_ROOT / "packages" / "shared-specs" / "v7" / "coding_batches"
ZIPS_DIR = CODING_DIR / "_zips"
SPECS_DIR = CODING_DIR / "_specs"
CURRICULUM_PATH = _REPO_ROOT / "packages" / "shared-specs" / "v2" / "curriculum_v2.json"

# Constant Author SYSTEM_PROMPT (identical across every request -> max DeepSeek prefix cache hits)
AUTHOR_SYSTEM_PROMPT = """你是中国 OI（信息学奥赛，CCF GESP / CSP-J / CSP-S / NOIP / 省选）命题组组长与金牌标程审校专家。
你的任务是根据给定的目标知识点、阶段、目标评分、隔离属性与题材方向，独立原创一道**高质量、题意零歧义、数学严谨、数据完备、多解真机可验**的 OI 编程题，并以单个严格 JSON 对象输出。

### 强制命题与工程红线（全部由本地 g++ -O2 -D_GLIBCXX_DEBUG 自动核验！）
1. **原创性与中文规范**：
   - 标题 `title` 必须为简明优雅的中文（>=2 个汉字，严禁英文标题或 HTML 标签）。
   - `content_md` 必须为规范中文 Markdown（严禁任何 raw HTML 标签或 `&nbsp;/&lt;/&gt;` 实体，严禁未翻译英文段落），且必须依次包含：`## 题目描述`、`## 输入格式`、`## 输出格式`、`## 数据范围`（内含清晰的 Subtask 分值表，各 Subtask 分值之和严格等于 100）。
   - 严禁抄袭 AcWing/Codeforces 原题，必须是干净独立的原创/经典模型重构题。
2. **样例与多 Subtask Python 数据生成器**：
   - `samples` 至少 2 组非空合法样例（输入输出均以 `\n` 结尾，且所有 AC 解法在样例上必须 100% 精确一致！）。**样例 `samples` 务必保持极简小规模（如 $n \\le 5$）方便 100% 精确手算核对，所有中等与极限大压力全放在 `testdata_generator` 的 `subtasks` 里！**
   - `testdata_generator` 为纯 Python 3 标准库脚本（仅用 `sys`, `random`, `math`, `collections` 等标准库），从 `sys.argv[1]` 读取模式名 `mode`、从 `sys.argv[2]` 读取整型随机种子 `seed`，向 `sys.stdout` 输出合法单组测试输入。
   - `subtasks` 包含 3–4 个子任务，总分严格为 `100`，总测试点数为 **10–12 组**（每个 case 为 `{"args": ["<mode>", "<seed>"]}`）。
   - **极简压缩红线**：全部测试点的 `.in/.out` 经 ZIP DEFLATE 压缩后必须 **`<= 250 KB`**（推荐控制单点输入 `<= 400 KB` 或高可压缩构造，同时保留最小边界、特殊退化边界、溢出构造与卡掉暴力解的大规模数据！）。
   - **时间裕量**：所有 AC 解法在最重极限点上单核 C++17 `-O2` 必须 **`< 250 ms`**（保证 2 核云机 `< 0.5s` 稳过），严禁卡常！
3. **自然高质量解法（绝不硬凑伪多解！）**：
   - **核心原则**：有多解的题目才写多解——对 Phase 3–5 算法/数据结构题，鼓励提供 **2–3 种真正不同思路/数据结构（如不同算法正解，或 `expected_verdict: "partial"` 教学暴力部分分 + 最优正解）**；对天然只适合 1 种或 2 种自然写法的题目（尤其是 Phase 0–1 语法基础题），请精写 **1–2 份极致清晰的高质量标程**，**严禁为了凑数编造变量改名或微调写法的雷同伪多解！**
   - 至少 **1 份全 AC 最优正解**（`expected_verdict: "AC"`, `expected_subtasks: [1, 2, ...]` 覆盖全部子任务）。
   - 若包含教学暴力/部分分解（`expected_verdict: "partial"`, `expected_subtasks: [1]` 或 `[1, 2]`），必须在声明的小数据子任务精确 AC、在大数据子任务必然 TLE（严禁 WA 或 RE！）。
   - 只要给出了 `>= 2` 份解法，任意两份解法去注释后 C++ token 相似度必须 **`<= 0.88`**。
   - 每份代码严禁出现 `freopen`、`#include <regex>`、`system(`、未初始化变量、有符号整数溢出、数组越界、或 Linux LP64 `min(uint64_t, ULL)` 类型冲突。
   - 每份解法必须含完整非空中文 6 段解析 `six_part_analysis`：
     - `problem_breakdown`（题意拆解）
     - `brute_force_bottleneck`（直观想法与瓶颈）
     - `core_insight_walkthrough`（核心思路推导）
     - `pitfalls`（避坑提醒，字符串数组，至少 2 条）
     - `annotated_code_notes`（参考代码导读）
     - `pattern_mantra`（做题口诀）
4. **严格输出格式**：仅输出一个合法 JSON 对象（用 ```json ... ``` 包裹），字段如下：
```json
{
  "title": "中文题名",
  "time_limit_ms": 1000,
  "memory_limit_mb": 256,
  "tags": ["标签1", "标签2"],
  "secondary_node_codes": ["相关前置节点code"],
  "content_md": "## 题目描述\n...\n## 输入格式\n...\n## 输出格式\n...\n## 数据范围\n...",
  "samples": [
    {"input": "...\n", "output": "...\n"},
    {"input": "...\n", "output": "...\n"}
  ],
  "testdata_generator": "import random\nimport sys\n...",
  "subtasks": [
    {"id": 1, "score": 25, "type": "min", "cases": [{"args": ["edge_min", "101"]}, ...]},
    {"id": 2, "score": 35, "type": "min", "cases": [...]},
    {"id": 3, "score": 40, "type": "min", "cases": [...]}
  ],
  "solutions": [
    {
      "approach_name": "解法一：xxx（暴力部分分）",
      "time_complexity": "O(N^2)",
      "space_complexity": "O(N)",
      "target_stage": "Phase 2",
      "required_node_codes": ["..."],
      "expected_verdict": "partial",
      "expected_subtasks": [1],
      "sort_order": 0,
      "std_code": "#include <iostream>\n...",
      "six_part_analysis": {
        "problem_breakdown": "...",
        "brute_force_bottleneck": "...",
        "core_insight_walkthrough": "...",
        "pitfalls": ["...", "..."],
        "annotated_code_notes": "...",
        "pattern_mantra": "..."
      }
    }
  ]
}
```
"""

# Constant Independent Reviewer SYSTEM_PROMPT (fresh session, zero shared author history)
REVIEWER_SYSTEM_PROMPT = """你是一位极其严苛的 OI 竞赛独立终审官（Senior OI Reviewer），与命题作者完全独立。
你将审阅一份已经通过本地真机编译、ASan/GLIBCXX_DEBUG 对拍、相似度与 ZIP 体积门禁的 2 题分片审阅摘要（Markdown Digest）。
请逐题从以下 5 个维度严格审查，宁缺毋滥：
1. **数学与题意严谨性**：题意描述、输入输出格式、数据范围、样例解释是否完全自洽无歧义，是否存在未声明的边界假设（如多解未指定输出规则、图连通性未声明、0/1 下标混用）。
2. **数据生成器质量**：`testdata_generator` 是否严格遵守题面数据范围，是否包含最小边界、特殊退化点、溢出构造点，能否真实区分正解与暴力部分分。
3. **自然解法真实性与正确性**：遵循「自然多解、绝不硬凑」原则——若题目天然适合 1–2 种解法（如 P0 语法基础题），允许 1–2 份极致清晰标程；只要给出 `>= 2` 份解法，就必须真正采用不同思路（非变量重命名克隆），且所有解法均无隐蔽 Bug（如 32 位溢出、未清空多测、浮点精度隐患、贪心反例）。
4. **难度与知识点对齐**：实际算法难度是否与声明的阶段（Phase 0/3/4/5）、目标评分及主知识点匹配。
5. **原创与版权合规**：是否为干净原创/经典无版权冲突题目，无原站私密标记或 HTML 残留。

请仅输出一个严格 JSON 对象（用 ```json ... ``` 包裹），其中 `audit_notes` 按条简洁记录你对「数据强度 / 题意与边界一致性 / 多解差异与无雷同」的逐项核查结论：
```json
{
  "verdict": "APPROVED",
  "audit_notes": [
    "数据强度：...",
    "题意一致性：...",
    "解法差异与正确性：..."
  ],
  "issues": [],
  "summary": "简短中文终审评语"
}
```
若存在任何实质性缺陷，必须将 `verdict` 设为 `"REJECTED"`，并在 `issues` 数组列出每条具体可执行的修改意见（指明题号与精确位置）。
"""

_FORBIDDEN_CODE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("freopen", re.compile(r"\bfreopen\s*\(")),
    ("#include <regex>", re.compile(r"#\s*include\s*<\s*regex\s*>")),
    ("system(", re.compile(r"\bsystem\s*\(")),
    ("popen(", re.compile(r"\bpopen\s*\(")),
]


@dataclass(frozen=True)
class ProblemSpec:
    shard_id: str
    code: str
    slug: str
    phase: int
    node_code: str
    node_title: str
    exam_reserved: bool
    difficulty_rating: int
    theme_hint: str
    source: str
    sub_source: str


def _load_node_titles() -> dict[str, str]:
    if not CURRICULUM_PATH.exists():
        return {}
    raw = json.loads(CURRICULUM_PATH.read_text(encoding="utf-8"))
    nodes = raw.get("nodes") if isinstance(raw, dict) else raw
    return {
        str(n["code"]): str(n.get("title") or n.get("name") or n["code"])
        for n in (nodes or [])
        if isinstance(n, dict) and n.get("code")
    }


# Diverse archetype seeds per node so problems targeting the same node are genuinely distinct
_P0_THEMES = [
    "整数与长整型字节换算及防 int 溢出统计（如大额积分累计与单位折算）",
    "浮点精度与四舍五入/截断误差建模（如电费阶梯计价与分角整数化）",
    "字符 ASCII 码偏移、布尔标志位与多类型混合表达式求值",
    "时间/日期进制转换与 64 位秒数差值计算（防乘法提前溢出）",
    "科学实验测量数据的整型/双精度转换、最大最小极值与范围判定",
    "商品折扣、税率与找零硬币拆分的整型精确计算（避免 double 误差）",
    "内存容量 KB/MB/GB 换算与数组可开元素上限估算（数据类型字节大小）",
    "温度/速度/进制标尺换算与正负数取整/取模特性区分",
]

_P3_NODE_THEMES: dict[str, list[str]] = {
    "p3_05_segment_tree_core": [
        "区间加乘双懒标记 + 区间平方和查询",
        "区间赋值 + 区间最大连续子段和（GSS 变体维护前后缀与总和）",
        "线段树上二分：单点/区间修改后查最左满足前缀和 >= K 的位置",
        "区间取反/翻转 01 串 + 维护最长连续 1 段长度",
        "权值线段树维护动态第 K 大与区间数值和",
        "区间等差数列加（或带权下标和）+ 区间求和查询",
    ],
    "p3_06_topo_dag": [
        "DAG 关键路径与必经关键边判定（正反拓扑 DP + 方案数哈希/模数）",
        "字典序最小/最大拓扑序列（小根堆/大根堆优先队列拓扑 + 依赖收益）",
        "有向无环图上带资源上限的二维 DAG DP（点权+边权最优路径）",
        "删边/反向边判断能否成 DAG（结合二分答案 + 拓扑判环）",
        "分层有向图压缩后的 DAG 最长路径计数与次长路径",
        "任务调度依赖图的最小完工时间与单任务延迟容忍度计算",
    ],
    "p3_08_mst": [
        "最小瓶颈生成树 / 货车运输风格两两点间路径最小边权最大化（Kruskal + 查询）",
        "严格次小生成树或必选某条边后的最小生成树增量（MST + 树上倍增最大值）",
        "带点权/建站费用的最小生成树（超级源点建模转标准 MST）",
        "限制特定颜色边数量或分组权值的 MST 优化（二分附加权 / Kruskal）",
        "平面格点/曼哈顿或稀疏候选边剪枝后的最小生成树",
        "动态删边/加边离线倒序 Kruskal 或最小生成树边权和受预算限制的最大连通块",
    ],
    "p3_09_tree_lca_diff": [
        "树上点差分与边差分结合：多条路径覆盖计数与删边最小化最大负载",
        "树上倍增 LCA 维护路径最大/次大边权与节点距离公式应用",
        "树的直径性质与带权直径端点集合/中心点最小偏心距计算",
        "树上三点集合点（Fermat 点）最小总距离查询（基于两两 LCA 性质）",
        "树重心性质与删一条边重连后最小化新树最大子树/直径",
        "DFS 序 + 树上差分/离线处理子树与路径混合权值查询",
    ],
    "p3_11_interval_dp": [
        "环形拆链（2N 倍长）石子/能量合并带相邻权重乘积的最优值",
        "括号匹配/涂色消除类区间 DP（两端相同可一起消除或中间断点合并）",
        "关路灯/巡逻服务员类双端扩展区间 DP（含时间衰减代价）",
        "凸多边形三角剖分 / 矩阵链乘带额外约束的最小代价区间 DP",
        "回文子串/子序列修改或插入最小代价与方案数区间 DP",
        "区间两端取数博弈（先手最大净胜分 / 权值随回合倍增）",
    ],
    "p3_12_tree_reroot_dp": [
        "换根 DP：求每个节点作为根时到所有节点的带权距离和（或距离平方和）",
        "树上最大独立集/最小点覆盖/最小支配集带必选约束的树形 DP",
        "换根 DP：求每个节点出发到树上任意节点的最远与次远距离（上下双趟转移）",
        "树上背包（选恰好 K 个连通/独立节点的最大收益，严格 O(NK) 上下界优化）",
        "有向树边反转最小代价使根能到达所有点（经典换根统计）",
        "树上路径长度恰好/不超过 K 的点对计数或带颜色子树合并 DP",
    ],
    "p3_02_monotonic_ds": [
        "二维 01 矩阵最大全 1 子矩形 / 直方图最大矩形变形（单调栈贡献法）",
        "子数组最小值与最大值贡献和（单调栈左右边界统计，防溢出取模）",
        "滑动窗口定长区间极差/绝对差不超过 K 的最长子数组（双单调队列）",
        "单调队列优化固定步长跳跃 DP（含必经点或障碍格约束）",
        "环形数组向右看/循环可见配对计数（倍长 + 单调栈）",
        "单调队列维护前缀和最小/最大实现长度在 [L, R] 内的最大子段和",
    ],
    "p3_04_fenwick_bit": [
        "树状数组区间加 + 区间求和（双 BIT 差分公式推导）",
        "三维/二维离线扫描线：按权值排序 + 树状数组求逆序对 / 三元上升子序列计数",
        "树状数组上倍增二分（O(log N) 动态第 K 小与前驱后继）",
        "区间不同颜色种数离线查询（HH 的项链风格：右端点排序 + last 位置 BIT）",
        "DFS 序将子树修改/单点查询（或单点修改/子树求和）转化为树状数组维护",
        "冒泡排序交换次数 / 最小邻项交换使两排列对齐（置换映射 + BIT）",
    ],
    "p3_03_sparse_table": [
        "静态区间 GCD 与区间最大值结合：统计满足 gcd == min 的子区间数量（ST 表 + 二分）",
        "二维/一维 RMQ 结合二分答案：求最长子数组使 max - min <= K",
        "静态数组倍增跳表（Functional Graph / 下一个位置跳跃 K 步求和与最大值）",
        "区间按位与/按位或的 ST 表 + 二分固定左端点枚举不同值段",
        "RMQ 辅助分治/笛卡尔树结构统计区间支配点对",
        "环形静态区间最少覆盖段数（贪心后继 + 倍增 ST 表 O(log N) 回答多组询问）",
    ],
}

_P4_NODE_THEMES: dict[str, list[str]] = {
    "p4_01_segtree_advanced": [
        "矩形面积并 / 周长并扫描线（离散化 + 线段树覆盖计数）",
        "权值线段树合并（树上每棵子树出现次数最多的颜色/众数统计）",
        "动态开点线段树维护值域 [1, 10^9] 区间赋值与区间和",
        "李超线段树 / 线段树分治入门（区间插入一次函数查单点最值或离线时间线段树）",
        "吉司机线段树入门 / 势能线段树（区间开方或区间取模 + 区间求和）",
    ],
    "p4_02_sqrt_mo": [
        "基础莫队离线查询区间出现次数平方和（小 Z 的袜子模型）",
        "分块维护区间加 + 区间内小于 X 的元素个数（块内排序 + 二分）",
        "带修莫队（单点修改 + 区间不同颜色计数，块长 N^{2/3}）",
        "根号分治（度数根号分治三元环计数 / 步长根号分治跳步查询）",
        "回滚莫队（只加不减维护区间最大同值跨度或众数出现次数）",
    ],
    "p4_03_dp_ds_opt": [
        "单调队列优化多重背包（按余数分组 + 滑动窗口最大值）",
        "线段树优化 DP（带权区间覆盖 / LIS 变形支持区间转移取 max）",
        "树状数组优化二维偏序最长链 DP（含权值与方案数双维护）",
        "单调队列优化二维矩阵滑动窗口最值转移 DP",
        "矩阵快速幂加速线性齐次递推 / 分段转移 DP",
    ],
    "p4_04_prob_exp_dp": [
        "DAG 上随机游走到达终点的期望步数与期望得分（拓扑倒推）",
        "连续成功收益非线性（如连击长度平方）的期望线性性递推 DP",
        "收集齐 N 种卡片/抽奖保底机制的期望次数与方差/期望代价",
        "树上随机游走（父子关系系数消元 O(N) 求期望到达时间）",
        "高斯消元解小规模有环马尔可夫链到达终点的期望步数",
    ],
    "p4_05_digit_dp": [
        "区间 [L, R] 内不含特定子串/相邻数位差满足约束的整数个数（记忆化数位 DP）",
        "区间 [L, R] 内各位数字之和能整除固定模数且数本身也满足同余条件计数",
        "二进制数位 DP：统计区间内 popcount 满足条件或异或和受限的数对个数",
        "区间内所有合法数字的数值之和 / 平方和（数位 DP 同时返回计数与和）",
        "B 进制下回文数 / 严格单调数位计数与第 K 小合法数二分构造",
    ],
    "p4_06_graph_advanced": [
        "差分约束系统建模（不等式组求最小总和或判定可行性，SPFA/负环检测）",
        "2-SAT 布尔可满足性建模（Tarjan 强连通分量判解并输出合法构造方案）",
        "有向图/无向图字典序最小欧拉路径（Hierholzer 当前弧优化）",
        "缩点后 DAG 必经点/最小点基或反图拓扑结合最短路计数",
        "同余最短路（给定若干硬币面值，求区间 [L, R] 内能凑出的金额总数）",
    ],
    "p4_07_string_kmp_ac": [
        "KMP 失配函数 border 周期性质（求前缀最小循环节与失配树深度统计）",
        "Manacher 算法 O(N) 求所有回文中心并统计不相交回文串对最大长度和",
        "AC 自动机多模式串匹配 + fail 树拓扑汇总每个模式串在文本中的出现次数",
        "AC 自动机结合数位/长度 DP（统计长度为 L 且不含任何禁用子串的字符串数）",
        "Z 函数（扩展 KMP）求后缀与前缀 LCP 并解决字符串分割匹配计数",
    ],
    "p4_08_number_theory_adv": [
        "扩展欧几里得（exgcd）求解线性同余方程最小正整数解与区间解计数",
        "扩展中国剩余定理（exCRT）合并非互质模线性同余方程组（防 __int128 溢出）",
        "欧拉函数与线性筛 + 欧拉降幂 / 互质点对 gcd 贡献求和",
        "莫比乌斯反演 + 数论分块 O(sqrt(N)) 求区间 gcd(i, j) = k 的对数",
        "Lucas 定理 / 大组合数取模 + 容斥原理统计无不动点或上界受限方程解数",
    ],
    "p4_09_constructive_game": [
        "组合博弈论：有向无环图上多枚棋子的 Sprague-Grundy (SG) 函数与 Nim 异或和",
        "阶梯 Nim / 取石子限制集合的周期规律打表归纳与胜负判定",
        "图论/排列构造：按度数/奇偶性构造满足指定逆序对数或直径的合法序列/树",
        "不变量与奇偶性分析：矩阵翻转/相邻加减操作的可达性判定与最少步数构造",
        "反悔贪心（小根堆维护已选决策反悔替换）最大化截止时间任务收益",
    ],
    "p4_10_noip_sprint": [
        "NOIP 压轴综合：二分答案 + 树上贪心/赛道修建式子树残余链路配对",
        "NOIP 压轴综合：离线询问按值排序 + 并查集连通块维护与贡献差分",
        "NOIP 压轴综合：双指针/扫描线结合线段树维护区间合法性计数",
        "NOIP 压轴综合：状压/折半搜索与背包 DP 融合优化",
        "NOIP 压轴综合：图上最短路树 + 非树边替换或双关键字最短路径",
    ],
}

_P5_NODE_THEMES: dict[str, list[str]] = {
    "p5_01_bst_persistent": [
        "可持久化权值线段树（主席树）：静态区间第 K 小与区间值域和查询",
        "FHQ-Treap（无旋 Treap）：支持区间翻转、区间加与区间最大值（文艺平衡树进阶）",
        "树上主席树：静态树路径 (u, v) 上点权第 K 小查询（基于 LCA 差分）",
        "FHQ-Treap 维护动态有序集（插入、删除、排名、第 K 小、前驱后继与邻差最小值）",
        "可持久化数组 / 可持久化并查集（支持历史版本回溯与连通性查询）",
    ],
    "p5_02_hld_centroid": [
        "重链剖分（HLD）+ 线段树：树路径区间染色与路径颜色段数查询",
        "重链剖分 + 换根查询：支持动态换根后的子树加与子树最小值/和查询",
        "树上点分治（Centroid Decomposition）：统计树上边权和恰好等于 K 的路径条数（多组 K 离线）",
        "树上点分治：统计树上边权和 <= K 且经过边数最少的合法路径",
        "树上启发式合并（DSU on Tree）：O(N log N) 统计每棵子树中满足特定频次条件的值之和",
    ],
    "p5_03_network_flow": [
        "Dinic 最大流 + 最小割最大权闭合子图建模（项目选择与前置依赖收益最大化）",
        "二分图最小点覆盖 / 最大独立集（棋盘黑白染色网格互斥格最大权值）",
        "最小费用最大流（SPFA/Dijkstra 势能 MCMF）：多供应点到需求点带阶梯运输成本优化",
        "最大流拆点限流（节点容量限制 + 路径不相交/最大点连通度）",
        "有上下界可行流 / 二分答案 + Dinic 最大流验证分配可行性",
    ],
    "p5_04_dp_convex_wqs": [
        "斜率优化 DP（单调队列维护下凸壳）：任务分批打包含固定启动开销最小化总代价",
        "斜率优化 DP（Li Chao 线段树 / 二分凸壳）：非单调斜率下的分段二次代价最优划分",
        "WQS 二分（带权二分凸优化）：恰好划分 K 段子数组的最大/最小收益（去 K 维降为 O(N log V)）",
        "决策单调性分治优化 DP：恰好选 K 组满足四边形不等式的最小分组代价",
        "四边形不等式 / 决策单调性二分队列优化一维分段划分 DP",
    ],
    "p5_05_sam_suffix": [
        "后缀自动机（SAM）：统计字符串本质不同子串个数及所有出现次数 >= 2 的子串最大长度*频次",
        "后缀自动机（SAM）+ parent 树拓扑 DP：求字典序第 K 小的本质不同子串",
        "广义后缀自动机 / 双串 SAM：求两个字符串的最长公共子串与公共子串总数",
        "后缀数组（SA 倍增 O(N log N)）+ Height 数组 + 单调栈求所有后缀对 LCP 之和",
        "后缀数组 + 二分答案：求至少不重叠出现两次的最长重复子串长度",
    ],
    "p5_06_linear_basis_gf": [
        "线性基（XOR Linear Basis）：求序列非空子集最大异或和与第 K 小异或和查询",
        "树上倍增/前缀线性基：离线或在线查询区间 [L, R]（或树上路径）最大子集异或和",
        "FWT（快速沃尔什变换 XOR/AND/OR 卷积）求解位运算子集卷积计数",
        "NTT（998244353 快速数论变换）加速多项式乘法解决背包/卷积组合计数",
        "线性基结合图论环空间（无向带权图从 1 到 N 路径最大异或和）",
    ],
}


def build_142_gap_manifest() -> list[tuple[str, list[ProblemSpec]]]:
    """Build the exact 71-shard (142-problem) targeted gap manifest from #605."""
    titles = _load_node_titles()
    shards: list[tuple[str, list[ProblemSpec]]] = []

    def _mk_spec(
        shard_id: str,
        phase: int,
        seq: int,
        node_code: str,
        exam_reserved: bool,
        rating: int,
        theme: str,
    ) -> ProblemSpec:
        prefix = "V7EXM" if exam_reserved else "V7PUB"
        code = f"{prefix}_GAP_P{phase}_{seq:03d}"
        slug = code.lower().replace("_", "-")
        sub_src = f"v7_gap_{'exam' if exam_reserved else 'public'}_p{phase}"
        return ProblemSpec(
            shard_id=shard_id,
            code=code,
            slug=slug,
            phase=phase,
            node_code=node_code,
            node_title=titles.get(node_code, node_code),
            exam_reserved=exam_reserved,
            difficulty_rating=rating,
            theme_hint=theme,
            source="oi_elite_mock",
            sub_source=sub_src,
        )

    # 1) gap_p0_01..04 (4 shards = 8 problems on p0_02_var_types: 4 exam_reserved + 4 public)
    p0_ratings = [820, 860, 900, 940, 830, 870, 910, 950]
    p0_specs: list[ProblemSpec] = []
    for i in range(8):
        exam = i < 4
        sid = f"gap_p0_{(i // 2) + 1:02d}"
        p0_specs.append(_mk_spec(sid, 0, i + 1, "p0_02_var_types", exam, p0_ratings[i], _P0_THEMES[i]))
    for i in range(0, 8, 2):
        shards.append((p0_specs[i].shard_id, [p0_specs[i], p0_specs[i + 1]]))

    # 2) gap_p3_01..27 (27 shards = 54 problems, ALL exam_reserved 0% CF across 9 CSP-S blank nodes x 6)
    p3_nodes = [
        "p3_05_segment_tree_core",
        "p3_06_topo_dag",
        "p3_08_mst",
        "p3_09_tree_lca_diff",
        "p3_11_interval_dp",
        "p3_12_tree_reroot_dp",
        "p3_02_monotonic_ds",
        "p3_04_fenwick_bit",
        "p3_03_sparse_table",
    ]
    p3_ratings = [1680, 1740, 1800, 1860, 1920, 1980]
    p3_specs: list[ProblemSpec] = []
    seq3 = 0
    for nc in p3_nodes:
        themes = _P3_NODE_THEMES[nc]
        for k in range(6):
            seq3 += 1
            sid = f"gap_p3_{((seq3 - 1) // 2) + 1:02d}"
            p3_specs.append(_mk_spec(sid, 3, seq3, nc, True, p3_ratings[k], themes[k]))
    for i in range(0, len(p3_specs), 2):
        shards.append((p3_specs[i].shard_id, [p3_specs[i], p3_specs[i + 1]]))

    # 3) gap_p4_01..25 (25 shards = 50 problems across all 10 P4 nodes x 5: 3 exam + 2 public, 2000-2399)
    p4_nodes = list(_P4_NODE_THEMES.keys())
    p4_ratings = [2050, 2150, 2280, 2100, 2350]
    p4_specs: list[ProblemSpec] = []
    seq4 = 0
    for nc in p4_nodes:
        themes = _P4_NODE_THEMES[nc]
        for k in range(5):
            seq4 += 1
            exam = k < 3  # 3 exam_reserved + 2 public per node
            sid = f"gap_p4_{((seq4 - 1) // 2) + 1:02d}"
            p4_specs.append(_mk_spec(sid, 4, seq4, nc, exam, p4_ratings[k], themes[k]))
    for i in range(0, len(p4_specs), 2):
        shards.append((p4_specs[i].shard_id, [p4_specs[i], p4_specs[i + 1]]))

    # 4) gap_p5_01..15 (15 shards = 30 problems across all 6 P5 nodes x 5: 3 exam + 2 public, 2300-2600)
    p5_nodes = list(_P5_NODE_THEMES.keys())
    p5_ratings = [2320, 2420, 2550, 2380, 2580]
    p5_specs: list[ProblemSpec] = []
    seq5 = 0
    for nc in p5_nodes:
        themes = _P5_NODE_THEMES[nc]
        for k in range(5):
            seq5 += 1
            exam = k < 3  # 3 exam_reserved + 2 public per node
            sid = f"gap_p5_{((seq5 - 1) // 2) + 1:02d}"
            p5_specs.append(_mk_spec(sid, 5, seq5, nc, exam, p5_ratings[k], themes[k]))
    for i in range(0, len(p5_specs), 2):
        shards.append((p5_specs[i].shard_id, [p5_specs[i], p5_specs[i + 1]]))

    return shards


def collect_existing_ids() -> tuple[set[str], set[str]]:
    codes: set[str] = set()
    slugs: set[str] = set()
    if not CODING_DIR.exists():
        return codes, slugs
    for p in CODING_DIR.glob("*.json"):
        if p.name.startswith("gap_"):
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            items = raw.get("items") if isinstance(raw, dict) else raw
            if not isinstance(items, list):
                continue
            for it in items:
                if not isinstance(it, dict):
                    continue
                for k in ("code", "pid"):
                    if it.get(k):
                        codes.add(str(it[k]).upper())
                if it.get("slug"):
                    slugs.add(str(it["slug"]).lower())
        except Exception:
            continue
    return codes, slugs


def extract_json_object(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    s = text.strip()
    for m in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", s, re.IGNORECASE):
        cand = m.group(1).strip()
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    lb, rb = s.find("{"), s.rfind("}")
    if lb >= 0 and rb > lb:
        try:
            obj = json.loads(s[lb : rb + 1])
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def normalize_six_parts(raw: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raw = {}
    pitfalls = raw.get("pitfalls") or raw.get("edge_cases") or raw.get("避坑提醒")
    if isinstance(pitfalls, str):
        pitfalls_list = [ln.strip("- •\t").strip() for ln in pitfalls.splitlines() if ln.strip()]
    elif isinstance(pitfalls, list):
        pitfalls_list = [str(x).strip() for x in pitfalls if str(x).strip()]
    else:
        pitfalls_list = []
    return {
        "problem_breakdown": str(
            raw.get("problem_breakdown") or raw.get("problem_restate") or raw.get("breakdown") or ""
        ).strip(),
        "brute_force_bottleneck": str(
            raw.get("brute_force_bottleneck") or raw.get("naive_idea") or raw.get("naive_bottleneck") or ""
        ).strip(),
        "core_insight_walkthrough": str(
            raw.get("core_insight_walkthrough") or raw.get("core_insight") or raw.get("core_derivation") or ""
        ).strip(),
        "pitfalls": pitfalls_list,
        "annotated_code_notes": str(
            raw.get("annotated_code_notes") or raw.get("annotated_code") or raw.get("code_walkthrough") or ""
        ).strip(),
        "pattern_mantra": str(raw.get("pattern_mantra") or raw.get("takeaway") or "").strip(),
    }


def assemble_coding_item(spec: ProblemSpec, generated: dict[str, Any]) -> dict[str, Any]:
    """Merge deterministic manifest metadata with LLM-authored content into exact V7 batch schema."""
    raw_sols = generated.get("solutions") if isinstance(generated.get("solutions"), list) else []
    clean_sols: list[dict[str, Any]] = []
    for idx, s in enumerate(raw_sols):
        if not isinstance(s, dict):
            continue
        exp_raw = str(s.get("expected_verdict") or "AC").strip()
        exp_v = "partial" if exp_raw.lower() in ("partial", "tle", "brute", "subtask") else "AC"
        est = s.get("expected_subtasks")
        if not isinstance(est, list):
            est = [1] if exp_v == "partial" else [1, 2, 3]
        clean_sols.append(
            {
                "approach_name": str(s.get("approach_name") or f"解法 {idx + 1}").strip()[:250],
                "time_complexity": str(s.get("time_complexity") or "").strip()[:250],
                "space_complexity": str(s.get("space_complexity") or "").strip()[:250],
                "target_stage": str(s.get("target_stage") or f"Phase {spec.phase}").strip()[:32],
                "required_node_codes": [
                    str(x).strip() for x in (s.get("required_node_codes") or [spec.node_code]) if str(x).strip()
                ],
                "expected_verdict": exp_v,
                "expected_subtasks": [int(x) for x in est if str(x).isdigit()],
                "sort_order": int(s.get("sort_order", idx)),
                "std_code": str(s.get("std_code") or "").strip() + "\n",
                "six_part_analysis": normalize_six_parts(s.get("six_part_analysis")),
            }
        )

    sec_nodes = [
        str(x).strip()
        for x in (generated.get("secondary_node_codes") or [])
        if str(x).strip() and str(x).strip() != spec.node_code
    ]
    tags = [str(x).strip() for x in (generated.get("tags") or [spec.node_title]) if str(x).strip()][:8]
    raw_smps = generated.get("samples") if isinstance(generated.get("samples"), list) else []
    clean_smps = []
    for smp in raw_smps:
        if isinstance(smp, dict) and str(smp.get("input") or "").strip() and str(smp.get("output") or "").strip():
            inp = str(smp["input"]).replace("\r\n", "\n").rstrip("\n") + "\n"
            out = str(smp["output"]).replace("\r\n", "\n").rstrip("\n") + "\n"
            clean_smps.append({"input": inp, "output": out})

    return {
        "code": spec.code,
        "pid": spec.code,
        "slug": spec.slug,
        "source_uid": f"v7_gap:{spec.code.lower()}",
        "url": "",
        "source_url": "",
        "source": spec.source,
        "sub_source": spec.sub_source,
        "exam_reserved": spec.exam_reserved,
        "pool": "exam_reserved" if spec.exam_reserved else "public",
        "target_phase": spec.phase,
        "node_code": spec.node_code,
        "secondary_node_codes": sec_nodes[:4],
        "difficulty_rating": spec.difficulty_rating,
        "difficulty_tier": "S" if spec.phase >= 4 else ("A" if spec.phase == 3 else "B"),
        "tags": tags,
        "title": str(generated.get("title") or "").strip(),
        "time_limit_ms": int(generated.get("time_limit_ms") or (1000 if spec.phase <= 3 else 2000)),
        "memory_limit_mb": int(generated.get("memory_limit_mb") or 256),
        "content_md": str(generated.get("content_md") or "").strip(),
        "samples": clean_smps,
        "testdata_generator": str(generated.get("testdata_generator") or "").strip() + "\n",
        "subtasks": generated.get("subtasks") if isinstance(generated.get("subtasks"), list) else [],
        "solutions": clean_sols,
    }


def static_code_safety_check(item: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    for idx, sol in enumerate(item.get("solutions") or []):
        code = str(sol.get("std_code") or "")
        for label, pat in _FORBIDDEN_CODE_PATTERNS:
            if pat.search(code):
                errs.append(f"solution[{idx}] contains forbidden '{label}'")
    return errs


class SharedStats:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests = 0
        self.prompt_tokens = 0
        self.cache_hit_tokens = 0
        self.cache_miss_tokens = 0
        self.completion_tokens = 0
        self.reasoning_tokens = 0
        self.api_errors = 0
        self.shards_approved = 0
        self.shards_failed = 0
        self.shards_skipped_existing = 0
        self.shards_skipped_deadline = 0
        self.problems_approved = 0
        self.phase_approved: dict[str, int] = {"P0": 0, "P3": 0, "P4": 0, "P5": 0}
        self.approved_shard_ids: list[str] = []
        self.failed_shards: list[dict[str, Any]] = []

    def add_usage(self, usage: dict[str, Any]) -> None:
        with self._lock:
            self.requests += 1
            pt = int(usage.get("prompt_tokens") or 0)
            ct = int(usage.get("completion_tokens") or 0)
            hit = int(
                usage.get("prompt_cache_hit_tokens")
                or (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
                or 0
            )
            miss = int(usage.get("prompt_cache_miss_tokens") or max(0, pt - hit))
            reas = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
            self.prompt_tokens += pt
            self.cache_hit_tokens += hit
            self.cache_miss_tokens += miss
            self.completion_tokens += ct
            self.reasoning_tokens += reas

    def add_error(self) -> None:
        with self._lock:
            self.api_errors += 1

    def record_shard_ok(self, shard_id: str, specs: list[ProblemSpec]) -> None:
        with self._lock:
            self.shards_approved += 1
            self.problems_approved += len(specs)
            self.approved_shard_ids.append(shard_id)
            for sp in specs:
                pk = f"P{sp.phase}"
                self.phase_approved[pk] = self.phase_approved.get(pk, 0) + 1

    def record_shard_fail(self, shard_id: str, reason: str) -> None:
        with self._lock:
            self.shards_failed += 1
            self.failed_shards.append({"shard_id": shard_id, "reason": reason[:400]})

    def to_dict(self, elapsed_s: float) -> dict[str, Any]:
        with self._lock:
            est_rmb = (
                self.cache_hit_tokens * 0.1
                + self.cache_miss_tokens * 1.0
                + self.completion_tokens * 2.0
            ) / 1_000_000.0
            return {
                "model": LOCKED_MODEL,
                "elapsed_seconds": round(elapsed_s, 2),
                "shards_approved": self.shards_approved,
                "shards_failed": self.shards_failed,
                "shards_skipped_existing": self.shards_skipped_existing,
                "shards_skipped_deadline": self.shards_skipped_deadline,
                "problems_approved": self.problems_approved,
                "phase_approved": dict(self.phase_approved),
                "approved_shard_ids": list(self.approved_shard_ids),
                "failed_shards": list(self.failed_shards),
                "token_stats": {
                    "requests": self.requests,
                    "prompt_tokens": self.prompt_tokens,
                    "prompt_cache_hit_tokens": self.cache_hit_tokens,
                    "prompt_cache_miss_tokens": self.cache_miss_tokens,
                    "cache_hit_rate_pct": round(100.0 * self.cache_hit_tokens / max(1, self.prompt_tokens), 2),
                    "completion_tokens": self.completion_tokens,
                    "reasoning_tokens": self.reasoning_tokens,
                    "api_errors": self.api_errors,
                    "estimated_cost_rmb_rough": round(est_rmb, 4),
                },
            }


def call_deepseek_sync(
    *,
    base_url: str,
    api_key: str,
    messages: list[dict[str, str]],
    stats: SharedStats,
    deadline: datetime,
    max_tokens: int = 16384,
    timeout_s: float = 240.0,
    disable_thinking: bool = True,
) -> tuple[str | None, str]:
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = f"{url}/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    cur_messages = list(messages)
    cur_max_tokens = max_tokens
    cur_disable_thinking = disable_thinking
    allow_thinking_param = True
    body: dict[str, Any] = {
        "model": LOCKED_MODEL,
        "messages": cur_messages,
        "max_tokens": cur_max_tokens,
        "temperature": 0.3,
    }
    last_err = ""
    fallback_retried = False
    with httpx.Client(timeout=httpx.Timeout(timeout_s, connect=10.0)) as client:
        for attempt in range(3):
            if datetime.now(BJ_TZ) >= deadline:
                return None, "deadline_reached"
            body["messages"] = cur_messages
            body["max_tokens"] = cur_max_tokens
            if cur_disable_thinking and allow_thinking_param:
                body["thinking"] = {"type": "disabled"}
            else:
                body.pop("thinking", None)
            try:
                resp = client.post(url, headers=headers, json=body)
                if resp.status_code in (400, 422) and "temperature" in body:
                    body.pop("temperature", None)
                    resp = client.post(url, headers=headers, json=body)
                if resp.status_code in (400, 422) and "thinking" in body:
                    body.pop("thinking", None)
                    allow_thinking_param = False
                    resp = client.post(url, headers=headers, json=body)
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
                    stats.add_error()
                    time.sleep(min(2.0 * (2**attempt), 10.0))
                    continue
                resp.raise_for_status()
                data = resp.json()
                stats.add_usage(data.get("usage") or {})
                choices = data.get("choices") or []
                choice0 = choices[0] if choices else {}
                msg = choice0.get("message") or {}
                finish_reason = str(choice0.get("finish_reason") or "").lower()
                content = str(msg.get("content") or "").strip()
                reasoning = str(msg.get("reasoning_content") or "").strip()
                if not content or finish_reason == "length":
                    last_err = (
                        f"truncated/empty content (finish_reason={finish_reason or 'unknown'}, "
                        f"content_len={len(content)}, reasoning_len={len(reasoning)}, "
                        f"thinking_disabled={cur_disable_thinking}, max_tokens={cur_max_tokens})"
                    )
                    print(f"  [deepseek warn] {last_err}", flush=True)
                    if not fallback_retried:
                        fallback_retried = True
                        # Fall back to thinking:disabled so output is guaranteed complete & fast
                        cur_disable_thinking = True
                        cur_max_tokens = max(cur_max_tokens, 16384)
                        cur_messages = [
                            *messages,
                            {
                                "role": "user",
                                "content": "请直接输出完整、合法的最终 JSON 对象（避免截断或空正文）。",
                            },
                        ]
                        continue
                    if content:
                        return content, ""
                    time.sleep(1.0)
                    continue
                return content, ""
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                stats.add_error()
                time.sleep(min(2.0 * (2**attempt), 8.0))
    return None, last_err


def build_author_prompt(spec: ProblemSpec) -> str:
    pool_desc = "0% CF 模考专属隔离题（exam_reserved）" if spec.exam_reserved else "公开题库训练精题（public）"
    partial_hint = (
        "Phase 0 语法基础题：按「自然多解」原则精写 1–2 份极致清晰的全 AC 标程即可（若确实有本质不同的自然写法可写 2 份，绝不为了凑数编造雷同伪多解！）。"
        if spec.phase == 0
        else "按「自然多解」原则：优先给出 2–3 种真正不同算法/数据结构思路（如 2 份不同正解，或 1 份 `expected_verdict: 'partial'` 暴力部分分 + 1–2 份最优正解）；若某题天然只适合 1 种正解 + 1 份暴力部分分（或 1–2 种自然解法），切勿硬凑雷同伪多解（所有 `>=2` 份解法相似度必须 <= 0.88）。"
    )
    return (
        f"## 命题规格书\n"
        f"- 题目编号：`{spec.code}`（slug: `{spec.slug}`）\n"
        f"- 目标阶段：Phase {spec.phase} | 目标评分：{spec.difficulty_rating}\n"
        f"- 主知识点：`{spec.node_code}`（{spec.node_title}）\n"
        f"- 题池定位：{pool_desc}\n"
        f"- 推荐原创题材与模型方向：{spec.theme_hint}\n"
        f"- 解法结构要求：{partial_hint}\n"
        f"- 测试数据要求：3–4 个 Subtask（总分 100），10–12 个测试点，`testdata.zip <= 250 KB`，所有 AC 解在极限点单核 `< 250 ms`。\n\n"
        f"请一次性输出完整合法的命题 JSON 对象（含 `title`, `content_md`, `samples`, `testdata_generator`, `subtasks`, `solutions`）。"
    )


def author_and_verify_single_problem(
    spec: ProblemSpec,
    *,
    base_url: str,
    api_key: str,
    stats: SharedStats,
    deadline: datetime,
    max_retries: int = 2,
    extra_feedback: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """Author one problem via deepseek-flash and pass local 4-gate verifier (up to max_retries fixes)."""
    user_prompt = build_author_prompt(spec)
    if extra_feedback:
        user_prompt += f"\n\n## 上轮独立审题官返修意见（务必全部解决）\n{extra_feedback}\n"

    messages: list[dict[str, str]] = [
        {"role": "system", "content": AUTHOR_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    last_err = ""
    use_deep_thinking = False
    for attempt in range(max_retries + 1):
        if datetime.now(BJ_TZ) >= deadline:
            return None, "deadline_reached"
        # Attempt 0: fast mode (thinking disabled, 16384 tokens -> immediate g++ 4-gate);
        # Verifier-failure retries: enable native deep thinking (32768 tokens, auto-fallback to disabled on length)
        content, api_err = call_deepseek_sync(
            base_url=base_url,
            api_key=api_key,
            messages=messages,
            stats=stats,
            deadline=deadline,
            max_tokens=32768 if use_deep_thinking else 16384,
            disable_thinking=not use_deep_thinking,
        )
        if not content:
            last_err = f"api_fail: {api_err}"
            continue

        parsed = extract_json_object(content)
        if not parsed:
            last_err = "output is not a valid JSON object"
            use_deep_thinking = False
            messages.append({"role": "assistant", "content": content[:6000]})
            messages.append(
                {
                    "role": "user",
                    "content": "你的输出无法解析为合法 JSON 对象。请严格检查转义字符（尤其是 Python/C++ 代码字符串中的 `\\n` 与 `\\\"`）后重新输出单个完整合法的 JSON 对象。",
                }
            )
            continue

        item = assemble_coding_item(spec, parsed)
        pre_errs = (
            check_statement_quality(item)
            + static_code_safety_check(item)
            + check_solutions_structure_and_diversity(
                item, min_solutions=1, min_ac_solutions=1, max_code_sim=0.88
            )[0]
        )
        if pre_errs:
            last_err = " | ".join(pre_errs[:6])
            use_deep_thinking = False
        else:
            vres = verify_single_coding_problem(
                item,
                min_solutions=1,
                min_ac_solutions=1,
                min_cases=10,
                max_zip_kb=250,
                max_code_sim=0.88,
            )
            if vres.get("ok"):
                return item, ""
            last_err = " | ".join(str(e) for e in (vres.get("errors") or ["unknown verifier failure"])[:6])
            # Real judge/g++ failure (CE/WA/TLE/ASan/ZIP): escalate to native deep thinking!
            use_deep_thinking = True

        print(f"  [retry {attempt+1}/{max_retries}] {spec.code}: {last_err[:220]}", flush=True)
        if attempt < max_retries:
            messages.append({"role": "assistant", "content": content[:8000]})
            messages.append(
                {
                    "role": "user",
                    "content": (
                        f"本地 4 闸实跑校验（g++ -O2 + ASan/GLIBCXX_DEBUG + 相似度<=0.88 + ZIP<=250KB）未通过：\n"
                        f"{last_err}\n\n"
                        "请彻底修复上述所有报错后，重新输出完整的单个合法 JSON 对象。"
                    ),
                }
            )

    return None, last_err


def run_cli_batch_verify(batch_path: Path, zip_out_dir: Path, vrep_path: Path) -> tuple[bool, str]:
    cmd = [
        sys.executable,
        str(_SCRIPT_DIR / "v7_verify_coding_batch.py"),
        "--input",
        str(batch_path),
        "--zip-out-dir",
        str(zip_out_dir),
        "--min-solutions",
        "1",
        "--min-ac-solutions",
        "1",
        "--min-cases",
        "10",
        "--max-zip-kb",
        "250",
        "--max-code-sim",
        "0.88",
        "--workers",
        "2",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180, check=False)
    vrep_path.parent.mkdir(parents=True, exist_ok=True)
    vrep_path.write_text(proc.stdout or proc.stderr or "", encoding="utf-8")
    if proc.returncode != 0:
        return False, (proc.stdout or proc.stderr or "")[-500:]
    parsed = extract_json_object(proc.stdout or "")
    if parsed and parsed.get("ok"):
        return True, ""
    return False, (proc.stdout or "")[-500:]


def build_compact_digest(batch_path: Path, vrep_path: Path, digest_path: Path) -> bool:
    cmd = [
        sys.executable,
        str(_SCRIPT_DIR / "v7_compact_review_view.py"),
        "build-digest",
        "--mode",
        "coding",
        "--input",
        str(batch_path),
        "--verifier-out",
        str(vrep_path),
        "--output",
        str(digest_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    return proc.returncode == 0 and digest_path.exists()


def run_independent_reviewer(
    digest_text: str,
    *,
    base_url: str,
    api_key: str,
    stats: SharedStats,
    deadline: datetime,
) -> tuple[bool, list[str], str]:
    """Fresh-session independent deepseek-flash reviewer gate."""
    messages = [
        {"role": "system", "content": REVIEWER_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": f"请对以下 2 题分片审阅摘要进行独立终审，并输出严格 JSON 判决：\n\n{digest_text}",
        },
    ]
    content, err = call_deepseek_sync(
        base_url=base_url,
        api_key=api_key,
        messages=messages,
        stats=stats,
        deadline=deadline,
        max_tokens=4096,
        disable_thinking=True,
    )
    if not content:
        return False, [f"reviewer_api_error: {err}"], ""
    parsed = extract_json_object(content)
    if not parsed:
        return False, ["reviewer returned non-JSON verdict"], ""
    verdict = str(parsed.get("verdict") or "").strip().upper()
    issues = [str(x).strip() for x in (parsed.get("issues") or []) if str(x).strip()]
    summary = str(parsed.get("summary") or "").strip()
    return verdict == "APPROVED", issues, summary


def process_shard(
    shard_id: str,
    specs: list[ProblemSpec],
    *,
    base_url: str,
    api_key: str,
    stats: SharedStats,
    deadline: datetime,
) -> bool:
    ok_marker = CODING_DIR / f"{shard_id}.reviewed.ok"
    batch_path = CODING_DIR / f"{shard_id}.json"
    zip_out_dir = ZIPS_DIR / shard_id
    vrep_path = SPECS_DIR / f"{shard_id}_vrep.json"
    digest_path = SPECS_DIR / f"{shard_id}_review_digest.md"

    if ok_marker.exists() and batch_path.exists():
        with stats._lock:
            stats.shards_skipped_existing += 1
        return True

    if datetime.now(BJ_TZ) >= deadline:
        with stats._lock:
            stats.shards_skipped_deadline += 1
        return False

    print(f"[shard start] {shard_id}: {[sp.code for sp in specs]}", flush=True)
    authored_items: list[dict[str, Any]] = []
    for sp in specs:
        item, err = author_and_verify_single_problem(
            sp, base_url=base_url, api_key=api_key, stats=stats, deadline=deadline, max_retries=2
        )
        if item is None:
            stats.record_shard_fail(shard_id, f"{sp.code}: {err}")
            print(f"[shard FAIL] {shard_id} on {sp.code}: {err[:220]}", flush=True)
            return False
        authored_items.append(item)

    # Allow 1 reviewer rejection -> targeted fix -> re-verify -> re-review round
    for rev_round in range(2):
        batch_path.write_text(json.dumps(authored_items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        ok_v, v_err = run_cli_batch_verify(batch_path, zip_out_dir, vrep_path)
        if not ok_v:
            stats.record_shard_fail(shard_id, f"batch_verify_fail: {v_err[:260]}")
            batch_path.unlink(missing_ok=True)
            print(f"[shard FAIL] {shard_id} batch verifier failed: {v_err[:220]}", flush=True)
            return False

        if not build_compact_digest(batch_path, vrep_path, digest_path):
            stats.record_shard_fail(shard_id, "build-digest failed")
            batch_path.unlink(missing_ok=True)
            return False

        if datetime.now(BJ_TZ) >= deadline:
            batch_path.unlink(missing_ok=True)
            with stats._lock:
                stats.shards_skipped_deadline += 1
            return False

        digest_text = digest_path.read_text(encoding="utf-8")
        approved, issues, summary = run_independent_reviewer(
            digest_text, base_url=base_url, api_key=api_key, stats=stats, deadline=deadline
        )
        if approved:
            ok_marker.write_text(
                json.dumps(
                    {
                        "shard_id": shard_id,
                        "codes": [sp.code for sp in specs],
                        "reviewer_model": LOCKED_MODEL,
                        "verdict": "APPROVED",
                        "summary": summary,
                        "reviewed_at": datetime.now(BJ_TZ).isoformat(),
                    },
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            stats.record_shard_ok(shard_id, specs)
            print(f"[shard APPROVED] {shard_id} ({[sp.code for sp in specs]}): {summary[:120]}", flush=True)
            return True

        print(f"[shard REJECTED r{rev_round+1}] {shard_id}: {issues[:3]}", flush=True)
        if rev_round == 0 and datetime.now(BJ_TZ) < deadline:
            feedback = "\n".join(f"- {iss}" for iss in issues)
            # Re-author problems mentioned in issues (or both if unspecified)
            new_items: list[dict[str, Any]] = []
            for idx, sp in enumerate(specs):
                if any(sp.code in iss for iss in issues) or not any(
                    any(other.code in iss for other in specs) for iss in issues
                ):
                    fixed, ferr = author_and_verify_single_problem(
                        sp,
                        base_url=base_url,
                        api_key=api_key,
                        stats=stats,
                        deadline=deadline,
                        max_retries=1,
                        extra_feedback=feedback,
                    )
                    if fixed is None:
                        stats.record_shard_fail(shard_id, f"reviewer_fix_fail {sp.code}: {ferr}")
                        batch_path.unlink(missing_ok=True)
                        return False
                    new_items.append(fixed)
                else:
                    new_items.append(authored_items[idx])
            authored_items = new_items
            continue

        # Rejected after retry -> remove unapproved draft batch so only reviewed batches remain
        batch_path.unlink(missing_ok=True)
        stats.record_shard_fail(shard_id, f"reviewer_rejected: {'; '.join(issues[:4])}")
        return False

    return False


def check_manifest_integrity() -> dict[str, Any]:
    shards = build_142_gap_manifest()
    existing_codes, existing_slugs = collect_existing_ids()
    node_titles = _load_node_titles()
    all_specs = [sp for _, sps in shards for sp in sps]

    seen_codes: set[str] = set()
    seen_slugs: set[str] = set()
    collisions: list[str] = []
    unknown_nodes: list[str] = []
    by_phase: dict[str, dict[str, int]] = {}

    for sp in all_specs:
        if sp.code in seen_codes or sp.code in existing_codes:
            collisions.append(sp.code)
        if sp.slug in seen_slugs or sp.slug in existing_slugs:
            collisions.append(sp.slug)
        seen_codes.add(sp.code)
        seen_slugs.add(sp.slug)
        if node_titles and sp.node_code not in node_titles:
            unknown_nodes.append(sp.node_code)
        pk = f"P{sp.phase}"
        rec = by_phase.setdefault(pk, {"total": 0, "exam_reserved": 0, "public": 0, "nodes": set()})
        rec["total"] += 1
        rec["exam_reserved" if sp.exam_reserved else "public"] += 1
        rec["nodes"].add(sp.node_code)

    by_phase_json = {
        pk: {
            "total": v["total"],
            "exam_reserved": v["exam_reserved"],
            "public": v["public"],
            "distinct_nodes": len(v["nodes"]),
        }
        for pk, v in sorted(by_phase.items())
    }
    report = {
        "ok": (len(shards) == 71 and len(all_specs) == 142 and not collisions and not unknown_nodes),
        "shard_count": len(shards),
        "problem_count": len(all_specs),
        "collisions": collisions,
        "unknown_nodes": unknown_nodes,
        "by_phase": by_phase_json,
    }
    return report


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="V7.1 DeepSeek-Flash Local 142-Problem Gap Authoring Engine")
    ap.add_argument("--workers", type=int, default=8, help="Concurrent shard worker threads.")
    ap.add_argument(
        "--deadline",
        default="2026-12-30T08:40:00+08:00",
        help="Hard ISO-8601 deadline; stop launching new shards/requests after this time.",
    )
    ap.add_argument("--limit", type=int, default=0, help="Process at most N pending shards (0=all 71).")
    ap.add_argument("--shards", default="", help="Comma-separated shard IDs to run (e.g. gap_p0_01,gap_p3_01).")
    ap.add_argument("--base-url", default=os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com"))
    ap.add_argument("--out", default=str(SPECS_DIR / "gap_author_summary.json"))
    ap.add_argument("--check-manifest", action="store_true", help="Verify 71-shard / 142-problem manifest and exit.")
    return ap.parse_args()


def main() -> None:
    args = parse_args()
    manifest_rep = check_manifest_integrity()
    if args.check_manifest:
        print(json.dumps(manifest_rep, ensure_ascii=False, indent=2))
        sys.exit(0 if manifest_rep["ok"] else 1)
    if not manifest_rep["ok"]:
        raise RuntimeError(f"Manifest integrity failed: {manifest_rep}")

    api_key = (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("DEEPSEEK_API_KEY environment variable is required (never hardcode keys!).")

    deadline = datetime.fromisoformat(args.deadline)
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=BJ_TZ)

    shards = build_142_gap_manifest()
    if args.shards.strip():
        wanted = {x.strip() for x in args.shards.split(",") if x.strip()}
        shards = [(sid, sps) for sid, sps in shards if sid in wanted]

    # Resume: filter out shards that already have `.reviewed.ok` + `.json`
    pending: list[tuple[str, list[ProblemSpec]]] = []
    stats = SharedStats()
    for sid, sps in shards:
        if (CODING_DIR / f"{sid}.reviewed.ok").exists() and (CODING_DIR / f"{sid}.json").exists():
            stats.shards_skipped_existing += 1
        else:
            pending.append((sid, sps))
    if args.limit > 0:
        pending = pending[: args.limit]

    print(
        f"[gap-author] model={LOCKED_MODEL} deadline={deadline.isoformat()} "
        f"pending_shards={len(pending)} skipped_existing={stats.shards_skipped_existing} workers={args.workers}",
        flush=True,
    )

    t0 = time.monotonic()
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futs = [
            pool.submit(
                process_shard,
                sid,
                sps,
                base_url=args.base_url,
                api_key=api_key,
                stats=stats,
                deadline=deadline,
            )
            for sid, sps in pending
        ]
        for fut in concurrent.futures.as_completed(futs):
            try:
                fut.result()
            except Exception as exc:
                print(f"[worker exception] {exc}", flush=True)
            out_path.write_text(
                json.dumps(stats.to_dict(time.monotonic() - t0), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

    summary = stats.to_dict(time.monotonic() - t0)
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
