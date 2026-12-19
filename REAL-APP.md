# 第 12 步 · 将演示页面换成真实项目

适用于一个对外提供 HTTP 的业务镜像。保留现有 demo 名称、Harbor 路径、Argo CD 应用和端口。首次发布会替换演示页面。若页面已通过 cpolar 公开，先暂停业务 HTTP 隧道，验收登录权限后再恢复。保留 TCP 隧道。

## 1. 确认旧版本可用

云控制机运行 `cicd-kubectl -n argocd get application demo`，确认 Synced 和 Healthy。目标笔记本运行以下 PowerShell，记录旧镜像及摘要，便于回退。

```powershell
kubectl --context k3d-workload -n demo get deploy demo -o jsonpath='{.spec.template.spec.containers[0].image}'
curl.exe -fsS http://127.0.0.1:18080/health
```

## 2. 准备源码仓库

开发电脑 PowerShell 执行下列命令。首次使用新目录，已有克隆可直接进入相应目录并确认工作区干净、main 已更新。

```powershell
New-Item -ItemType Directory -Path D:\release-work -ErrorAction Stop
Set-Location D:\release-work
git clone -b main https://gitee.com/San_gitee/cicd-app.git
git clone -b main https://gitee.com/San_gitee/cicd-gitops.git
Set-Location .\cicd-app
git switch -c feature/real-app
```

把业务项目内容复制到 `D:\release-work\cicd-app` 根目录。保留线上 Jenkinsfile 和 scripts/test.sh 的入口。不要复制原项目的 .git、.env、密钥、依赖目录或另一个 GitOps 仓库。若原项目已有 Dockerfile，核对 COPY 路径相对于此根目录。演示 demo 文件夹可以先保留，停止引用即可。

将下列排除项追加到 .dockerignore，检查 .gitignore 也已排除敏感文件。按项目补充证书、私有配置等路径。

```text
.git
.env
.env.*
**/.env
**/.env.*
**/*.key
**/*.pem
node_modules
.venv
.source-sha
.image-ref
```

## 3. 改造业务程序、Dockerfile 和测试

- 程序在容器内监听 `0.0.0.0:8080`。仅写 EXPOSE 不会改变监听端口。实现匿名 GET /health，正常返回 HTTP 200，响应不要包含敏感信息。存活检查避免依赖外部数据库。
- 若必须使用其他端口，同一笔 GitOps 提交修改 apps/demo/deployment.json 的 containerPort、两个探针的 port，以及 service.yaml 的 targetPort。保留 Service 80、NodePort 30080、宿主机 18080。若健康路径不同，一起修改两个探针及验收命令。
- 当前内存上限 512Mi。按实际内存调整，启动慢的应用可增加 startupProbe。
- 已有可用 Dockerfile 就沿用。下例仅适用于 Maven 单模块、Java 21、输出一个可执行 JAR 的项目，程序本身须支持上述健康接口。其他技术栈使用对应构建和启动命令。

```dockerfile
FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /src
COPY pom.xml .
COPY src ./src
RUN mvn -B clean package
FROM eclipse-temurin:21-jre
WORKDIR /app
COPY --from=build /src/target/*.jar /app/app.jar
ENV SERVER_PORT=8080
EXPOSE 8080
ENTRYPOINT ["java","-jar","/app/app.jar"]
```

替换 scripts/test.sh 原先检查演示文件的逻辑。例如上述 Maven 项目可在第一阶段运行以下检查，实际单元测试由 Dockerfile 中的 mvn package 执行，测试失败会阻止推送。保存为 LF 换行。

```bash
#!/usr/bin/env bash
set -eu
test -s Dockerfile
test -s pom.xml
test -d src/main
```

Jenkins 当前执行 docker build --pull。若云端访问 Docker Hub 失败，先把各阶段基础镜像同步到构建机可访问的 Harbor 项目，再把每个 FROM 改为实际仓库地址和标签。确认 Jenkins 机器人有读取权限。仅在笔记本下载镜像无法解决云端构建问题。

