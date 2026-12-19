# CI/CD 账号与密码查询手册

先按机器选择章节。Linux 命令适用于已登录对应 ECS 的 root 用户，PowerShell 命令在目标笔记本运行。查询命令会在屏幕显示明文，请关闭录屏、共享和终端日志，查到后保存到密码管理器。不要发送输出、截图或整个配置文件。

| 服务 | 在哪里查 | 登录身份 | 能查到什么 |
|---|---|---|---|
| Argo CD | 2 核 4 GB 控制机 | admin | 首次登录密码，可能已删除 |
| Harbor | 2 核 8 GB 构建机 | admin | 安装配置中保存的值 |
| Jenkins | 构建机 | 安装向导中创建的用户 | 初次解锁码 |
| PostgreSQL、Redis | 目标笔记本 | app、默认 Redis 用户 | 本地配置和集群保存的密码 |
| MinIO | 目标笔记本 | 业务访问键或控制台用户 | 分开查询，见第 3 节 |
| Gitee、Harbor 机器人、cpolar、SSH | 见第 4 节 | 各自独立 | 凭据位置及更新方式 |

## 1. 控制机上的 Argo CD

浏览器打开 [Argo CD](https://localhost:18443)，用户名为 `admin`。如果页面打不开，先按 [部署手册第 8.2 节](README.md) 开启服务端转发和电脑上的 SSH 隧道。密码查询无需打开网页。

在 **2 核 4 GB 控制机** 运行下面两行。不要在笔记本的 k3d-workload 集群运行。

```bash
cicd-kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d
echo
```

如果出现 NotFound，先执行 `cicd-kubectl -n argocd get pods` 确认集群。服务正常时，初始 Secret 可能已清理。改过密码后请用保存的新密码。遗忘时按 [Argo CD 官方管理员密码恢复说明](https://argo-cd.readthedocs.io/en/stable/faq/#i-forgot-the-admin-password-how-do-i-reset-it) 重置。无需重新安装，也不要删除整个 argocd-secret。

## 2. 构建机上的 Harbor 和 Jenkins

### Harbor 网页

打开 [Harbor](https://8.138.91.45)，用户名为 `admin`。在 **2 核 8 GB 构建机** 查询安装配置。

```bash
sed -n 's/^HARBOR_ADMIN_PASSWORD=//p' /opt/cicd/build.env
```

如果没有输出，可查看安装时生成的 YAML 中的同一项。

```bash
python3 -c "import yaml; print(yaml.safe_load(open('/opt/cicd/harbor/harbor/harbor.yml'))['harbor_admin_password'])"
```

**你之前改过配置文件。** 两处结果相同也不能证明网页登录密码已更新。若后来已成功重置，请以最后一次成功登录的密码为准。忘记时先查浏览器保存的密码。现有项目还在运行时不要重新初始化 Harbor 或删除数据卷。

仅在维护 Harbor 内部数据库时才查下面这一项。它与网页 admin 和笔记本业务数据库分别独立。

```bash
sed -n 's/^HARBOR_DB_PASSWORD=//p' /opt/cicd/build.env
```

### Jenkins 网页

电脑 PowerShell 建立隧道并保持窗口开启。

```powershell
ssh -N -L 18081:127.0.0.1:18080 root@8.138.91.45
```

打开 [Jenkins](http://localhost:18081/)。之前构建记录显示触发用户为 san，可先核对该账号。若页面仍为 Unlock Jenkins，在构建机执行以下命令。

```bash
docker compose -f /opt/cicd/jenkins/compose.yaml exec -T jenkins cat /var/jenkins_home/secrets/initialAdminPassword
```

初始化完成后，解锁文件可能已删除。它不能用来查 san 的当前密码。若使用 Jenkins 本地用户库，可由另一管理员在「系统管理 → 用户 → 对应用户 → 配置」更新密码。唯一管理员无法登录时参考 [Jenkins 官方恢复说明](https://www.jenkins.io/doc/book/system-administration/admin-password-reset-instructions/)。

## 3. 目标笔记本上的数据库与对象存储

在 PowerShell 进入部署目录，确认文件存在。若显示 False，请改到包含 laptop 文件夹的实际目录。

```powershell
Set-Location D:\CICD
$envFile = '.\laptop\infra\local\.env'
Test-Path -LiteralPath $envFile
```

按需单独执行对应行。

```powershell
# PostgreSQL 本机地址 127.0.0.1:15432，用户名 app，数据库 app
Get-Content -LiteralPath $envFile | Where-Object { $_ -match '^POSTGRES_PASSWORD=' }

# Redis 本机地址 127.0.0.1:16379
Get-Content -LiteralPath $envFile | Where-Object { $_ -match '^REDIS_PASSWORD=' }

# MinIO 业务访问键
Get-Content -LiteralPath $envFile | Where-Object { $_ -match '^MINIO_(ACCESS_KEY|SECRET_KEY)=' }
```

若本地文件丢失或改动过，可查 demo 命名空间保存的应用配置。修改第一行，选择上面四个键之一。

```powershell
$key = 'POSTGRES_PASSWORD'
$value = kubectl --context k3d-workload -n demo get secret app-secrets -o "jsonpath={.data.$key}"
if ($LASTEXITCODE -eq 0 -and $value) {
    [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($value))
}
Remove-Variable value -ErrorAction SilentlyContinue
```

集群 Secret 反映应用配置，服务端是否接受该密码需实际登录验证。已有 PostgreSQL 数据卷时，修改 .env 不会同步修改数据库角色密码。不要为找密码删除数据卷。

### 已有的 milvus-minio 控制台

先查端口，再按需查看容器启动时显式配置的管理员变量。

```powershell
docker port milvus-minio
docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' milvus-minio |
    Where-Object { $_ -match '^MINIO_(ROOT_USER|ROOT_PASSWORD|ACCESS_KEY|SECRET_KEY)=' }
```

若没有输出，查看原 Milvus Compose 文件中 milvus-minio 服务引用的 env_file 或 secrets。业务访问键与控制台管理员账号用途不同。不要单独更改底层 MinIO 密码，以免 Milvus 无法访问对象存储。

### Milvus、Attu 和 etcd

本套脚本复用原有容器，没有创建这三项的管理员密码。用以下命令定位原部署文件。

```powershell
docker inspect milvus-standalone attu milvus-etcd | ConvertFrom-Json | ForEach-Object {
    foreach ($item in $_) {
        $item.Name
        $item.Config.Labels.'com.docker.compose.project.config_files'
    }
}
```

若路径为空，查原部署目录。Attu 连接 Milvus 时按原 Milvus 认证设置填写。启用认证后，遗忘的用户密码交由有权限的管理员重置。etcd 由 Milvus 使用，访问演示网页无需登录 etcd。

## 4. 自动发布凭据、隧道和服务器登录

Jenkins 打开「系统管理 → 凭据 → 系统 → 全局凭据」。按 ID 查找，更新时保留原 ID。下面的操作只在凭据遗失或失效时进行。

| 用途 | 保存位置 | 遗失后如何更新 |
|---|---|---|
| Gitee 源码读取 | Jenkins 的 gitee-source-read | 在 Gitee 为 cicd-app 创建可读的 HTTPS 凭据，更新此项 |
| Gitee 清单写入 | Jenkins 的 gitee-gitops-write | 为 cicd-gitops 更新可推送 main 的凭据 |
| Harbor 推送 | Jenkins 的 harbor-push | Harbor → 项目 → demo → 机器人账户，更新推送机器人的完整用户名和 Secret |
| Harbor 拉取 | 笔记本 demo/harbor-pull | 更新 laptop-pull 只读机器人后，在部署目录执行下方命令 |
| Argo CD 读 Gitee | 控制机 argocd/gitee-gitops | Argo CD → Settings → Repositories，编辑 cicd-gitops 的只读凭据 |
| Argo CD 访问笔记本 | 控制机 argocd/laptop-cluster | 按部署手册第 10 节重新导出和注册集群凭据，网页登录无需此令牌 |

```powershell
# 仅在更换 Harbor 拉取机器人后运行，会更新集群中的拉取凭据
.\laptop\scripts\local.ps1 -Action PullSecret
```

机器人用户名保留完整前缀及特殊字符。新建替代凭据时先验证发布成功再停用旧凭据。不要将令牌写入 Jenkinsfile 或提交到 Gitee。

- **Gitee 和 cpolar** 使用各自注册账号。忘记网页登录密码时从对应登录页找回。cpolar 隧道地址和客户端令牌不能用作网页登录密码。
- **两台阿里云 ECS** 分别使用各自的 SSH 密钥或系统用户密码。本项目没有保存 root 登录密码。先查自己的密钥和密码管理器，无法登录时通过阿里云控制台对应实例的密码重置功能处理。
