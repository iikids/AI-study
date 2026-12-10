# 智竞学堂（暂定名）：信息学奥赛 & LLM 大赛智能学习系统规划方案

> [!IMPORTANT]
> 本方案基于前期全维度需求访谈沉淀而成，对标「智能中高考」的桌面端智适应闭环体验，围绕 **信息学奥赛（OI 全学段）** 与 **LLM 大赛（双轨进阶）** 两大赛事构建统一技术底座与教研交付体系。

---

## 1. 产品定位与共识总览

| 维度 | 最终决策 |
| :--- | :--- |
| **目标用户与场景** | K12 青少年备赛 + 机构/教练督学（学生端桌面学习 + 教练/教研/管理员 Web 后台，适配小班、自习室与机构分发） |
| **核心学习形式** | 完整智适应闭环：学情诊断 → 知识图谱与个性化路径 → 交互式精学 → 分层实操/闯关 → 错题本与举一反三 → 全真模考 + AI 伴学 |
| **信息学奥赛（OI）** | 全学段全路径：零基础 C++ 启蒙 → GESP 1–8 级 → CSP-J/S（初赛笔试 + 复赛机试）→ NOIP → 省选 |
| **LLM 大赛** | 分层双轨：低龄/入门侧重「白名单 AI 智能体与 Prompt 应用创新赛」；高年级衔接「Python + 大模型 API / RAG / Agent 开发与 NOAI/IOAI 实操」 |
| **软件形态与部署** | Windows 桌面客户端（Electron，支持沉浸学习与防切屏模考）+ 统一云端/可私有化 Linux 服务端（教练与教研后台 Web 访问） |
| **OI 判题与题库** | 复用 **Hydro 判题引擎** 与 **Hydro 标准题目包格式**（原生兼容 `objective` 初赛客观题与 `default`/Subtask/testlib 编程题） |
| **LLM 实操与评测** | 自研教学专用 LLM 实验台（Prompt 调试 + 教学级可视化 Agent/知识库 + Python API 沙箱）+ 规则断言与 LLM-as-a-Judge 量表混合评测 |
| **精学内容供给** | 交互式图文课件为核心（Markdown + 公式 + 可运行代码/Prompt 演示块 + 算法步骤可视化），预留点播视频位；教研后台支持 Hydro 批量导入与 AI 辅助出题 |
| **AI 伴学与模型** | 统一 OpenAI 兼容多模型网关（DeepSeek / 通义千问 / 智谱 / 机构自配 Key / 本地 Ollama），分阶启发式伴学 + 模考锁死禁用 + 按生按日配额 |
| **权限与商业化** | DB 底层预留多机构（Tenant）隔离与卡密/有效期结构；一期落地「超管/教研 + 机构/教练 + 学生」与班级督学看板，二期补多校区加盟、激活码与家长周报 |
| **整体技术栈** | 前端 `React + TypeScript + Electron`；后端 `Python (FastAPI)` 统一主服务 + 独立 `Hydro` Linux 判题服务；存储 `PostgreSQL (pgvector) + Redis + MinIO` |
| **研发推进策略** | 纵向双赛同步 MVP：一期打通统一桌面端、智适应闭环、教练看板，以及 OI（Hydro 闭环）与 LLM（理论 + Prompt + 自动评测闭环） |

---

## 2. 核心学习闭环设计（对标「智能中高考」）

将传统中高考的「测—学—练—错—考—复盘」升维为支持 **代码编译运行** 与 **大模型实操评测** 的竞赛级智适应闭环：

```mermaid
flowchart LR
    A["1. 学情诊断测评\n(自适应抽题定级)"] --> B["2. 个人知识图谱\n(红/黄/绿掌握度 + 靶向路径)"]
    B --> C["3. 交互式精学\n(图文讲义/可运行演示/微课位)"]
    C --> D["4. 分层闯关实操\n(OI Hydro判题 / LLM实验台)"]
    D --> E["5. 智能错题本\n(错误归因 + 遗忘曲线 + 变式题)"]
    E --> B
    D --> F["6. 全真防作弊模考\n(桌面锁屏 + 禁用AI + 榜单评估)"]
    F --> G["7. 学情报告 & 教练督学\n(雷达图/薄弱预警/靶向派单)"]
    G --> B
    H["分阶启发式 AI 伴学\n(平时伴学 / 模考自动物理锁死)"] -.-> C
    H -.-> D
    H -.-> E
```

