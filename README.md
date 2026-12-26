# 智竞学堂 V2 — 信息学奥赛 (OI) & LLM 大赛智能学习系统

面向 K12 竞赛备赛与机构教练督学的双赛智适应学习平台，围绕 **原创 6 阶 68 节点信奥科学体系（GESP 1–8 级 / CSP-J / CSP-S / NOIP / 省选平滑映射）** 与 **LLM 大赛双轨体系**，落地极简强闭环 **`测 → 学 → 练 → 考`**、**四维精准推题引擎（多解法前置门禁 / T1–T4 认知爬坡 / 5 维子能力画像 / ZPD 动态调难）**、**教练多源出题与沙箱造数据工坊** 以及 **AI 智能寒暑假集训营引擎**。

## 核心架构

```text
├── apps/
│   ├── web/                 # React + TypeScript + Vite + Tailwind 前端（测-学-练-考四步闭环、Web PPT 放映、集训日程、教练出题工坊）
│   ├── desktop/             # Windows Electron 2.0 桌面客户端（1s 探活零白屏离线兜底 + 全屏防切屏模考锁控）
│   └── api/                 # FastAPI 异步主服务（68 节点四维引擎、一题多解、Hydro 导入、多源出题工坊、集训营、双模型 AI 网关）
├── services/
│   └── hydro-judge/         # Linux Hydro 判题与造数据沙箱服务（criyle/go-judge + g++14/17/20 + Python3 + testlib.h + /api/generate-testdata）
├── packages/
│   └── shared-specs/        # V1/V2 REST & Judge 契约、原创 68 节点课程大纲与 S 级多解法精品例题包
├── scripts/
│   └── migrate_oj/          # 只读无损旧 OJ（Hydro）去重迁移、CF Rating 同步与 68 节点自动打标工具
├── infra/
│   ├── docker-compose.yml   # 生产编排（PostgreSQL+pgvector, Redis, go-judge, hydro-judge, API, Nginx）
│   ├── .env.example         # 环境变量模板（切勿提交真实 .env）
│   └── nginx/               # 高性能静态资源缓存、Gzip、公开配图直出与 API/WebSocket 反向代理
└── docs/
    ├── master_plan.md            # V1 总体产品与技术架构规划
    └── v2_oi_closed_loop_plan.md # V2 信奥 6 阶闭环、四维推题、出题工坊与集训营蓝图
```

## 快速部署（Linux + Docker Compose）

需要 Linux 内核 ≥ 5.15（支持 cgroups v2）、Docker 与 Docker Compose 插件：

```bash
cd infra
cp .env.example .env
# 编辑 .env，设置强随机 POSTGRES_PASSWORD 与 JWT_SECRET

docker compose up -d --build
```

`api` 容器启动时自动执行 `alembic upgrade head`（含 `0002_v2_closed_loop`）与幂等 `python -m app.seed`（加载 68 节点原创课程与 S 级标杆例题）。

访问 `http://<server-ip>` 即可进入系统。

### 默认演示账号

| 角色 | 用户名 | 密码 |
| :--- | :--- | :--- |
| 超级管理员 / 教研 | `admin` | `Admin123!` |
| 机构教练 | `coach` | `Coach123!` |
| 学生 | `student` | `Student123!` |

## 本地开发与测试

- **Web 前端**：`npm --prefix apps/web install && npm --prefix apps/web run dev`
- **Windows 桌面端**：`npm --prefix apps/desktop install && npm --prefix apps/desktop run build`
- **Hydro 判题与造数据单元测试**：`cd services/hydro-judge && pytest`
- **后端 API 测试**：`cd apps/api && pytest`

## 架构文档

- V2 闭环与集训蓝图：[docs/v2_oi_closed_loop_plan.md](docs/v2_oi_closed_loop_plan.md)
- V2 API 与判题契约：[packages/shared-specs/api-contract-v2.md](packages/shared-specs/api-contract-v2.md)
- V1 总体规划：[docs/master_plan.md](docs/master_plan.md)
