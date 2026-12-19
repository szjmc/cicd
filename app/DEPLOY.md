# CrossBorder-AI-Hub 从演示环境到正式发布

适用范围为现有两台 Ubuntu 云服务器和一台 Windows 部署笔记本。开发电脑可以是另一台。下面 Windows 命令使用 PowerShell，云端命令使用 SSH 登录后的 Bash。按小节逐条执行，遇到失败先停在当前步。示例路径可以修改。

| 位置 | 负责的操作 | 核对标志 |
|---|---|---|
| 开发电脑 | 整理 app、提交 Gitee | 仓库根目录直接看到 backend、frontend、shared、release |
| 8 GB 构建机 8.138.91.45 | Jenkins 构建，Harbor 存储 | demo/hub-backend 和 demo/hub-frontend |
| 4 GB 控制机 | Argo CD 读取 cicd-gitops/main | Application demo，项目 laptop，路径 apps/demo |
| 目标笔记本 | 依赖、Secret、迁移、业务验收 | k3d-workload 集群，demo 命名空间 |

首次发布预计会替换旧 demo 页面。正式发布走第 1 到 11 步。第 12 节用于后续更新和回退，最后的 Compose 仅用于独立测试。无需重装集群，无需再开公网端口。

## 1. 控制机和笔记本先确认旧环境

登录 4 GB 控制机执行。

~~~bash
cicd-kubectl -n argocd get pods
cicd-kubectl -n argocd get application demo
cicd-kubectl -n argocd get application demo -o jsonpath='{.spec.source.repoURL}{" "}{.spec.source.path}{" "}{.spec.destination.server}{" "}{.status.sync.revision}{"\n"}'
~~~

确认是 https://gitee.com/San_gitee/cicd-gitops.git 和 apps/demo。记录最后的 GitOps 提交号。目标地址应与 cpolar 当前 TCP 地址一致。若仍是 Unknown 或 Degraded，先解决旧故障。

在目标笔记本执行。

~~~powershell
kubectl --context k3d-workload get nodes
kubectl --context k3d-workload -n demo get deploy,svc,pods
kubectl --context k3d-workload -n demo get endpointslices
kubectl --context k3d-workload -n demo get secret harbor-pull
docker ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"
docker network inspect cicd-deps --format '{{range .Containers}}{{println .Name .IPv4Address}}{{end}}'
~~~

节点应为 Ready。postgres、redis、minio、milvus 四个 Service 应有对应 EndpointSlice 地址，与 Docker 网络中的容器地址一致。重建过依赖容器后若 IP 改变，在原笔记本安装目录核对 laptop/config/local.ps1 和 laptop/infra/local/.env，执行下列命令刷新。此操作也会运行依赖 Compose 并更新原 app-secrets，正常时跳过。

~~~powershell
Set-Location D:\CICD
.\laptop\scripts\local.ps1 -Action Dependencies
~~~

## 2. 浏览器中保护现有发布

