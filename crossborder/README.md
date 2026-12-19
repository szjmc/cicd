# CrossBorder-AI-Hub 首次发布操作单

沿用 cicd-app/main、cicd-gitops/main、Argo CD 的 demo 应用和 demo 命名空间。正式切换会替换演示工作负载。若 demo 还承载其他业务，先停止，合并清单后再发布。原 Docker Compose 仅用于核对配置，避免重复启动数据库、Worker 和网关。

## 1 开发电脑 · 准备源码

在 cicd-app 的干净工作副本从 main 建分支 git switch -c hub-release。将真实项目内容放在仓库根目录，保留 backend、frontend、shared 同级结构，不复制 .git、真实 .env、私钥或数据目录。保留旧 Jenkinsfile，解压本包到仓库根目录的 release 文件夹，确认存在 release/Jenkinsfile.hub。若用其他源码仓库，后面新 Jenkins 任务改用该仓库地址并授权读取。

对照 docker-compose.yml 核对以下约定，任何差异先修改模板。

- Jenkinsfile.hub 默认分别用 backend 和 frontend 作构建上下文。若 Dockerfile 中 COPY backend/... 或 COPY shared/...，将对应 docker build 的最后一个参数改为仓库根目录 .，同步调整 COPY。若运行时靠 Compose 挂载 shared/menu_permission_catalog.json，必须把它打进镜像的代码预期路径。对每个实际构建上下文设置 .dockerignore 排除 .env、.env.*、.git、node_modules、.venv、证书和密钥。若以根目录构建，还要排除 .*-ref。真实凭据放仓库外。
- backend 镜像工作目录应含 app、scripts、alembic.ini、alembic 和迁移版本。api.json 默认 python -m uvicorn app.main:app --host 0.0.0.0 --port 8000，worker.json 默认 python scripts/run_worker.py。若 Compose 用 python -m scripts.run_worker 或其他命令，照实际修改 command 数组。Kubernetes command 会覆盖镜像 ENTRYPOINT，检查是否依赖启动脚本。关闭其他自动迁移和重复 Worker。首版不启用独立爬虫或可选 MySQL，若代码要求双库先配齐。
- 前端用生产构建，浏览器请求同域相对路径，例如 /api/v1，检查前端变量名及是否重复拼接 /v1。Vite 变量须在构建阶段生效，不得放密钥。前端镜像内 Nginx 监听 80，确认 Dockerfile 复制了生效配置。将以下内容合入现有 server，替换重复 location，保留原静态目录和必要的上传、鉴权规则。假设 FastAPI 本身带 /api 前缀。若后端只接受 /v1，改成 proxy_pass http://hub-api:8000/; 去除 /api/。

~~~nginx
location /api/ {
    proxy_pass http://hub-api:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_http_version 1.1;
    proxy_buffering off;
    proxy_read_timeout 300s;
}
location / { try_files $uri $uri/ /index.html; }
~~~

先在本地验证两个镜像能构建，按实际上下文调整。运行项目已有测试，流水线只检查模板并构建镜像，没有业务测试。若原独立 nginx 还代理 WebSocket、下载或其他路由，逐项迁移后再开放公网。

~~~powershell
docker build -t hub-backend:test -f backend/Dockerfile backend
docker build -t hub-frontend:test -f frontend/Dockerfile frontend
docker run --rm --entrypoint python hub-backend:test -c "import uvicorn,alembic,pathlib; print(pathlib.Path.cwd()); assert all(pathlib.Path(f).exists() for f in ['app/main.py','scripts/run_worker.py','alembic.ini','alembic/versions'])"
~~~

## 2 目标笔记本 · 配置依赖

在 Docker Desktop 已运行的笔记本执行。若 Pod 或依赖地址异常先修复。EndpointSlice 应与对应容器在 cicd-deps 的地址一致。

~~~powershell
kubectl --context k3d-workload -n demo get pods,svc,endpointslices
kubectl --context k3d-workload -n demo get secret harbor-pull
docker network inspect cicd-deps
~~~

在仓库外新建 D:\CICD\hub.env，按 backend/.env.example 和 app/core 配置类逐项填写。每行 KEY=value，无 export、引号、行尾注释或变量引用。Compose 的变量替换不会生效。按实际键名填写以下值。

| 依赖 | 集群内地址及注意事项 |
|---|---|
| PostgreSQL | postgres:5432，原库 app、用户 app。建议使用单独创建的业务库和角色，先确认目标库。连接串驱动按应用及 Alembic 要求选用，密码中的特殊字符做 URL 编码 |
| Redis | redis:6379，填实际密码，Worker 队列及 DB 编号与 API 一致 |
| Milvus | milvus:19530，按客户端要求选择 URI 或 host/port |
| MinIO | minio:9000，集群内 HTTP，独立 bucket 和访问键，勿动 Milvus 存储桶。浏览器无法访问内部地址，预签名下载需经可访问的入口或后端代理 |
| 应用 | 填写 JWT 签名密钥、LLM 服务及模型、允许的 HTTPS 域名、生产模式等实际必填项。关闭调试和演示账号 |

~~~powershell
kubectl --context k3d-workload -n demo create secret generic hub-env --from-env-file=D:\CICD\hub.env --dry-run=client -o yaml | kubectl --context k3d-workload apply -f -
kubectl --context k3d-workload -n demo describe secret hub-env
~~~

