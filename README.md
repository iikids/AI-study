# 智竞学堂 V3 — 信息学奥赛 (OI) & LLM 大赛智能学习系统

商业级三端分离智能竞赛教学平台，围绕 **原创 6 阶 68 节点信奥科学体系（CCF GESP 1–8 级 / CSP-J / CSP-S / NOIP / 省选）** 与 **LLM 大赛双轨体系**，落地：

- **学生端 (`/student`)**：极致简洁仅 5 入口（`首页 | 测 | 学 | 练 | 考`），支持真实「初赛客观 + C++ 复赛上机编程」4 档混合测评（30/45/90/120 分钟）、68 节点全景大纲树 + 10–14 页课堂级 PPT 与 6 段式多解法例题、四维精准自适应推题与错题复盘。
- **老师端 (`/teacher`)**：独立教学带班工作台（我的班级与学生池挑人、68 节课程与 PPT 备课/投屏/AI 一键生 PPT/下载 `.pptx`、多源出题与沙箱造数据工坊、AI 智能集训营与家长只读学情分享链接）。
- **总控端 (`/console`)**：机构级全局管理中心（师生账号 CRUD、赛年制 `12.31` 统一到期与批量建号、多校区管理、科目/赛段授权、232 题版权审核队列、双模型 AI 网关与审计运维大盘）。

## 核心架构

```text
├── apps/
│   ├── web/                 # React + TypeScript + Vite + Tailwind 三端分离前端（/student, /teacher, /console, /parent-report）
│   ├── desktop/             # Windows Electron 3.0 桌面客户端（1s 探活零白屏离线兜底 + 全屏防切屏模考锁控）
│   └── api/                 # FastAPI 异步主服务（Alembic 0003 三端/多校区/赛年有效期/混合编程测评/68节美化PPTX/四维引擎/集训营）
├── services/
│   └── hydro-judge/         # Linux Hydro 判题与造数据沙箱服务（criyle/go-judge + g++14/17/20 + Python3 + testlib.h + /api/generate-testdata）
├── packages/
│   └── shared-specs/        # V1/V2/V3 REST & Judge 契约、原创 68 节点深度课件/PPT 与 50+ S 级多解法精品例题包
├── scripts/
│   └── migrate_oj/          # 只读无损旧 OJ（Hydro）去重迁移、CF Rating 同步与 V3 68 节点重整工具
├── infra/
│   ├── docker-compose.yml   # 生产编排（PostgreSQL+pgvector, Redis, go-judge, hydro-judge, API, Nginx）
│   ├── .env.example         # 环境变量模板（切勿提交真实 .env）
│   └── nginx/               # 高性能静态资源缓存、Gzip、180s 批量导出超时、SPA 三端路由与 API/WebSocket 反向代理
└── docs/
    ├── master_plan.md            # V1 总体产品与技术架构规划
    ├── v2_oi_closed_loop_plan.md # V2 信奥 6 阶闭环、四维推题、出题工坊与集训营蓝图
    └── v3_rearchitecture_plan.md # V3 三端分离、混合编程测评、68 节课堂级 PPT 与题库重整规划
```

## 快速部署（Linux + Docker Compose）

需要 Linux 内核 ≥ 5.15（支持 cgroups v2）、Docker 与 Docker Compose 插件：

```bash
cd infra
cp .env.example .env
# 编辑 .env，设置强随机 POSTGRES_PASSWORD 与 JWT_SECRET

docker compose up -d --build
```

`api` 容器启动时自动执行 `alembic upgrade head`（含 `0003_v3_three_portals`）与幂等 `python -m app.seed`。访问 `http://<server-ip>` 即可进入系统。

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

- V3 三端重构蓝图：[docs/v3_rearchitecture_plan.md](docs/v3_rearchitecture_plan.md)
- V3 API 契约：[packages/shared-specs/api-contract-v3.md](packages/shared-specs/api-contract-v3.md)
- V2 闭环与集训蓝图：[docs/v2_oi_closed_loop_plan.md](docs/v2_oi_closed_loop_plan.md)
- V1 总体规划：[docs/master_plan.md](docs/master_plan.md)