1. 登录 Jenkins，打开 cicd-app-main，确认没有正在执行的构建，点击「禁用项目」。保留历史记录。
2. 在 Gitee 打开 [清单仓库](https://gitee.com/San_gitee/cicd-gitops)，确认 main 的 apps/demo/kustomization.yaml 只引用可替换的演示资源。若还包含其他业务，先把需要保留的引用合入源码 release/kustomization.yaml。Argo 开启了 prune，移除引用会删除集群中的旧资源。
3. 在 cpolar 暂停指向 18080 的业务 HTTP 隧道，保留指向 6445 的唯一 TCP 隧道。发布期间保持 Docker Desktop、cpolar 运行，笔记本不能休眠。
4. 在 Harbor 的 demo 项目核对 Jenkins 推送机器人可推送、笔记本机器人可拉取两个新仓库。两个仓库会在首次推送时创建。

## 3. 开发电脑提交源码

当前 app 是源码目录。下面把受版本控制规则允许的文件导出到新的 Gitee 工作副本，不会覆盖原 app。执行前确认磁盘有空间，目标目录不存在。用 Git Bash 或 PowerShell 安装的 Git 均可，以下命令在 PowerShell 执行。

~~~powershell
$src = 'E:\S\cicd-gitops-single-node\app'
$repo = Join-Path $HOME 'cicd-app-hub'
if (Test-Path $repo) { throw 'Choose a new checkout path' }
git clone --branch main https://gitee.com/San_gitee/cicd-app.git $repo
if ($LASTEXITCODE) { throw 'Clone failed' }
Set-Location $repo
git switch -c hub-release
if ($LASTEXITCODE) { throw 'Branch creation failed' }
robocopy $src $repo /E /XD .git .venv node_modules dist uploads __pycache__ var .pytest_cache /XF .env .env.local .env.production *.env *.pem *.key *.dump *.db *.sqlite* *.log
if ($LASTEXITCODE -ge 8) { throw 'Copy failed' }
git status --short
git add -- .gitignore .dockerignore hub.env.example backend frontend shared release docker-compose.yml DEPLOY.md README.md
git diff --cached --stat
git ls-files -- backend/.env hub.env .env
git ls-files -- release/Jenkinsfile.hub shared/menu_permission_catalog.json frontend/package-lock.json backend/alembic.ini
~~~

倒数第二条应无输出，最后一条应列出四个路径。查看暂存文件，排除真实配置、数据导出、测试账号和私钥。根目录旧 Jenkinsfile 即使保留也不供新任务使用。不要将 app 整个目录再套进仓库。确认后执行。

~~~powershell
git commit -m "Deploy CrossBorder web API and worker"
git push -u origin hub-release
~~~

在 [源码仓库](https://gitee.com/San_gitee/cicd-app) 创建从 hub-release 到 main 的 Pull Request，检查后合并。记录 main 最新提交的完整 40 位 SHA。将同版本的 hub.env.example 和 release 文件夹复制到目标笔记本 D:\CICD 下。无需把源码传到两台云服务器。

## 4. 目标笔记本创建业务配置

~~~powershell
Set-Location D:\CICD
if (!(Test-Path .\hub.env)) { Copy-Item .\hub.env.example .\hub.env }
Test-Path .\release\migration.json
notepad.exe .\hub.env
~~~

第二个检查应返回 True。使用 UTF-8 无 BOM 保存，文件名不能变成 hub.env.txt。每行一个 KEY=value，不加引号，不写行末注释。请勿截图或提交该文件。

| 键 | 具体填写方式 |
|---|---|
| DATABASE_URL | 本手册假定使用已有单库 app，账号 app。核实后替换密码，保留 postgresql+psycopg2:// 和 @postgres:5432/app。若另建业务库，用户、库名和第 5 步备份目标都要同步改 |
| REDIS_URL | 使用原 Redis 密码，保留 redis://: 和 @redis:6379/0。若应用另用 DB 编号，同时核对 API 和 Worker |
| SECRET_KEY | 新生成独立随机密钥，API 和 Worker 共用，后续发布保持稳定 |
| MINIO_ACCESS_KEY、MINIO_SECRET_KEY | 使用业务专用访问键，授权应用需要的 cbh-* 桶，避免操作 Milvus 的存储桶 |
| MINIO_ENDPOINT、MINIO_SECURE | 集群内 minio:9000、false。不要把 MinIO 网页端口填入这里 |
| VECTOR_STORE_PROVIDER、MILVUS_HOST、MILVUS_PORT | milvus、milvus、19530。当前适配器按无认证内网连接，若实例已开认证先适配代码 |
| LLM_PROVIDER | mock 只用于验证链路。实际模型可选 openai_compatible 等项目支持的 provider，另加 LLM_API_KEY、LLM_BASE_URL、LLM_MODEL |
| CORS_ORIGINS | 逗号分隔，追加 http://127.0.0.1:18080 和真实 https://业务域名，不带路径 |
| DEBUG | 保持 false |

数据库和 Redis 密码可从原 laptop/infra/local/.env 核对。若有 @、#、%、/ 等特殊字符，只编码连接串中的密码部分。下面是可选的本地生成方法，执行时会显示敏感值，只在私人终端使用。不要重复生成已投入使用的密钥。

~~~powershell
python -c "import secrets; print(secrets.token_hex(32))"
python -c "import getpass,urllib.parse; print(urllib.parse.quote(getpass.getpass('Password: '),safe=''))"
~~~

保存后创建独立的 hub-env，旧 app-secrets 不会被覆盖。

~~~powershell
if (Select-String -Quiet -Path .\hub.env -Pattern 'REPLACE') { throw 'Unfilled value' }
kubectl --context k3d-workload -n demo create secret generic hub-env --from-env-file=.\hub.env --dry-run=client -o yaml | kubectl --context k3d-workload apply -f -
if ($LASTEXITCODE) { throw 'Secret update failed' }
kubectl --context k3d-workload -n demo describe secret hub-env
~~~

核对键名和长度，不要把 Secret 导出发给他人。API、Worker 和迁移任务都引用同一份配置。

## 5. 目标笔记本备份数据库

确认 DATABASE_URL 确实指向准备迁移的 PostgreSQL。下面适用原 app 用户和 app 库。先运行 docker ps 找到实际 PostgreSQL 容器名。使用自建数据库时修改参数。数据库有业务写入时先安排维护窗口。

~~~powershell
Set-Location D:\CICD
$pg = Read-Host 'PostgreSQL container name'
$dump = 'hub-' + (Get-Date -Format yyyyMMdd-HHmmss) + '.dump'
docker exec $pg pg_dump -U app -d app -Fc -f "/tmp/$dump"
if ($LASTEXITCODE) { throw 'Backup failed' }
docker exec $pg pg_restore -l "/tmp/$dump"
if ($LASTEXITCODE) { throw 'Archive check failed' }
docker cp "${pg}:/tmp/$dump" ".\$dump"
if ($LASTEXITCODE) { throw 'Backup copy failed' }
Get-Item ".\$dump" | Select-Object FullName,Length
~~~

检查文件大小和备份目录。列出归档目录只能验证可读性，重要数据另在隔离库试恢复。先在测试库演练迁移。若旧库已有大量表却没有 Alembic 版本记录，不要直接 stamp head，先核对真实表结构和版本。

## 6. 配置 Jenkins 新任务

在打开浏览器的电脑上执行并保持窗口开启。如果已有相同隧道可直接打开网页。

~~~powershell
ssh -N -L 18081:127.0.0.1:18080 root@8.138.91.45
~~~

1. 打开 [Jenkins](http://localhost:18081/)，进入「系统管理 → 凭据 → 系统 → 全局凭据」。核对 gitee-source-read 读源码、harbor-push 推送镜像、gitee-gitops-write 写清单。ID 区分大小写。
2. 首页选择「新建任务」，名称 hub-main，选「流水线」，确定。已有任务可进入「配置」。
3. 滚动到底部「流水线」，定义选 Pipeline script from SCM，SCM 选 Git。
4. Repository URL 填 https://gitee.com/San_gitee/cicd-app.git ，Credentials 选 gitee-source-read，分支填 */main。
5. Script Path 填 release/Jenkinsfile.hub，保存。无需配置第二个 GitOps 构建任务。
6. 点击「立即构建」。若首轮仅加载参数，下一次选「带参数构建」。HARBOR 填 8.138.91.45，不加协议。GITOPS_URL 填 https://gitee.com/San_gitee/cicd-gitops.git 。
7. 打开构建编号 → 控制台输出。先确认检出的是步骤 3 的 main SHA。正常完成 Source and test、Build and push 后，会停在 Approve after migration。此时先别点击 Proceed。总超时 120 分钟，含等待时间。

## 7. 核对 Harbor 镜像和版本

打开 [Harbor](https://8.138.91.45)，进入「项目 → demo → 镜像仓库」。确认 hub-backend、hub-frontend 都有本次源码 SHA 标签。两者摘要通常不同。复制 Jenkins 控制台中完整的后端引用，格式如下，尖括号部分必须是实际值。

~~~text
8.138.91.45/demo/hub-backend:<40位源码SHA>@sha256:<64位摘要>
~~~

若构建失败，不要执行迁移。流水线只做基础检查和容器冒烟测试，不能替代业务测试。

## 8. 目标笔记本执行一次迁移

首次或本次存在新迁移时执行。没有数据库变更且已核实版本的后续发布可跳到步骤 9。保持当前 PowerShell 窗口，以便后续使用 $job。

~~~powershell
Set-Location D:\CICD
$image=Read-Host 'Backend image with digest'
if ($image -notmatch '^8[.]138[.]91[.]45/demo/hub-backend:[a-f0-9]{40}@sha256:[a-f0-9]{64}$') { throw 'Invalid image' }
$job=(Get-Content release/migration.json -Raw).Replace('REPLACE',$image) | kubectl --context k3d-workload -n demo create -f - -o name
if ($LASTEXITCODE) { throw 'Cannot create Job' }
kubectl --context k3d-workload -n demo wait --for=condition=complete $job --timeout=300s
kubectl --context k3d-workload -n demo logs $job
kubectl --context k3d-workload -n demo get $job
~~~

必须看到 COMPLETIONS 为 1/1，日志无异常。等待超时后 Job 可能仍在运行。先检查以下结果，不要重复创建。

~~~powershell
kubectl --context k3d-workload -n demo describe $job
kubectl --context k3d-workload -n demo get pods -l app=hub-migration
kubectl --context k3d-workload -n demo get events --sort-by=.lastTimestamp | Select-Object -Last 12
~~~

如果 Job 失败，暂停 Jenkins 发布，先核查数据库变更是否部分生效。修复配置后再按实际数据库状态决定是否重试。当前 API 和 Worker 保留原项目 init_db 逻辑，单库启动时仍可能补建缺失的表。不要同时启动旧版 Compose。

## 9. 放行并观察 Argo CD

1. 回到同一次 Jenkins 构建，确认后端摘要和本次迁移一致。在 Approve after migration 点击 Proceed。
2. 查看 Update GitOps，预期 Finished: SUCCESS。在 cicd-gitops/main 核对最新提交 deploy: source 后面的值等于源码 SHA。GitOps 提交本身有独立的 SHA。
3. 打开 apps/demo，查看 hub-api.json、hub-worker.json、hub-web.json、services.yaml、kustomization.yaml。前两个用相同后端镜像，web 用前端镜像。镜像引用均含摘要。
4. 在 4 GB 控制机执行下列命令。看到 Synced Healthy 后按 Ctrl+C，再核对已同步的 GitOps 完整 SHA。若仍显示旧版本，等待刷新或在 Argo CD 应用页面点击 Refresh。

~~~bash
cicd-kubectl -n argocd get applications -w
cicd-kubectl -n argocd get application demo -o jsonpath='{.status.sync.revision}{" "}{.status.operationState.message}{"\n"}'
~~~

Argo CD 先创建 hub-api Service，再部署 API，随后部署 Worker 和前端，最后将 demo Service 切换到 hub-web。旧 demo Deployment 可被自动清理。若需网页，控制机单独开启以下转发。

~~~bash
cicd-kubectl -n argocd port-forward --address 127.0.0.1 svc/argocd-server 18443:443
~~~

在浏览器所在电脑另开 PowerShell，输入控制机公网 IP，保持两个窗口打开，访问 [Argo CD](https://localhost:18443)。

~~~powershell
$controlIp = Read-Host 'Control ECS IP'
ssh -N -L 18443:127.0.0.1:18443 "root@$controlIp"
~~~

## 10. 目标笔记本验证业务

~~~powershell
kubectl --context k3d-workload -n demo get deploy,svc,pods -o wide
foreach ($name in 'hub-api','hub-worker','hub-web') {
    kubectl --context k3d-workload -n demo rollout status "deployment/$name" --timeout=180s
    if ($LASTEXITCODE) { throw "Check $name" }
}
kubectl --context k3d-workload -n demo get deploy -o custom-columns='NAME:.metadata.name,IMAGE:.spec.template.spec.containers[0].image'
curl.exe -fsS http://127.0.0.1:18080/api/v1/ready
curl.exe -fsS http://127.0.0.1:18080/api/v1/health
~~~

三个 Deployment 均应可用。迁移 Pod 显示 Completed 属正常。确认 ready 返回数据库正常并检查 Worker 心跳。health 返回的 data 中应有 database=true、redis=true、redis_backend=redis、redis_is_fallback=false。检查 vector_store 是否实际连接 Milvus。LLM 为 mock 只能证明演示模式生效。

访问 [业务首页](http://127.0.0.1:18080/)，在开发者工具 Network 检查 /api/v1 请求。用现有业务账号登录，刷新子页面，验证一次可撤销的写入、异步任务、上传及下载。Jenkins、Harbor、Argo CD 账号不能用来登录业务系统。

**空库首次登录**。迁移不会自动提供业务管理员。先核对团队的账号初始化方式。仅在隔离演示库需要样例数据时，审查 backend/scripts/seed.py 和 backend/app/services/seed_service.py 后，可执行以下命令。禁止对正式库使用 --force 或 --reset。未处理演示账户前不要打开公网入口。

~~~powershell
kubectl --context k3d-workload -n demo exec deploy/hub-api -- python -m scripts.seed
~~~

## 11. 恢复公网访问

在笔记本打开 cpolar 管理页，进入隧道列表。将本项目 HTTP 隧道的目标设为 127.0.0.1:18080，保存并启动。TCP 隧道继续指向 6445。手机关闭 Wi-Fi 后访问业务 HTTPS 域名，验证登录、子路由刷新和实际 API 响应。若仅公网失败，检查隧道目标和域名，若只在登录或下载时失败，检查 CORS_ORIGINS、浏览器 Cookie 和文件下载 URL 是否可从外网访问。

## 12. 日常更新、回退与排错

- 代码变更合并到 cicd-app/main 后，Jenkins 约每两分钟轮询。重复步骤 7 至 11，按数据库变更决定是否迁移。每次都有人工确认。
- 仅改 hub.env 时先备份旧文件，再按步骤 4 更新 Secret。已运行的进程不会自动刷新环境变量。可在维护窗口执行下面两条命令，逐一确认恢复。单副本 Worker 会有短暂停顿。

~~~powershell
kubectl --context k3d-workload -n demo rollout restart deploy/hub-api
kubectl --context k3d-workload -n demo rollout status deploy/hub-api
kubectl --context k3d-workload -n demo rollout restart deploy/hub-worker
kubectl --context k3d-workload -n demo rollout status deploy/hub-worker
~~~

**回退应用**。先暂停 Jenkins 新构建，核对上个版本镜像仍在 Harbor、数据库结构和凭据兼容。在开发电脑操作清单仓库。以下命令针对最新单次发布，若之后还有其他发布，先核对差异。

~~~powershell
git clone https://gitee.com/San_gitee/cicd-gitops.git hub-rollback
if ($LASTEXITCODE) { throw 'Clone failed' }
Set-Location hub-rollback
git log -5 --oneline -- apps/demo
$bad = Read-Host 'GitOps commit to revert'
if ($bad -notmatch '^[a-f0-9]{7,40}$') { throw 'Invalid commit' }
git show --stat $bad
~~~

人工确认选中的是需要撤销的 GitOps 发布提交。以下操作会影响线上版本。

~~~powershell
git revert --no-edit $bad
if ($LASTEXITCODE) { throw 'Resolve conflicts before pushing' }
git push origin main
~~~

若 main 受保护，推送修复分支并走合并审批。随后按步骤 9 和 10 验收。回退首次发布会恢复演示页面。Git 回退不会恢复数据库、MinIO 文件和 Secret。数据库不兼容时先停止相关写入并制定恢复方案。

| 现象 | 优先检查 |
|---|---|
| Jenkins 找不到脚本 | Gitee main 根目录是否直接包含 release/Jenkinsfile.hub |
| Docker build 下载失败 | 找到第一条失败的 FROM、pip 或 npm 命令，分别核对网络和锁定版本 |
| Jenkins 一直等待 | 查看 Approve after migration，确认迁移成功后手动放行 |
| GitOps push 失败 | 检查 gitee-gitops-write 和 main 保护规则，不要强推 |
| Synced Degraded | 在笔记本查具体 Pod 的 Events 和日志 |
| ImagePullBackOff | 检查 8.138.91.45 证书、harbor-pull 和对应镜像摘要 |
| CreateContainerConfigError | 确认 demo 中的 hub-env 已创建 |
| 502 或接口返回 HTML | 核对 hub-api 的 EndpointSlice、8000 端口和 /api/v1 路由 |
| Redis 显示 memory | 核对 REDIS_URL 的密码编码和 redis:6379 连通性 |

~~~powershell
kubectl --context k3d-workload -n demo get events --sort-by=.lastTimestamp | Select-Object -Last 15
kubectl --context k3d-workload -n demo logs deploy/hub-api --tail=60
kubectl --context k3d-workload -n demo logs deploy/hub-worker --tail=60
kubectl --context k3d-workload -n demo logs deploy/hub-web --tail=40
~~~

对外分享日志前隐藏令牌、连接串和业务数据。

## 可选 Compose 联调

仅供使用独立测试库的本地联调。依赖已有 cicd-deps 网络以及 postgres、redis、milvus-minio、milvus-standalone 容器。不要与线上 Worker 共用任务队列。另建 hub.env 并改为测试库和测试凭据，随后在 app 目录执行。

~~~powershell
docker compose config --quiet
docker compose build
docker compose run --rm migrate
docker compose up -d hub-api web
# 可选，确保测试库没有其他消费者
docker compose --profile worker up -d worker
~~~

预览地址 http://127.0.0.1:18082 。停止预览用 docker compose --profile worker down。生产由 k3s 运行，无需启动此 Compose。