### 闭环各环节核心机制
1. **AI 学情诊断（入口）**：学生首次进入任一赛段（如 CSP-J 或白名单 AI 赛），完成 15–25 分钟分级诊断卷（结合前置知识图谱依赖动态调整难度），立刻生成个人「知识掌握热力图 + 能力雷达图 + 推荐起跑节点」。
2. **动态知识图谱与个性化路径**：每个赛项被拆解为有向无环图（DAG）知识树（含前置依赖、考频权重、难度星级），系统按「先补前置薄弱项 → 再攻高频核心考点 → 考前冲刺真题」动态生成每日靶向任务（类似智能中高考的「专项导学 / 冲刺导学」双引擎）。
3. **交互式精学中心**：
   - 支持 Markdown + LaTeX 公式 + 嵌入式可运行代码块（C++ / Python 边读边跑）+ 嵌入式 Prompt 对比体验块 + 算法步骤可视化组件（如排序、BFS/DFS、DP 状态转移演示）。
   - 每个知识节点预留「微课视频」槽位，教研后续上传录播视频即可无缝点亮。
4. **分层闯关训练与双擎实操**：
   - 每个知识点配置 L1 基础理解 → L2 标准竞赛 → L3 压轴拔高三层题目，达标后解锁下一节点。
   - **OI 实操**：左侧题面 + 右侧 Monaco IDE，支持自测样例、Hydro 正式提交、逐测试点耗时/内存与 Subtask 反馈。
   - **LLM 实操**：左侧任务书与 Rubric 评分标准 + 右侧 Prompt/Agent 实验台，支持多轮对比调试、一键运行自动化测试用例与 LLM-as-a-Judge 逐维度点评。
5. **智能错题本与举一反三**：
   - 自动收录做错的客观题、未 AC（WA/TLE/MLE）的编程题以及 Rubric 未达标的 LLM 实操题。
   - 结合 **艾宾浩斯遗忘曲线** 触发定期复刷，并支持「AI 变式题/同源知识点巩固题」定向推送，消灭假会。
6. **全真防作弊模考**：
   - Electron 客户端进入专注考试模式（全屏置顶、切屏/失焦检测记录并上报教练端、屏蔽全局快捷键、服务端同步锁死该账号的 AI 伴学接口）。
   - 赛后自动出分、知识点失分归因与全班排名分析。

---

## 3. 双赛事内容与能力体系架构

### 3.1 信息学奥赛（OI）全学段阶梯
- **L0 零基础 C++ 启蒙**：变量、分支循环、数组、函数、字符串、STL 入门（交互式小步通关 + 语法纠错提示）。
- **L1–L2 GESP 1–8 级体系**：严格对齐 CCF GESP 1–8 级考纲（单选/判断/编程题全覆盖，支持按级别直通认证冲刺）。
- **L3 CSP-J / CSP-S 体系**：
  - 第一轮（初赛）：计算机基础、组合数学、阅读程序写结果、完善程序（直接复用 Hydro `type: objective` 格式）。
  - 第二轮（复赛）：基础算法、图论、动态规划、数据结构、数论（复用 Hydro `type: default` + Subtask）。
- **L4 NOIP & 省选拔高**：高级数据结构、树形/状压/斜率优化 DP、网络流、字符串进阶、构造与思维题（支持 `testlib` Special Judge 与交互题）。

### 3.2 LLM 大赛分层双轨体系
- **轨道 A：青少年 AI 智能体与应用创新赛（小学高年级—高中，对标白名单赛事）**
  - 模块 1：AI 与大模型通识原理（Token、注意力机制直观理解、幻觉、AI 伦理与安全）— 客观诊断题。
  - 模块 2：结构化提示词工程（角色设定、CoT 思维链、Few-shot、JSON 结构化输出、防越狱约束）— Prompt 实验台实战。
  - 模块 3：教学级 Agent 与知识库搭建（检索增强 RAG、工具调用、多步骤工作流编排）— 可视化实验画布（V2）。
  - 模块 4：创意选题、作品封装与模拟问辩（作品包/演示视频/PPT 提交 + AI 模拟评委提问与答辩评分）。
