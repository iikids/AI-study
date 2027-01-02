# 信奥学生端增量发布手册

适用于项目 898f8ef 对应的既有 V7 服务，原应用使用 Docker Compose，服务名为 api、web、postgres、redis、hydro-judge、go-judge。包中包含已构建的网页、应用代码、三次增量迁移、标准资料、经核对的 278 个公开小题摘录和 161 份依赖的既有 V5 判题资料。包内没有登录凭据、演示数据库或整批历史考试卷。请仅在已授权的机构环境中使用。此包不能单独启动新系统。

## 发布前

1. 在目标机核对现有 Compose 项目名、文件、配置、镜像、挂载的代码和数据卷。当前发布包沿用原 API 的依赖环境和原 Nginx 配置，应用目录为 /app，已有共享资料位于 /packages/shared-specs，网页目录为 /usr/share/nginx/html。若镜像或目录与预期不同，请先比较差异。确认原镜像支持 uvicorn、httptools、uvloop 和当前 requirements.txt。不要打印配置中的密钥。
2. 核实机构标识、当前版本、课程自定义情况、HTTPS 入口、登录及注册策略。确认没有开放的演示口令和正在进行的考试。先将数据库和判题卷做一致性备份，在副本中检查恢复能力。记录原镜像版本、部署文件和代理配置，不要覆盖原镜像。上传包后，在空目录展开并进入 oi-release，执行校验。发布会在新目录写测试文件，不会清空原题目录。
3. 以下命令示例在已有 Linux 服务器上执行，分别给 API_BASE 和 WEB_BASE 指定**本机已运行镜像的固定版本标签**，为两个新镜像分配独立版本标签 OI_API_IMAGE、OI_WEB_IMAGE。原项目所有配置和数据卷须继续沿用。保留 oi-release 的绝对路径为 RELEASE，原 Compose 项目名为 PROJECT，机构标识为 TENANT。按实际部署核对是否还有其他覆盖文件。

```sh
sha256sum -c SHA256SUMS
docker build --pull=false --build-arg API_BASE="$API_BASE" -f Dockerfile.api -t "$OI_API_IMAGE" .
docker build --pull=false --build-arg WEB_BASE="$WEB_BASE" -f Dockerfile.web -t "$OI_WEB_IMAGE" .
```

## 先在副本中比较

以下命令在原项目的 infra 目录运行。实际生产环境和隔离副本使用各自独立的配置。不要把下列命令作为一个整块脚本运行。每一步都先查实际结果。

```sh
export OI_API_IMAGE OI_WEB_IMAGE
oi_compose() {
  docker compose -p "$PROJECT" -f docker-compose.yml -f "$RELEASE/compose.oi.yml" "$@"
}
oi_compose run --rm --no-deps -T api alembic current
oi_compose run --rm --no-deps -T api python -m scripts.oi_course_inventory --tenant "$TENANT" > inventory-before.csv
oi_compose run --rm --no-deps -T api python -m scripts.oi_release --tenant "$TENANT" --curated
```

确认旧库结构已兼容 V7，当前迁移不高于本次版本。若旧库缺少 V7 审核字段，请在测试副本先执行下面的迁移和字段补齐，再重新比较。看到 active_assessments 大于零，要等考试结束后再切换。看到 missing 列出缺课时暂停。核对 preserved 内教师已编辑内容、changes 预计变更、new_exercises 新增编程以及 curated 补缺题数。检验 API 和判题服务共享 /data/testdata 并可读取测试数据。全量补齐 V5 需约 375 MiB 原始文件空间，另计容器镜像、目录、备份和数据库。没有加 --apply 时只比较、校验资料，不提交数据库更改。

## 分步更新与验证

先在副本跑通，再对已备份的目标机构执行。切换前暂停新测评进入，留出维护窗口。旧容器启动命令可能自动执行示范初始化，部署与回退均须核查实际的 command 和 entrypoint。

```sh
oi_compose run --rm --no-deps -T api alembic upgrade head
oi_compose run --rm --no-deps -T api python -c 'import asyncio; from app.core.database import ensure_v7_schema_columns; asyncio.run(ensure_v7_schema_columns())'
oi_compose run --rm --no-deps -T api python -m scripts.oi_release --tenant "$TENANT" --curated --apply
oi_compose run --rm --no-deps -T api python -m scripts.oi_release --tenant "$TENANT" --curated
oi_compose run --rm --no-deps -T api python -m scripts.oi_course_inventory --tenant "$TENANT" > inventory-after.csv
oi_compose up -d --no-build --no-deps --wait api
oi_compose up -d --no-build --no-deps --wait --force-recreate web
```

复跑应无新写入。核对数据库、缓存、判题服务三项健康状态，前端入口文件与 base.json 一致。用指定测试账号验证起点选择、续读、随堂错题、隔日提醒、正常及错误程序、老师回复和新题验证。确认旧入口、视频与 PPT 正常。保留 Compose 覆盖配置和新镜像标签供后续重启。核对实际网页主脚本、讲义页、教师班级页和代码编辑器各资源均返回 200 且校验与构建相同。用容器中的 nginx 账号验证静态文件可读，避免仅健康检查通过、页面资源返回 404。禁止将 preview.py 用于正式站点。

## 回退

若验收未通过，立即暂停扩展。保留此次新增表，以不写入演示数据的启动命令恢复原 API 和前端镜像，并刷新 Nginx 后端地址。不要运行清空卷、删表或批量覆盖课件的操作。恢复应用不会撤销课程文字和新增题，需按变更清单从备份精确还原并保护发布后的学生记录。先在副本演练，再决定是否需要数据回退。