**前后端分离时**，若前端能编译为静态文件，可在 Dockerfile 增加前端构建阶段，复制产物到后端支持的静态目录，前端 API 使用同源相对路径。若前后端需要独立进程和镜像，先扩展流水线和清单，分别推送两个镜像并更新各自 Deployment，再通过反向代理统一入口。当前 Jenkinsfile 只更新第一个容器，不能直接发布两个独立服务。

## 4. 接入笔记本依赖

在目标笔记本检查现有服务和 Secret，只显示名称及状态。

```powershell
kubectl --context k3d-workload -n demo get svc,endpointslice
kubectl --context k3d-workload -n demo get secret app-secrets harbor-pull
```

程序从环境变量读取配置。以下是现有 apps/demo/configmap.yaml 和 app-secrets 的约定。容器里的 localhost 指向 Pod 自己。

| 服务 | 非敏感配置 | Secret 键 |
|---|---|---|
| PostgreSQL | POSTGRES_HOST=postgres，POSTGRES_PORT=5432，POSTGRES_DB=app，POSTGRES_USER=app | POSTGRES_PASSWORD |
| Redis | REDIS_HOST=redis，REDIS_PORT=6379 | REDIS_PASSWORD |
| Milvus | MILVUS_ADDRESS=milvus:19530 | 若已开启认证，另配业务用户凭据 |
| MinIO | MINIO_ENDPOINT=http://minio:9000 | MINIO_ACCESS_KEY、MINIO_SECRET_KEY |

例如 Spring Boot 可在 application.properties 中配置下列映射，前提是项目已安装相应驱动。MinIO 和 Milvus 按项目实际 SDK 配置，业务使用单独的 bucket。

```properties
spring.datasource.url=jdbc:postgresql://${POSTGRES_HOST}:${POSTGRES_PORT}/${POSTGRES_DB}
spring.datasource.username=${POSTGRES_USER}
spring.datasource.password=${POSTGRES_PASSWORD}
spring.data.redis.host=${REDIS_HOST}
spring.data.redis.port=${REDIS_PORT}
spring.data.redis.password=${REDIS_PASSWORD}
```

已有依赖正常时无需重新安装。仅在容器 IP 变化或需要刷新应用凭据时，核对 D:\CICD\laptop\infra\local\.env 后运行以下命令。脚本会启动或更新 Compose 中的 PG、Redis，刷新 EndpointSlice 并写入 app-secrets。已有数据库的账号密码需与实际服务一致。不要直接修改 Milvus 使用的 MinIO 管理密码。

```powershell
Set-Location D:\CICD
.\laptop\scripts\local.ps1 -Action Dependencies
```

首次上线前备份已有业务数据，按项目迁移工具建表或升级，确认旧版本可兼容。镜像回退不会还原数据库。纯静态网站不需要数据库凭据，请在 GitOps 中移除不需要的 envFrom 引用，切勿把密钥编译到浏览器代码。

## 5. 本地构建和试运行

回到开发电脑。无需数据库即可启动的应用可直接测试。需要数据库时为本地测试准备独立的测试环境变量文件，在 docker run 中增加 --env-file 并使用容器可达的测试服务地址。上表短域名只在目标集群 demo 命名空间内生效。

```powershell
Set-Location D:\release-work\cicd-app
docker build -t real-app:check .
if ($LASTEXITCODE) { throw 'Build failed' }
docker run -d --name real-app-check -p 127.0.0.1:19080:8080 real-app:check
docker logs --tail 60 real-app-check
curl.exe -i http://127.0.0.1:19080/health
```

等待启动完成，确认 HTTP 200，再测试一条真实业务接口。测试结束仅清理本次测试容器。

```powershell
docker stop real-app-check
docker rm real-app-check
```

## 6. 提交配置和源码

若第 3、4 步无需更改 GitOps，跳过下面第一组命令。若需修改，在刚克隆的 cicd-gitops 中编辑，保留现有镜像和 SHA。不要拿本地模板中的 BOOTSTRAP 覆盖线上版本。合并到 main 后 Argo CD 会立即同步，涉及与旧版本不兼容的端口或探针时，优先将程序改为兼容原配置。