- **轨道 B：大模型工程与人工智能奥赛（初高中进阶，对标 NOAI / IOAI 及开发者青年赛）**
  - 模块 1：Python 数据处理与机器学习/神经网络基础（Numpy / Pandas / Scikit-learn / PyTorch 核心概念与实操）。
  - 模块 2：大模型 API 工程实践（Function Calling、结构化抽取、RAG 评估与调优、多 Agent 协作）。
  - 模块 3：数据集打榜与评测实操（在隔离 Python 沙箱中编写推理/评测脚本，产出预测结果并进行指标打榜，V2 完整开放）。

---

## 4. 系统整体技术架构

```mermaid
flowchart TB
    subgraph Client["客户端层 (同一套 React + TS + Tailwind 代码库)"]
        Desktop["学生端 Windows 桌面应用\n(Electron + Monaco + ReactFlow + ECharts\n含全屏专注/防切屏模考壳)"]
        WebPortal["教练督学端 & 教研/超管后台\n(Web 浏览器直接访问)"]
    end

    subgraph Backend["统一业务与 AI 服务端 (Python FastAPI)"]
        API["REST / WebSocket API 网关\n(JWT / Multi-Tenant RBAC)"]
        Adaptive["智适应引擎\n(知识图谱DAG / 熟练度模型 / 诊断推荐 / 错题变式)"]
        HydroAdapter["Hydro 题目包解析与判题适配层\n(解析 problem.yaml / config.yaml / testdata)"]
        LLMLab["教学 LLM 实验台 & 评测编排\n(Prompt调试 / Agent工作流 / 规则+Rubric评测)"]
        AIGateway["统一 AI 多模型网关\n(OpenAI兼容 / 启发式防泄密 / Token配额 / 模考锁死)"]
    end

    subgraph Execution["隔离执行与判题层 (Linux 容器)"]
        HydroJudge["Hydro 判题引擎服务\n(go-judge / hydro-sandbox + testlib)"]
        PySandbox["Python / NOAI 实操沙箱 (V2)\n(受限网络白名单仅可调内部AI网关)"]
    end

    subgraph Storage["数据与存储层"]
        PG["PostgreSQL + pgvector\n(核心业务 / 知识图谱 / 学情 / RAG向量)"]
        Redis["Redis\n(判题任务队列 / 模考状态 / Token限流 / 缓存)"]
        MinIO["MinIO / S3 对象存储\n(Hydro题包testdata / 课件资源 / 作品与视频)"]
    end

    Desktop --> API
    WebPortal --> API
    API --> Adaptive
    API --> HydroAdapter
    API --> LLMLab
    API --> AIGateway
    HydroAdapter --> Redis
    Redis --> HydroJudge
    LLMLab --> AIGateway
    LLMLab --> PySandbox
    Adaptive --> PG
    HydroAdapter --> MinIO
    LLMLab --> PG
    AIGateway --> Redis
```

### 4.1 关键子系统设计详解

#### A. Hydro 判题引擎与题目格式无缝集成
- **零转换导入 Hydro 标准 ZIP 包**：教研后台支持单题或批量上传标准 Hydro 题包，后端自动解析：
  - `problem.yaml`：标题、原始 PID、标签（自动映射至知识图谱节点）。
  - `problem_zh.md`：题面 Markdown，前端实现兼容 Hydro 客观题语法（`{{ select(n) }}`、`{{ multiselect(n) }}`、`{{ input(n) }}`）与 KaTeX 渲染器。
  - `testdata/config.yaml`：
    - 当 `type: objective` 时：由后端直接按 `answers` 规则秒级自动判分并做小题级错因归集（精准定位初赛阅读程序第几空出错）。
    - 当 `type: default` / `interactive` 时：将 `testdata` 缓存至共享卷/对象存储，下发评测任务至 Linux 上的 **Hydro 判题服务（基于 `go-judge` / `hydro-sandbox` + `testlib`）**，支持 C++14/17/20、Python3、时空限制、Subtask 捆绑计分与自定义 Checker，结果通过 WebSocket 实时回推学生端。
- **工程解耦设计**：后端定义统一的 `JudgeService` 抽象接口，支持通过 HTTP/Queue 对接 Linux 上的 `HydroJudge / go-judge` 服务；开发期也可无缝切换至远程 Linux 判题节点或本地测试替身。

