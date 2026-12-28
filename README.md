# 智竞学堂 V6 — 信息学奥赛 (OI) & LLM 大赛智能学习系统

商业级三端分离智能竞赛教学平台，围绕 **原创 6 阶 68 节点信奥科学体系（CCF GESP 1–8 级 / CSP-J / CSP-S / NOIP / 省选）** 与 **LLM 大赛双轨体系**，落地：

- **学生端 (`/student`)**：宽屏大视野 5 入口（`首页 | 测 | 学 | 练 | 考`），支持 **首页零基础/有基础二选一引导**、**12 项官方赛事实时考力预估卡（含能级衰减与模考校准）**、**「学」模块极简四栏（`视频课` 68 节 0ms 节拍同步 + 46 节算法高赞 6 镜题解 + 1.8s 主动思考留白 | `PPT` 68 套双轨 8 页互动课件 | `讲义` 68 节去 AI 味图文动图讲义 + 120 件概念图/原理图/循环教学 GIF + 136 道「想一想」折叠卡 | `随堂练` 3 题型交互小测 80% 过线 + 阶梯编程练）**、**「练」三栏（`智能推题` | `专题选刷` | `我的错题`）+ 做题页「题解」Tab & Subtask 进度条 + 代码编辑器独立字号缩放**、**6 大章节权威总结抽屉 & 全站 68 模板速查手册（考试中硬锁 403 `EXAM_LOCKED`）**、**全学段分层定级测（含 NOIP / 省选免修跳级）**、**14 档官方考制智能模考（多样例/自定义输入 + 3 秒草稿防丢）**与 **分龄启发式 AI 助教（适配 `deepseek-flash` 推理模型）**。
- **老师端 (`/teacher`)**：宽屏教学带班工作台（我的班级与学生池挑人 + 学员实时考力预估、68 节 V5.3/V6 互动 PPT / 题解式视频预览与 **一键异步导出 1080p `.mp4` 课件**、**14 档官方考制 AI 智能组卷 → 预览与单题「换一题」审核 → 定向推送**、多源出题与沙箱造数据工坊、AI 智能集训营与家长只读学情分享链接）。
- **总控端 (`/console`)**：机构级全局管理中心（师生账号 CRUD、赛年制 `12.31` 统一到期与批量建号、多校区管理、科目/赛段授权、232 题版权审核队列、双模型 AI 网关与审计运维大盘）。

## 核心架构

```text
├── apps/
│   ├── web/                 # React + TypeScript + Vite + Tailwind 宽屏三端分离前端（/student, /teacher, /console, /parent-report）
│   ├── desktop/             # Windows Electron 5.3+ 桌面客户端（1440×900 宽屏 + 音视频自动播放/Range 支持 + 1s 探活零白屏兜底 + 全屏防切屏模考锁控）
│   └── api/                 # FastAPI 异步主服务（Alembic 0005 V6 推题/SRS/免修定级/估分校准/deepseek-flash 助教/1080p MP4导出/HTML 题面清洗）
├── services/
│   └── hydro-judge/         # Linux Hydro 判题与造数据沙箱服务（criyle/go-judge + g++14/17/20 + Python3 + testlib.h + /api/generate-testdata）
├── packages/
│   └── shared-specs/        # V1–V6 REST & Judge 契约、68 节点图文动图讲义与 120 件视觉资产、双轨 PPT/Vibe 脚本、6 章总结、68 模板速查与 203 道验真题包
├── scripts/
│   ├── audit_prerequisite_alignment.py # 68 节点累计语法/算法防超纲白名单审计与自动归位器
│   ├── clean_v6_problems_db.py         # V6 全库 HTML 题面批量清洗、Phase 0 超纲清理与重复 pid 归档脚本
│   ├── generate_v6_handout_media.py    # 68 节讲义循环教学 GIF / 概念图 / 算法原理图自动化生成器
│   ├── build_pptx_v5.mjs               # 68 套原生可编辑 16:9 PptxGenJS 批量生成器
│   ├── generate_vibe_audio.py / tts_pronunciation_guard.py # YunyangNeural 0ms 节拍同步配音与多音字/符号发音守卫
│   └── migrate_oj/          # 只读无损旧 OJ（Hydro）去重迁移、CF Rating 同步、V3 题库重整与 V4 课件同步工具
├── infra/
│   ├── docker-compose.yml   # 生产编排（PostgreSQL+pgvector, Redis, go-judge, hydro-judge, API, Nginx）
│   ├── .env.example         # 环境变量模板（切勿提交真实 .env）
│   └── nginx/               # 静态资源缓存、/uploads/{audio,videos} HTTP 206 Range 拖拽直出、Gzip、180s 导出超时、SPA 路由与 API/WS 反向代理
└── docs/
    ├── master_plan.md                     # V1 总体产品与技术架构规划
    ├── v2_oi_closed_loop_plan.md          # V2 信奥 6 阶闭环、四维推题、出题工坊与集训营蓝图
    ├── v3_rearchitecture_plan.md          # V3 三端分离、混合编程测评、68 节课堂级 PPT 与题库重整规划
    └── v4_pedagogy_and_smart_exam_plan.md # V4 去 AI 味分阶讲义、0 基础键盘训练、例题自学舱与 14 档智能组卷方案
```

## 快速部署（Linux + Docker Compose）

需要 Linux 内核 ≥ 5.15（支持 cgroups v2）、Docker 与 Docker Compose 插件：

```bash
cd infra
cp .env.example .env
# 编辑 .env，设置强随机 POSTGRES_PASSWORD 与 JWT_SECRET

docker compose up -d --build
# 同步 V5.2 全量 68 节课件、Vibe 音频时间轴、3 题型随堂检、12 赛分数线与防超纲归位：
docker exec infra-api-1 python -m app.seed_v5_learn
```

`api` 容器启动时自动执行 `alembic upgrade head`（含 `0005_v5_learn_upgrade`）与幂等 `python -m app.seed`。访问 `http://<server-ip>` 即可进入系统。

### 默认演示账号

| 角色 | 用户名 | 密码 | 默认工作台 |
| :--- | :--- | :--- | :--- |
| 超级管理员 | `admin` | `Admin123!` | `/console`（可一键切换 `/teacher`） |
| 教练 / 老师 | `coach` | `Coach123!` | `/teacher` |
| 学生 | `student` | `Student123!` | `/student`（纯 OI 赛年有效至 `2027-12-31`） |

## 本地开发与测试

- **Web 前端**：`npm --prefix apps/web install && npm --prefix apps/web run dev`
- **Windows 桌面端**：`npm --prefix apps/desktop install && npm --prefix apps/desktop run build`
- **Hydro 判题与造数据单元测试**：`cd services/hydro-judge && pytest`
- **后端 API 测试**：`cd apps/api && pytest`

## 架构文档

- V4 教学与智能组卷方案：[docs/v4_pedagogy_and_smart_exam_plan.md](docs/v4_pedagogy_and_smart_exam_plan.md)
- V4 API 契约：[packages/shared-specs/api-contract-v4.md](packages/shared-specs/api-contract-v4.md)
- V3 三端重构蓝图：[docs/v3_rearchitecture_plan.md](docs/v3_rearchitecture_plan.md)
- V3 API 契约：[packages/shared-specs/api-contract-v3.md](packages/shared-specs/api-contract-v3.md)
- V2 闭环与集训蓝图：[docs/v2_oi_closed_loop_plan.md](docs/v2_oi_closed_loop_plan.md)
- V1 总体规划：[docs/master_plan.md](docs/master_plan.md)
