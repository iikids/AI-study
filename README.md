# 智竞学堂 — 信息学奥赛 (OI) & LLM 大赛智能学习系统

面向 K12 竞赛备赛与机构教练督学的双赛智适应学习平台，覆盖 **信息学奥赛（零基础 C++ → GESP → CSP-J/S → NOIP → 省选）** 与 **LLM 大赛（Prompt 与智能体应用创新赛 / 大模型工程与 NOAI）** 完整闭环。

## 核心架构

```text
├── apps/
│   ├── web/                 # React + TypeScript + Vite + Tailwind 前端（学生端 / 教练端 / 教研后台）
│   ├── desktop/             # Windows Electron 桌面客户端（专注全屏与防切屏模考）
│   └── api/                 # FastAPI 异步主服务（智适应引擎、Hydro 题包解析、AI 网关、LLM 实验台）
├── services/
│   └── hydro-judge/         # Linux Hydro 判题引擎（criyle/go-judge 沙箱 + Hydro config.yaml/Subtask/testlib 评判服务）
├── packages/
│   └── shared-specs/        # REST/WS API 契约与双赛种子题包
├── infra/
│   ├── docker-compose.yml   # 生产编排（PostgreSQL+pgvector, Redis, go-judge, hydro-judge, API, Nginx）
│   ├── .env.example         # 环境变量模板（切勿提交真实 .env）
│   └── nginx/               # 高性能静态资源缓存、Gzip 与 API/WebSocket 反向代理
└── docs/
    └── master_plan.md       # 总体产品与技术架构规划
```

## 快速部署（Linux + Docker Compose）

需要 Linux 内核 ≥ 5.15（支持 cgroups v2）、Docker 与 Docker Compose 插件：

```bash
cd infra
cp .env.example .env
# 编辑 .env，设置强随机 POSTGRES_PASSWORD 与 JWT_SECRET

docker compose up -d --build
```

服务就绪后执行数据库迁移与种子数据初始化：

```bash
docker compose exec api alembic upgrade head
docker compose exec api python -m app.seed
```

访问 `http://<server-ip>` 即可进入系统。

### 默认演示账号

| 角色 | 用户名 | 密码 |
| :--- | :--- | :--- |
| 超级管理员 / 教研 | `admin` | `Admin123!` |
| 机构教练 | `coach` | `Coach123!` |
| 学生 | `student` | `Student123!` |

## 本地开发

- **Web 前端**：`npm --prefix apps/web install && npm --prefix apps/web run dev`
- **Windows 桌面端**：`npm --prefix apps/desktop install && npm --prefix apps/desktop run build`
- **Hydro 判题单元测试**：`cd services/hydro-judge && pytest`
- **后端 API 测试**：`cd apps/api && pytest`

## 架构文档

- 总体方案：[docs/master_plan.md](docs/master_plan.md)
- API 与判题契约：[packages/shared-specs/api-contract.md](packages/shared-specs/api-contract.md)