#### B. 教学专用 LLM 实验台与混合自动评测
- **实验任务定义（标准 YAML/JSON 包）**：与 Hydro 思想一脉相承，每个 LLM 实操题采用标准结构描述：任务场景、约束条件、测试输入集（含正常样例 + 边界/对抗样例）、客观规则断言（JSON Schema、关键词/正则、长度/禁用词、工具调用检查）以及 **LLM-as-a-Judge 评分量表（Rubric，多维度分值与细则）**。
- **混合评分流水线**：
  1. 用学生编写的 Prompt / Agent 跑完隐藏测试集，收集输出；
  2. 先执行确定性规则断言（低成本、高稳定、客观分）；
  3. 再由高阶评委模型按固定温度（`temperature=0`）与结构化 Rubric 逐项打分并输出可执行的改进建议；
  4. 支持教练在后台抽检、覆写分数并添加人工评语。

#### C. 分阶启发式 AI 伴学与安全管控
- **三阶脚手架提示（Socratic Scaffolding）**：
  - `L1 方向引导`：提问式启发思路、提醒边界条件或知识点回忆；
  - `L2 漏洞定位`：基于学生当前提交的代码/WA 样例或 Prompt 输出，指出逻辑偏差（如数组越界、状态转移漏项、提示词约束模糊），不给完整代码；
  - `L3 伪代码/模板点拨`：仅在连续多次尝试未果或教练开放权限时，给出核心片段思路。
- **模考绝对隔离**：学生进入模考场次时，Redis 写入 `exam_lock:{user_id}`，AI 网关在服务端直接拒绝一切伴学请求（防止仅靠前端隐藏按钮被绕过）。
- **多模型成本控制**：统一 OpenAI 兼容协议接入 DeepSeek / 通义千问 / 智谱 / 本地 Ollama，支持「伴学用高性价比模型、评测用强推理模型」的分流策略，并按机构/学生设定每日 Token 上限。

---

## 5. 核心数据模型规划（PostgreSQL + pgvector）

> [!NOTE]
> 所有核心业务表从一期起统一内置 `tenant_id`（默认单机构租户），并预留 `activation_codes` / `entitlements` 表结构，确保二期拓展多校区加盟与卡密商业化时无需重构主库。

```mermaid
erDiagram
    TENANTS ||--o{ USERS : "contains"
    TENANTS ||--o{ CLASSES : "owns"
    TENANTS ||--o{ ACTIVATION_CODES : "issues (V2)"
    CLASSES ||--o{ CLASS_MEMBERS : "has"
    USERS ||--o{ CLASS_MEMBERS : "joins"

    TRACKS ||--o{ KNOWLEDGE_NODES : "organizes"
    KNOWLEDGE_NODES ||--o{ KNOWLEDGE_EDGES : "prerequisite DAG"
    KNOWLEDGE_NODES ||--o{ LESSONS : "teaches"
    KNOWLEDGE_NODES ||--o{ PROBLEMS : "tags"

    PROBLEMS ||--o{ SUBMISSIONS : "evaluated_by"
    USERS ||--o{ SUBMISSIONS : "creates"
    USERS ||--o{ USER_MASTERY : "tracks_mastery"
    KNOWLEDGE_NODES ||--o{ USER_MASTERY : "measured_on"
    USERS ||--o{ MISTAKE_BOOK : "collects"
    PROBLEMS ||--o{ MISTAKE_BOOK : "recorded_in"

    EXAMS ||--o{ EXAM_ATTEMPTS : "runs"
    USERS ||--o{ EXAM_ATTEMPTS : "takes"
    USERS ||--o{ AI_USAGE_LOGS : "consumes_quota"
```

