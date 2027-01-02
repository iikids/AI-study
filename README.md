# 智竞学堂 V7.0 — 信息学奥赛 (OI) & LLM 大赛智能学习系统

商业级三端分离智能竞赛教学平台，围绕 **原创 6 阶 68 节点信奥科学体系（CCF GESP 1–8 级 / CSP-J / CSP-S / NOIP / 省选）** 与 **LLM 大赛双轨体系**，落地：

- **学生端 (`/student`)**：呼吸感宽屏 5 入口（`首页 | 测 | 学 | 练 | 考`），支持 **首页聚焦今日 1 件事与动态五维雷达**、**右侧常驻自适应「AI 老师」+ 讲义划词即问 + 10 轮多轮记忆（`deepseek-flash` 4096 防截断与智能画像策略路由）**、**「学」模块四栏（`视频课` 68 节 0ms 节拍同步 + 46 节算法高赞 6 镜题解 + 1.8s 主动思考留白 | `PPT` 68 套双轨 8 页互动课件 | `讲义` 68 节图文动图讲义 + 130 件概念图/原理图/循环教学 GIF + 136 道「想一想」与 92 个折叠式真题「拔高微专题」 | `随堂练` 3 题型交互小测 + 阶梯编程练）**、**硬核竞赛工作台（ASan/UBSan 越界调试开关 + 测全部样例逐行 Diff + 沙箱在线随机对拍器 + 3 秒草稿防丢）**、**「练」基础爬坡/冲刺 T1–T2/T3–T4 与专题选刷多维筛选**、**10 分钟智能快速摸底 + 全学段分层定级测（含 NOIP / 省选免修跳级）**、**14 档官方考制智能模考**与 **6 章总结 / 68 模板速查（考试中硬锁 403 `EXAM_LOCKED`）**。
- **老师端 (`/teacher`)**：宽屏教学带班工作台（我的班级与学生池挑人 + 学员实时考力预估、68 节互动 PPT / 题解式视频预览与 **一键异步导出 1080p `.mp4` 课件**、**题库审核状态/多解法预览与公开练题池 ↔ 考试隔离池一键管理**、**14 档官方考制 AI 智能组卷 → 预览与单题「换一题」审核 → 定向推送**、多源出题与沙箱造数据工坊、AI 智能集训营与家长只读学情分享链接）。
- **总控端 (`/console`)**：机构级全局管理中心（师生账号 CRUD、赛年制 `12.31` 统一到期与批量建号、多校区管理、科目/赛段授权、232 题版权审核队列、双模型 AI 网关与审计运维大盘）。

## 核心架构

```text
├── apps/
│   ├── web/                 # React + TypeScript + Vite + Tailwind 宽屏三端分离前端（/student, /teacher, /console, /parent-report）
│   ├── desktop/             # Windows Electron 5.3+ 桌面客户端（1440×900 宽屏 + 音视频自动播放/Range 支持 + 1s 探活零白屏兜底 + 全屏防切屏模考锁控）
│   └── api/                 # FastAPI 异步主服务（V7.0 自适应画像 AI 老师/ASan/在线对拍/快速摸底/题库审核与隔离池/1080p MP4导出/全库清洗）
├── services/
│   └── hydro-judge/         # Linux Hydro 判题、ASan/UBSan 调试、在线对拍器与造数据沙箱服务（criyle/go-judge + g++14/17/20 + Python3 + testlib.h）
├── packages/
│   └── shared-specs/        # V1–V7 REST & Judge 契约、68 节点图文动图+92 真题拔高微专题讲义与 130 件视觉资产、双轨 PPT/Vibe、6 章总结、68 模板与题库清单
├── scripts/
│   ├── audit_prerequisite_alignment.py # 68 节点累计语法/算法防超纲白名单审计与自动归位器
│   ├── clean_v6_problems_db.py         # 全库 HTML 题面批量清洗、Phase 0 超纲清理与重复 pid 归档脚本
│   ├── v7_fix_phase1_monsters.py       # V7 Phase 0/1 误放难题自动迁移脚本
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

## 既有机构更新和本地演示

正式环境使用 Linux、Docker Compose 和独立判题服务。先核对目标机构与数据库备份，再按 [信奥升级说明](docs/oi_self_study_release.md) 预演、增量更新、验收。API 启动时迁移表结构并核对 V7 字段，不自动建立演示账号，不自动写入整包课程或题目。重启不会替代增量更新。首次安装的空库需要单独初始化机构、管理账号和课程。

在**隔离的本地空白演示环境**中，可以在 infra 目录配置测试专用 .env，设置独立数据库、强随机密钥和仅本机端口，启动服务后显式运行下列命令。不要在已有机构或公网服务上执行示范初始化。旧版 seed_v5_learn 还会全量同步课件和重设题目属性。

```bash
docker compose up -d --build
docker compose exec -T api python -m app.seed
docker compose exec -T api python -m scripts.oi_release --tenant default --curated --apply
```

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