```powershell
Set-Location D:\release-work\cicd-gitops
git switch -c feature/real-config
kubectl kustomize apps/demo
git add -- apps/demo
git diff --cached
git commit -m "Configure application runtime"
git push -u origin feature/real-config
```

在 Gitee 将 feature/real-config 合并到 main。确认配置同步后发布源码。

```powershell
Set-Location D:\release-work\cicd-app
git status --short
git add -A
git diff --cached --stat
git diff --cached
```

发现敏感文件时先用 `git restore --staged -- 文件路径` 取消暂存并加入 .gitignore。确认无密码、令牌或私钥后继续。

```powershell
git commit -m "Deploy real application"
git push -u origin feature/real-app
```

在 Gitee 的 cicd-app 仓库创建合并请求，目标 main，审核并合并。记下合并后的 main 提交 SHA。仅推送功能分支不会触发当前 main 任务。

## 7. 验收新版本

1. Jenkins → cicd-app-main，等待约两分钟轮询。若无任务，检查 main 分支、轮询配置，必要时点击带参数构建。HARBOR 填 8.138.91.45，IMAGE_PATH 填 demo/app，GITOPS_URL 填 https://gitee.com/San_gitee/cicd-gitops.git 。
2. 确认 Source and test、Build and push、Update GitOps 全部成功。Harbor 的 demo/app 标签应等于源码 main 的 SHA。
3. 确认 cicd-gitops 的 apps/demo/deployment.json 已更新为该标签及摘要。控制机执行 `cicd-kubectl -n argocd get application demo -w`，等待 Synced Healthy。Argo CD 的 revision 是清单仓库提交号，通常与源码 SHA 不同。
4. 在目标笔记本执行以下命令，先核对源码 SHA，避免误把上一个健康版本当作新版本。

```powershell
$k = @('--context','k3d-workload','-n','demo')
$d = kubectl @k get deploy demo -o json | ConvertFrom-Json
$d.spec.template.metadata.annotations.'cicd/source-sha'
$d.spec.template.spec.containers[0].image
kubectl @k rollout status deployment/demo --timeout=300s
kubectl @k get pods -o wide
curl.exe -i http://127.0.0.1:18080/health
```

5. 打开实际业务路径，测试登录、数据读写和项目实际使用的依赖。确认权限正常后让 cpolar HTTP 隧道指向 localhost:18080，保留 TCP → 6445。手机关闭 WiFi 后访问 HTTPS 域名，验证同一业务操作。

## 8. 失败排查与回滚

在上一步同一 PowerShell 窗口运行以下命令。若新旧 Pod 同时存在，使用新 Pod 名查看日志。分享日志前去掉敏感信息。

```powershell
kubectl @k get events --sort-by=.lastTimestamp | Select-Object -Last 15
kubectl @k get pods
kubectl @k logs deployment/demo --tail=80
```

- ImagePullBackOff 时检查镜像摘要、harbor-pull 和节点证书。CrashLoopBackOff 时检查启动命令、数据库连接和迁移。探针失败时检查端口、路径、启动时间。
- 需要回退时先暂停 Jenkins 新发布，确认无运行中任务。开发电脑进入清单仓库，找出本次 deploy 提交。若还有不兼容的配置变更，也要评估并一并撤销。

```powershell
Set-Location D:\release-work\cicd-gitops
git switch main
git pull --ff-only origin main
git status --short
git log -6 --oneline -- apps/demo
```

确认工作区干净、旧镜像仍在 Harbor，再执行以下命令。输入清单仓库的部署提交号。

```powershell
git switch -c rollback/real-app
$commit = Read-Host 'GitOps deploy commit SHA'
git revert --no-edit $commit
if ($LASTEXITCODE) { throw 'Resolve rollback conflict before pushing' }
git push -u origin rollback/real-app
```

在 Gitee 合并回滚请求到 main，按第 7 节核对旧摘要和业务状态。修复源码后再恢复发布。直接修改集群会被 Argo CD 自动纠正。