### 核心表摘要
- **多租户与用户权限**：`tenants`、`users`（role: `super_admin | content_author | coach | student`）、`classes`、`class_members`、`activation_codes`（预留）、`user_entitlements`（赛项有效期权限）。
- **双赛知识体系**：`tracks`（`oi_cpp_0`, `oi_gesp_1..8`, `oi_csp_j`, `oi_csp_s`, `oi_noip`, `oi_provincial`, `llm_agent_innov`, `llm_engineering_noai`）、`knowledge_nodes`、`knowledge_edges`（前置依赖图）、`lessons`（交互式 Markdown/代码块/视频地址）。
- **统一题目与实操资产**：`problems`（`kind: oi_objective | oi_code | llm_objective | llm_prompt | llm_agent | llm_python_lab`，含 Hydro `config_yaml` / LLM `eval_spec` JSONB、难度 1–5、测试包对象存储路径）。
- **提交与学情引擎**：`submissions`（状态、得分、分测试点/分 Rubric 明细、耗时内存、代码/Prompt 快照）、`user_mastery`（`mastery_score` 0–100、`confidence`、`next_review_at` 遗忘曲线复习时间）、`mistake_book`（错因标签、订正状态、变式题关联）。
- **模考与审计**：`exams`、`exam_attempts`（切屏/失焦事件日志、防作弊标记、成绩单）、`ai_sessions` & `ai_usage_logs`（按模型与学生统计 Token 消耗）。

---

## 6. 产品端信息架构（页面规划）

### 6.1 学生端（Windows Electron 桌面客户端）
1. **顶部赛项切换栏 + 专注状态栏**：一键切换「信息学奥赛 OI」/「LLM 大赛」，显示备赛倒计时、今日目标进度、离线/在线状态与护眼浅色/深色主题切换。
2. **智能导学首页（对标智能中高考核心看板）**：
   - 今日靶向学习任务卡片（自动编排：1 节精学 + 3 道分层实操 + 2 道错题复刷）。
   - 能力雷达图与阶段晋级进度条（例如：GESP 4 级掌握度 78% / CSP-J 初赛冲刺中）。
   - 快捷入口：「学情诊断」「知识星图」「专项闯关」「智能错题本」「全真模考」。
3. **知识图谱闯关页**：可视化节点路径树（React Flow），红/黄/绿标识薄弱/进阶/掌握状态，点击节点直接进入「精学 → 练题」流。
4. **沉浸式学习与实操工作台（分屏）**：
   - OI 模式：左侧交互题面/讲义 + 右侧 Monaco C++ 编辑器 + 底部自测与 Hydro 测试点实时回显 + 右侧滑出式「启发式 AI 助教」。
   - LLM 模式：左侧任务背景与 Rubric 维度 + 右侧 Prompt 调试场 / 多轮测试窗 / 一键评测与评分雷达反馈 + 滑出式 AI 助教。
5. **智能错题本**：按赛项/知识点/错因筛选，一键重做、查看历史错解对比、触发「AI 举一反三变式练」。
6. **全真模考中心**：进入后 Electron 自动全屏锁控，倒计时交卷，赛后立刻生成诊断成绩单。

### 6.2 教练督学端（Web）
- **班级学情总览**：全班知识图谱热力矩阵（一眼看清全班卡在哪个算法/考点）、活跃度与风险学生预警。
- **学生个人画像**：单生掌握度曲线、做题代码/Prompt 回放、模考切屏审计记录。
- **靶向作业与模考发布**：一键基于薄弱点组卷派发、批阅 LLM 创新作品与复核评分。

### 6.3 教研与超管后台（Web）
- **知识图谱与课件编辑器**：可视化维护知识树与前置依赖、所见即所得编辑交互式图文课件与视频链接。
- **Hydro 题包批量导入中心**：拖拽上传 Hydro ZIP 压缩包，自动解析校验并一键绑定知识点。
- **LLM 实操题与 Rubric 编辑器 + AI 辅助出题**：编写评测规则、试跑校验、AI 辅助生成初赛变式题与标准解析（人工审核后发布）。
- **AI 模型网关与配额管理**：配置多模型供应商、设置不同场景的模型路由与每日 Token 限额。

---

## 7. Monorepo 工程目录规划

项目将落在 `d:\project\智能学习系统`，采用清晰的 Monorepo 结构，便于前后端、桌面端与容器编排协同维护：