第二条只核对键名和长度。后续修改 Secret 需重新创建使用环境变量的 Pod，例如下一次正常发布。无需覆盖旧 app-secrets。

## 3 开发电脑和 Jenkins · 首次构建

1. 记录 cicd-gitops/main 当前提交号，检查 apps/demo/kustomization.yaml 只有演示资源。新版本会替换该文件，Argo 自动清理不再引用的旧资源。备份旧配置。首次验收前暂停业务 HTTP 隧道，保留 TCP 6445。
2. 若沿用 cicd-app，先在 Jenkins 禁用旧 cicd-app-main 任务，防止它更新同一目录。检查 git status 和暂存差异后提交项目及 release 文件夹，通过 Gitee 合并到 main。
3. 新建流水线 hub-main，选择 Pipeline script from SCM → Git，地址 https://gitee.com/San_gitee/cicd-app.git，凭据 gitee-source-read，分支 */main，脚本路径 release/Jenkinsfile.hub。确保只有可信维护者能合并流水线变更。
4. 核对 harbor-push 和笔记本 harbor-pull 能分别推送和拉取 demo/hub-backend、demo/hub-frontend。核对 gitee-gitops-write 可写 cicd-gitops/main。首次手动构建，参数 HARBOR 为 8.138.91.45，GITOPS_URL 为 https://gitee.com/San_gitee/cicd-gitops.git。若首次仅生成参数，点带参数构建重跑。
5. 查看控制台，等待 Approve after migration。先不要点 Proceed。复制后端的一整行 8.138.91.45/demo/hub-backend:提交号@sha256:摘要。两小时超时包含构建和等待时间。后续约两分钟轮询，模板每次都需人工批准。

## 4 目标笔记本 · 备份与迁移

确认实际数据库有可恢复备份。若使用既有 app 库，先用 docker ps 核对 PostgreSQL 容器名，按下例备份，其他库替换用户和库名。每行成功才继续。不要用旧版 PowerShell 的 > 重定向二进制备份。

~~~powershell
$pg = Read-Host 'PostgreSQL container name'
$dump = 'hub-' + (Get-Date -Format yyyyMMdd-HHmmss) + '.dump'
docker exec $pg pg_dump -U app -d app -Fc -f "/tmp/$dump"
docker exec $pg pg_restore -l "/tmp/$dump"
docker cp "${pg}:/tmp/$dump" "D:\CICD\$dump"
~~~

核对迁移代码，先在测试库验证。破坏性变更需另排维护窗口并停止旧版本写入。把本包 migration.json 放到 D:\CICD\release 下。仅在首次或有迁移时执行，Job 使用本地管理员上下文，未加入 Argo 清单。

~~~powershell
$image = Read-Host 'Paste full backend image with digest'
if ($image -notmatch '^8[.]138[.]91[.]45/demo/hub-backend:[0-9a-f]{40}@sha256:[0-9a-f]{64}$') { throw 'Invalid image' }
$job = (Get-Content D:\CICD\release\migration.json -Raw).Replace('REPLACE',$image) | kubectl --context k3d-workload -n demo create -f - -o name
if ($LASTEXITCODE -ne 0) { throw 'Job creation failed' }
kubectl --context k3d-workload -n demo wait --for=condition=complete $job --timeout=300s
kubectl --context k3d-workload -n demo logs $job
kubectl --context k3d-workload -n demo get $job
~~~

必须确认 COMPLETIONS 为 1/1。超时不意味着 Job 停止，不要重复执行。失败则暂停发布，检查日志和数据库版本。不要自动执行 seed.py。确认迁移成功或本次无迁移后回 Jenkins 点 Proceed。

## 5 验收与回退

Jenkins 将两个镜像的 SHA 和摘要一次提交到 cicd-gitops/apps/demo。Argo 顺序为 API Service、API、Worker 与前端、入口 Service。模板仅检查 TCP 端口，Worker 无业务探针。按真实健康路由完善探针。

控制机运行 cicd-kubectl -n argocd get application demo -w，核对新 GitOps 提交已同步并达到 Synced Healthy。目标笔记本运行以下命令。

~~~powershell
kubectl --context k3d-workload -n demo get deploy,pods,svc
kubectl --context k3d-workload -n demo logs deploy/hub-api --tail=40
kubectl --context k3d-workload -n demo logs deploy/hub-worker --tail=40
curl.exe -i http://127.0.0.1:18080/
~~~

浏览器登录，开发者工具检查实际 /api/ 请求返回业务 JSON。验证页面刷新、一次数据库读写、一个异步任务完成和文件上传下载。若接口返回 HTML，检查 API 路径是否落入 SPA 回退。502 则检查 hub-api 的端点、监听地址和日志。通过后恢复 cpolar HTTP 指向 127.0.0.1:18080，从手机验证 HTTPS。TCP 隧道仍给 6445。

回退时先暂停 Jenkins 新发布。在干净的 cicd-gitops/main 工作副本 git pull --ff-only，git log --oneline -5，确认目标后 git revert 对应发布提交号，再 git push origin main。Argo 会同步回退。不要只执行 rollout undo，自动纠偏会覆盖它。数据库和 Secret 需独立处理，迁移不兼容时先评估恢复方案再回退应用。