```text
d:\project\智能学习系统\
├── apps/
│   ├── web/                  # React + Vite + TS 前端（学生端UI + 教练/教研Web后台）
│   ├── desktop/              # Electron 桌面壳（Windows安装包构建、全屏模考防切屏、自动更新）
│   └── api/                  # Python FastAPI 统一后端（业务、智适应、Hydro解析、AI网关、LLM实验台）
├── services/
│   └── hydro-judge/          # Linux 判题服务编排（go-judge / hydro-sandbox + Hydro评判Worker）
├── packages/
│   └── shared-specs/         # 题目格式 Schema（Hydro & LLM Eval Spec）、示例种子题包
├── infra/
│   ├── docker-compose.yml    # 一键拉起 PG(pgvector) + Redis + MinIO + API + HydroJudge
│   └── nginx/                # 反向代理与 WebSocket 配置
└── docs/                     # 架构文档、API 规范与部署手册
```

---

## 8. 分阶段研发路线图

### Phase 1：纵向双赛同步 MVP（核心闭环可运行、可试用）
- **M1 工程基座与数据层**：初始化 Monorepo、Docker Compose（PG+pgvector / Redis / MinIO）、多租户预留表结构与 JWT/RBAC 权限体系。
- **M2 智适应闭环与交互精学**：知识图谱 DAG 管理、入门诊断测评与初始画像生成、交互式 Markdown/代码演示课件阅读器、基础掌握度更新与错题自动入库。
- **M3 OI 板块 + Hydro 引擎打通**：Hydro ZIP 题包批量导入、初赛 `objective` 题面渲染与自动判分、Monaco C++ IDE + Linux `go-judge`/Hydro 判题闭环与测试点实时回显。
- **M4 LLM 板块（一期核心）+ AI 网关**：统一 OpenAI 兼容多模型网关与 Token 配额、分阶启发式 AI 伴学、AI 理论客观题 + Prompt 实验台 + 规则与 LLM-as-a-Judge 混合评测闭环。
- **M5 Electron 桌面端 + 教练看板 + 种子内容**：Windows Electron 桌面打包与全屏模考防切屏锁控、教练班级学情总览与作业派发、内置双赛事示范知识树与种子题目包（覆盖零基础 C++、GESP/CSP-J 与 Prompt 创新赛入门）。

### Phase 2：深度实操、防遗忘强化与商业化扩展
- **LLM 进阶实验室**：教学级可视化 Agent/RAG 节点画布（基于 React Flow）、Python/NOAI 隔离代码与数据集打榜沙箱、作品提交与 AI 模拟问辩系统。
- **OI 体验深化**：常见算法步骤可视化播放器、AI 辅助自动生成变式题流、Subtask/交互题/Special Judge 完善与赛级压测。
- **商业化与运营闭环**：多机构/多校区隔离管理后台、激活码/学习卡批量生成与核销、家长端学情周报导出（PDF/H5）。

### Phase 3：规模化与生态演进
- 机构局域网私有化一键部署包、自动化更新与题库增量同步机制、大规模模考并发弹性扩容（多台 HydroJudge 节点横向扩展）。

---

## 9. 关于你提到的 Linux 服务器准备建议

你准备一台 Linux 服务器是非常理想的选择！建议安排如下：
1. **推荐配置（起步测试与中小机构并发）**：
   - 系统：**Ubuntu 22.04 / 24.04 LTS**（内核 ≥ 5.15，支持 cgroups v2，完美运行 `go-judge` / `hydro-sandbox`）。
   - 规格：**4 核 8G 内存 / 80G SSD** 起步（后续并发判题增多时可单独横向扩展判题节点）。
   - 预装：**Docker** 与 **Docker Compose** 即可，所有中间件与判题沙箱均通过容器隔离部署，不污染宿主机。
2. **开发协作方式**：
   - 我们先在本地 `d:\project\智能学习系统` 完成全部代码与 `docker-compose.yml` 编排；
   - **不需要**现在就把服务器密码发在对话里——等核心服务就绪后，你可以直接在 Linux 服务器上通过一条 `docker compose up -d` 拉起后端与 Hydro 判题引擎，本机 Electron 桌面客户端直接指向服务器地址即可联调实测！

---

> [!TIP]
> 请审阅以上完整规划方案。如果方向和细节符合预期，我们可以直接进入 **Phase 1 - M1：初始化 Monorepo 工程脚手架、数据库 Schema 与 Docker Compose 编排**；如果有任何需要调整的地方（例如品牌命名、某赛项细化要求或一期功能增减），欢迎直接提出！
