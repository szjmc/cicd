# Jenkins + Harbor + Argo CD + 本地 k3s 完整部署手册

日常登录请看 [各机器账号与密码查询手册](PASSWORDS.md)。

演示验收后请看 [真实业务项目部署步骤](REAL-APP.md)。

首次部署请按第 1 至 11 节顺序执行。把下面的值记录在自己的运维笔记中。文中的大写占位符需要替换，命令不会自动读取表格。

| 标记 | 填写内容 | 用到的位置 |
|---|---|---|
| `BUILD_PUBLIC_IP` | 8 GB ECS 的公网 IPv4，不带协议 | SSH、证书、Harbor、Jenkinsfile、笔记本 |
| `CONTROL_PUBLIC_IP` | 4 GB ECS 的公网 IPv4 | 控制机 SSH、Argo CD 页面转发 |
| `ubuntu` | 实际有 sudo 权限的 ECS 账号 | SSH、scp 和 /home/ubuntu 路径 |
| `YOUR_OWNER` | Gitee 地址中的个人空间或组织路径 | 两个仓库的 HTTPS 地址 |
| `TCP_HOST`、`TCP_PORT` | cpolar 改向后显示的公网主机名和端口 | 笔记本配置、Argo CD 注册 |
| 业务域名 | cpolar HTTP 隧道提供的 HTTPS 地址 | 最终浏览器验收 |

建议打开三个终端。Windows PowerShell 默认在 `E:\S\cicd-gitops-single-node` 执行。另两个终端分别 SSH 登录构建机和控制机。页面转发命令会占用终端，另开窗口运行。

## 1. 部署架构

两台 ECS 均为 **Ubuntu 22.04，已安装 Docker**；代码使用 **Gitee**；Harbor 暂用构建机公网 IP；笔记本使用 Docker Desktop。**本地 Milvus、MinIO 已存在，复用，不重复安装。** PostgreSQL 和 Redis 由本套 Compose 新建；若它们也已有数据，先按第 12 节迁移，不直接当成全新服务。

| 设备 | 部署内容 | 职责 |
|---|---|---|
| 2 核 8 GB 云构建机 | Docker 中的 Jenkins、Harbor | 拉源码、测试、构建、推送 SHA 镜像、更新独立 GitOps 仓库 |
| 2 核 4 GB 云控制机 | Docker 中的 k3s（k3d）、Argo CD | 读取 GitOps 清单，将应用同步到笔记本集群 |
| Windows 笔记本 | Docker Desktop、k3d/k3s、新建 PostgreSQL/Redis、复用 Milvus/MinIO | 实际运行业务项目 |

Argo CD 是 Kubernetes 控制器，需要一个承载它的 Kubernetes 集群，因此云控制机也创建一个只供管理使用的 k3s。两处 k3s 都通过 k3d 在 Docker 中运行，不启用 Docker Desktop 自带 Kubernetes，不在 Windows 原生安装 k3s。**业务应用位于笔记本，第二台云服务器是 CD 控制机，不是业务运行机。**

```mermaid
flowchart LR
  L[笔记本开发] -->|push| S[Gitee 源码仓库]
  J[8GB ECS：Jenkins] -->|轮询与拉取| S
  J -->|测试及构建 SHA 镜像| H[同机 Harbor HTTPS 公网IP]
  J -->|提交镜像 SHA及digest| G[Gitee 独立 GitOps 仓库]
  A[4GB ECS：Argo CD] -->|轮询| G
  A -->|HTTPS 经唯一 cpolar TCP隧道| K[笔记本 Docker 内 k3s]
  K -->|私有镜像拉取| H
  K --> D[新建 PG/Redis 与既有 Milvus/MinIO]
  U[浏览器] -->|cpolar HTTP/HTTPS隧道| K
```

Jenkins **不执行 kubectl 发布**，也不持有本地 kubeconfig。发布事实保存在 GitOps 仓库。镜像采用完整源码 SHA 标签并在清单中固定 digest，避免标签内容变化。GitOps 提交的自身 SHA 与源码 SHA 不同，这是正常的；镜像标签及 Pod 的 `cicd/source-sha` 注解都指向源码提交。

## 2. 端口与唯一 TCP 隧道

你当前 cpolar 只有一个 TCP 隧道：`18.tcp.cpolar.top:12222 → 本机5432`。**把这一条改为指向 `127.0.0.1:6445`，不再暴露 PG。** 保留其公网地址是否可行以 cpolar 控制台为准；修改后用在线隧道列表显示的实际地址配置本项目。无需第二条 TCP 隧道。

| 入口 | 用途 | 本地目标 |
|---|---|---|
| 唯一 cpolar TCP 隧道 | Argo CD 访问本地 Kubernetes API，TLS 原样转发 | `127.0.0.1:6445` |
| cpolar HTTP/HTTPS 域名 | 业务页面/API | `http://127.0.0.1:18080` |
| 本机端口 15432 | 本地调试 PG，不穿透公网 | 新 PG 容器 5432 |
| 本机端口 16379 | 本地调试 Redis，不穿透公网 | 新 Redis 容器 6379 |

现有 HTTP 隧道原来指向 `localhost:8080`：若它就是本项目入口，将目标改成 `localhost:18080`；如果 8080 是其他业务，则保持原隧道并按套餐能力新增 HTTP 隧道。这里业务固定使用 18080，以免与原 8080 服务冲突。不能用普通 HTTP 隧道承载 k3s API。

### 2.1 在笔记本调整 cpolar

1. 先确认数据库客户端已经断开远程连接。修改目标后，原公网地址不再提供 PostgreSQL 服务。
2. 打开 cpolar 管理界面，进入「隧道管理 → 隧道列表」，编辑当前指向 5432 的 TCP 隧道。保留原有的地址预留设置，只将本地目标改成 `127.0.0.1:6445`。如果界面只接受端口，填写 `6445`。
3. 保存并启用，进入「状态 → 在线隧道列表」。记下 TCP 公网地址，去掉 `tcp://` 前缀。此时 k3s 尚未启动，要到第 7 节才能测试 API。
4. 确认原 8080 网站的用途。若本项目接管该入口，在第 11 节本机页面正常后再把 HTTP 目标切换到 18080，减少中断时间。

例如 cpolar 修改后仍显示 `18.tcp.cpolar.top:12222`，则：

```powershell
$ApiServer = 'https://18.tcp.cpolar.top:12222'
$ApiTlsSan = '18.tcp.cpolar.top'
```

cpolar 控制台虽然称它为 TCP 地址，Argo 使用的 URL 必须是 **https://**，因为流量里面是 Kubernetes TLS；不能填 `tcp://`。TLS 由本地 k3s 终止，使用导出的集群 CA 验证，不能开启 insecure。cpolar 应运行在 Windows 主机上，能连接上述 loopback 地址；如果 cpolar 自身在 Docker 容器里，容器的 localhost 不是 Windows，需改成可访问主机的地址并重新设计端口绑定，不能直接套用本手册。

cpolar 的 TCP 隧道创建与后台运行见[官方文档](https://www.cpolar.com/docs)。公网 TCP 主机名变化会影响 k3s 证书 SAN，建议使用套餐支持的固定 TCP 入口。仅端口变化时，重新导出注册 Secret、更新 Application 和 AppProject 的 server 即可；主机名变化时还需更新 k3s 服务证书 SAN。不要为解决证书错误关闭校验，也不要直接删集群丢失数据。

## 3. 前置条件与容量

- 云构建机建议系统/数据盘合计至少 100 GB，控制机至少 40 GB。Harbor 官方最低内存为 4 GB、推荐为 8 GB；与 Jenkins 同处 8 GB 机器仅适合轻量单项目实验，限制一个构建执行器、不启用 Trivy。较重的 Java/前端构建可能仍需升级规格。[Harbor 安装要求](https://goharbor.io/docs/edge/install-config/installation-prereqs/)
- 笔记本建议 32 GB 内存，Docker Desktop 可用内存至少 12–16 GB，并预留镜像/数据盘空间；Milvus 的向量数据规模会显著影响实际需求。先确认现有服务资源占用。
- 两台 ECS 的架构默认 x86_64。脚本不重装或替换已有 Docker。执行前运行 `docker info`、`docker compose version`，Compose 需支持 `up --wait`。
- 两台 ECS、Docker Desktop 和 k3s 都需能访问所选镜像源及软件源；国内网络先验证连通性，不使用关闭 TLS 校验的办法解决下载问题。
- 初始化配置文件会被 Bash source，只能由可信运维人员维护，root 所有、600；不能来自不可信仓库。

阿里云安全组建议：

| 机器 | 入站 | 来源 |
|---|---|---|
| 构建机 | TCP 22 | 笔记本当前公网出口 IP/32 |
| 构建机 | TCP 443（Harbor） | 笔记本公网出口及构建机自身公网出口，按实际 NAT 情况配置 |
| 控制机 | TCP 22 | 笔记本公网出口 IP/32 |

Jenkins、Argo UI 都通过 SSH 本地转发访问，不额外开放公网管理端口。控制机 Kubernetes API 映射到本机 6446，不开放公网；本地 API 只由 cpolar TCP 转发。本方案不开放 PG、Redis、MinIO 控制台到公网。Docker 发布端口可能绕过 UFW，请以安全组与准确的 loopback 绑定控制暴露范围。[Docker Ubuntu 安装与防火墙说明](https://docs.docker.com/engine/install/ubuntu/)

### 3.1 分别检查两台 ECS

在笔记本的两个窗口分别登录。首次连接时用云控制台核对 SSH 主机指纹。

```powershell
ssh ubuntu@BUILD_PUBLIC_IP
ssh ubuntu@CONTROL_PUBLIC_IP
```

两台机器各执行一次以下 Bash 命令。

```bash
hostname
cat /etc/os-release
uname -m
free -h
df -h / /var/lib
sudo docker info --format '{{.ServerVersion}}'
sudo docker compose version
sudo docker ps --format 'table {{.Names}}\t{{.Ports}}'
sudo ss -lntp
```

核对 Ubuntu 22.04 和 x86_64。8 GB 机器检查 80、443、18080，4 GB 机器检查 6446、18443。若端口已有监听，先确认所属服务，避免覆盖已有业务。控制机安装脚本会写入 `/usr/local/bin/k3d` 和 `/usr/local/bin/kubectl`，已有自定义版本时先备份。

### 3.2 检查笔记本

```powershell
Set-Location E:\S\cicd-gitops-single-node
Get-Command git,ssh,scp,docker,k3d,kubectl
docker info --format '{{.OSType}}'
docker compose version
k3d cluster list
docker inspect --format '{{.Name}} {{.State.Status}}' milvus-standalone milvus-minio
Get-NetTCPConnection -State Listen | Where-Object { $_.LocalPort -in 6445,18080,15432,16379 }
```

Docker 应显示 `linux`，两个容器都应为 `running`。最后一条没有输出表示这些端口当前没有监听。如果已经有 `workload` 集群，先检查第 7 节的分步恢复命令，跳过重复建集群。

## 4. 目录与执行顺序

从项目根目录运行本文的 PowerShell 命令。每台设备只使用自己的部署目录。两份仓库模板分别提交到 Gitee。

| 本地目录 | 目标 | 用法 |
|---|---|---|
| [build-server/](build-server/) | 8 GB 构建机 | 整个目录上传到 ~/build-server |
| [control-server/](control-server/) | 4 GB 控制机 | 整个目录上传到 ~/control-server |
| [laptop/](laptop/) | Windows 笔记本 | 在本机运行，真实配置和 .runtime 留在本机 |
| [source/](source/) | Gitee 源码仓库 | 将目录内的文件放到仓库根目录 |
| [gitops/](gitops/) | Gitee GitOps 仓库 | 将 apps/ 放到仓库根目录 |

先配置 cpolar 并准备两个仓库，再按第 6 至 10 节依次安装构建机、笔记本与控制机，运行 Jenkins 首次构建，最后注册 Argo CD 应用。第 11 节用于验收和回滚。

在笔记本安装 Git、OpenSSH、kubectl、k3d（从官方发布页获取审核过的版本并加入 PATH），启动 Docker Desktop 的 Linux containers。k3d 会更改当前 kubectl context，但脚本每次都显式使用 `k3d-workload`，不会误操作 Docker Desktop Kubernetes。

```powershell
.\laptop\scripts\local.ps1 -Action Check
docker ps --format "{{.Names}}\t{{.Ports}}"
Copy-Item laptop/config/local.example.ps1 laptop/config/local.ps1
Copy-Item laptop/infra/local/dependencies.env.example laptop/infra/local/.env
New-Item -ItemType Directory -Force laptop/.runtime
```

填写 `laptop/config/local.ps1`：构建机公网 IP `$HarborHost`、唯一 TCP 隧道 `$ApiServer` 和不含端口的 `$ApiTlsSan`、选定的 `$K3sImage`、已填好的 **milvus-standalone / milvus-minio** 容器名以及容器内部端口。MinIO 默认内部9000、Milvus 默认内部19530；不是 Windows 已发布端口。milvus-etcd 与 attu 保持现有配置，脚本不重建或修改它们。

填写 `laptop/infra/local/.env`：新 PG/Redis 的长随机密码、既有 MinIO 的应用访问凭据。该文件只支持一行 `KEY=原始值`，不要加引号；本模板不处理值中的换行或 Compose 变量替换 `$`，选用不含 `$` 的新密码。旧 MinIO 凭据若含 `$`，应在接入前按 Compose 的转义规则与脚本解析一致性调整，不能直接改 MinIO 密码。milvus-minio 是 Milvus 的底层对象存储，业务若也直接使用它，应建立专用访问键和独立 bucket，不能操作 Milvus 原 bucket；Milvus 自身用于存储的原有配置不变。

### 4.1 填写本地配置

用编辑器打开实际配置副本。再次部署时保留原文件，跳过上面的两个 Copy-Item 命令。

```powershell
notepad .\laptop\config\local.ps1
notepad .\laptop\infra\local\.env
```

| local.ps1 变量 | 填法 |
|---|---|
| `$ConnectivityMode` | 保持 `'Domain'`，此模式使用 cpolar TCP |
| `$ApiServer` | `'https://TCP_HOST:TCP_PORT'`，末尾不加斜杠 |
| `$ApiTlsSan` | `'TCP_HOST'`，与上行主机名逐字一致 |
| `$HarborHost` | `'BUILD_PUBLIC_IP'` |
| `$K3sImage` | `'rancher/k3s:v主版本.次版本.补丁-k3s1'`，按实际发布标签填写，记录给控制机复用 |
| `$ClusterName`、`$Namespace`、`$DependencyNetwork` | 保持 `workload`、`demo`、`cicd-deps` |
| `$ControlHost`、`$ControlPrivateIP`、`$TunnelKey` | 只供第 13 节 SSH 备用模式使用，当前可忽略 |

在 .env 填写 `POSTGRES_PASSWORD` 和 `REDIS_PASSWORD`，分别生成随机值。`MINIO_ACCESS_KEY` 和 `MINIO_SECRET_KEY` 填已有 MinIO 的业务访问键。本地脚本会校验这四项，即便演示页面不访问 MinIO 也需要填写。保留两个镜像变量，确认对应版本可拉取。

## 5. 创建两个 Gitee 私有仓库

1. **源码仓库**。复制 `source/` 内的全部内容，包括隐藏文件。仓库根目录应直接包含 `Jenkinsfile`、`Dockerfile`、`scripts/test.sh` 和 `demo/`。接入已有业务时保留业务代码，按项目调整 Dockerfile 和测试脚本。第 9 节的 Jenkins 任务从源码仓库根目录读取 Jenkinsfile。
2. **GitOps 仓库**：把本目录 `gitops/` 下的内容放到新仓库根目录，得到 `apps/demo/deployment.json` 等文件；不是 `gitops/apps/demo`。

两者均使用 main 分支。源码仓库的 Jenkins 拉取身份只读；GitOps 仓库给 Jenkins 独立写入身份，给 Argo 独立只读身份。使用 Gitee 当前支持的 Git HTTPS 用户名/密码或令牌，具体以账户认证策略为准；不要将凭据拼进 URL 或提交仓库。保护 main，避免不可信代码获得发布凭据。GitOps 仓库不配置同一个 Jenkins Pipeline，避免循环构建。

### 5.1 在 Gitee 网页建仓

分别新建 `cicd-app`、`cicd-gitops`，选择私有。在同一个空间下创建两个空仓库，首次推送前不要自动生成 README、许可证或 .gitignore。若仓库已有提交，先克隆到单独目录再合并模板，跳过下面的空仓库初始化命令。

### 5.2 从笔记本首次推送

先打开 `source/Jenkinsfile`，将 HARBOR 的默认值 `BUILD_PUBLIC_IP` 改为构建机公网 IP，将 GITOPS_URL 默认值完整替换为 `https://gitee.com/YOUR_OWNER/cicd-gitops.git`。保留 IMAGE_PATH 为 `demo/app`。保存后执行下面命令。`git -C` 会让两个目录分别成为独立仓库，部署配置留在外面。

```powershell
$Owner = 'YOUR_OWNER'
git config --get user.name
git config --get user.email
git -C gitops init -b main
git -C gitops remote add origin "https://gitee.com/$Owner/cicd-gitops.git"
git -C gitops add apps
git -C gitops diff --cached --stat
git -C gitops commit -m "Initialize demo manifests"
git -C gitops push -u origin main
```

若 Git 提示缺少身份，在对应仓库执行 `git -C gitops config user.name "你的名字"` 和 `git -C gitops config user.email "你的邮箱"`，源码仓库将 gitops 换成 source。推送遇到认证提示时使用有写入权限的个人身份。

```powershell
git -C source init -b main
git -C source remote add origin "https://gitee.com/$Owner/cicd-app.git"
git -C source add Dockerfile Jenkinsfile .dockerignore demo scripts/test.sh
git -C source diff --cached --stat
git -C source commit -m "Initialize demo pipeline"
git -C source push -u origin main
git -C source rev-parse HEAD
```

记录最后一行的 40 位源码 SHA。在 Gitee 确认两仓默认分支均为 main，源码仓库首页能看到 Jenkinsfile，清单仓库首页能看到 apps。此时清单中的 `BOOTSTRAP` 是占位值，等第 9 节构建成功后才注册应用。

## 6. 在 8 GB 云构建机首次安装 Harbor 和 Jenkins

**现在两项服务都没安装是正常的。** `build.env` 是安装前的配置单。只需提供这台 ECS 的公网 IPv4。初始化脚本负责生成证书、两份新密码和配置文件，安装脚本再根据配置下载并启动服务。此时无需 Harbor 账号、机器人令牌、Jenkins 密码或 Gitee 凭据。

### 6.1 在 Windows 笔记本上传新版目录

本地预下载模式使用 `build-server/vendor/harbor-offline-installer-v2.15.5.tgz`。若下载中断，等待旧进程退出后在项目根目录运行 `python build-server/scripts/download-harbor.py` 续传。只有 SHA256 校验通过后才会生成正式的 .tgz 文件。不要上传 .ranges 或 .part 临时文件。若缺少正式包，安装脚本会回退到服务器下载。

若目录中同时有 jenkins.tar 和 jenkins.tar.sha256，安装器会校验并导入 Jenkins 基础镜像。系统软件包、Docker CLI 和 Jenkins 插件仍需联网。

打开 PowerShell，下面的 `203.0.113.10` 是示例地址。换成阿里云控制台中 **8 GB 构建机** 的公网 IP。登录用户如果不是 ubuntu，也要替换。

```powershell
Set-Location E:\S\cicd-gitops-single-node
$BuildIP = '203.0.113.10'
scp -r .\build-server "ubuntu@${BuildIP}:~/"
ssh "ubuntu@$BuildIP"
```

之前上传过旧版目录也需要重新上传，确保服务器有新脚本和模板。以下命令在 SSH 登录后的 Ubuntu 终端执行。

### 6.2 生成 build.env 和 HTTPS 证书

```bash
sudo apt-get update
sudo apt-get install -y python3 openssl
sudo docker info --format '{{.ServerVersion}}'
sudo docker compose version
ls ~/build-server/scripts
```

确认 Docker 和 Compose 都输出版本，目录中有 `init-build.py`、`create-harbor-cert.sh` 和 `setup-build.sh`。构建机的 80、443、18080 端口应处于空闲状态。

**如果之前已按旧文档复制过模板**，先运行以下命令。只输出仍含占位符的字段名，不显示密码。

```bash
sudo awk -F= '/CHANGE_ME|harbor[.]example[.]com/ {print $1}' /opt/cicd/build.env
```

- 文件不存在时直接进行初始化。
- 如果显示字段名，且确认这台机器从未安装过 Harbor，可先执行 `sudo mv -n /opt/cicd/build.env /opt/cicd/build.env.before-init` 保存旧模板。已有同名备份时命令不会覆盖它。
- 如果已有完整配置和匹配的证书，跳过初始化，直接核对配置。已运行的 Harbor 不要重新初始化，修改文件无法重置现有账号密码。

首次初始化时，把下方示例 IP 换成与上一步相同的公网 IP。不要添加 `https://`、端口或斜杠。

```bash
sudo python3 ~/build-server/scripts/init-build.py 203.0.113.10
```

看到“已生成 /opt/cicd/build.env”后，运行以下命令核对非敏感字段。

```bash
sudo stat -c '%U %a %n' /opt/cicd/build.env
sudo grep -E '^(HARBOR_HOST|HARBOR_VERSION|JENKINS_IMAGE|JENKINS_HTTP_PORT)=' /opt/cicd/build.env
```

预期文件属于 root，权限为 600。下面是生成文件的结构示意。两行密码在真实文件里是不同的 32 位随机十六进制字符串，**不用把示例复制回服务器**。

```dotenv
HARBOR_HOST=203.0.113.10
HARBOR_VERSION=2.15.5
HARBOR_OFFLINE_SHA256=18f9d4c47ad603743591e814b6c32136532ba7670132a94f4d9661f0fe46882c
HARBOR_ADMIN_PASSWORD=<自动生成，请勿照抄>
HARBOR_DB_PASSWORD=<自动生成，请勿照抄>
TLS_CERT=/opt/cicd/certs/fullchain.pem
TLS_KEY=/opt/cicd/certs/privkey.pem
JENKINS_IMAGE=jenkins/jenkins:lts-jdk21
JENKINS_HTTP_PORT=18080

```

| 字段 | 用途 |
|---|---|
| HARBOR_HOST | 构建机公网 IP，也是浏览器地址和后续镜像地址中的主机名 |
| HARBOR_VERSION、HARBOR_OFFLINE_SHA256 | 对应 [Harbor v2.15.5 官方发布包](https://github.com/goharbor/harbor/releases/tag/v2.15.5) 和离线包摘要。以后更换版本时两项要一起换 |
| HARBOR_ADMIN_PASSWORD | 安装后首次登录 Harbor 网页时，用户名填 admin，密码取这一项 |
| HARBOR_DB_PASSWORD | Harbor 自己的内部数据库密码，安装程序使用。与笔记本的 PostgreSQL 无关 |
| TLS_CERT、TLS_KEY | 脚本生成的公网 IP 证书和私钥。第 7 节只复制公钥证书 |
| JENKINS_IMAGE | 使用 [Jenkins 官方镜像](https://www.jenkins.io/doc/book/installing/docker/) 的 lts-jdk21 浮动标签。后续重新构建可能取得更新版本 |
| JENKINS_HTTP_PORT | 构建机本地端口 18080，笔记本通过 SSH 转发访问 |

### 6.3 执行安装并取出首次登录密码

现在才开始安装。安装器先下载 Harbor 离线包并校验，再构建 Jenkins 镜像。等待命令完成后检查容器状态。

```bash
sudo bash ~/build-server/scripts/setup-build.sh
sudo docker ps --format 'table {{.Names}}  {{.Status}}'
```

确认 Harbor 和 Jenkins 容器已启动。在自己的可信终端分别执行下列命令，结果不要发到聊天或提交到代码仓库。

```bash
# Harbor 网页用户名为 admin，下面显示初始密码
sudo sed -n 's/^HARBOR_ADMIN_PASSWORD=//p' /opt/cicd/build.env

# Jenkins 首次打开网页时，在 Unlock Jenkins 页面输入下面的解锁码
sudo docker compose -f /opt/cicd/jenkins/compose.yaml exec jenkins cat /var/jenkins_home/secrets/initialAdminPassword
```

安装器下载并校验 Harbor 离线包、配置 HTTPS、持久化到 `/data/harbor`；Jenkins 数据保存到 Docker 命名卷 `cicd_jenkins_home`。Jenkins JVM 上限1GB、容器上限2GB，映射本机18080。自定义 Jenkins 镜像包含 Git、Python、Docker CLI 和 Pipeline/Git/Credentials 插件，并信任 Harbor 证书；宿主机 `/etc/docker/certs.d/公网IP/ca.crt` 同样安装该公钥。

如果 Jenkins 尚未生成初始密码，等启动日志显示初始化完成后重新读取。以下命令均在构建机执行。

```bash
sudo docker compose -f /opt/cicd/jenkins/compose.yaml logs --tail 80 jenkins
sudo docker compose -f /opt/cicd/jenkins/compose.yaml exec jenkins docker version
sudo curl --cacert /opt/cicd/certs/fullchain.pem -sS -o /dev/null -w '%{http_code}\n' https://BUILD_PUBLIC_IP/v2/
```

Jenkins 容器内应能看到 Docker Client 和 Server。未登录的私有仓库通常返回 401，说明 TLS 和仓库入口已通。若出现超时，先检查构建机回访自身公网 IP 的路由。若安装器提示 Harbor 已解压，保留目录和数据，查看上一轮失败的阶段，不要重复解压。

#### 6.3.1 仅修复 Jenkins 构建时的 Bullseye 软件包 404

如果 Harbor 已安装，且 Jenkins 构建日志显示 `bullseye`、`mirrors.ustc.edu.cn` 和多个 deb 文件返回 404，先在笔记本项目根目录上传修复文件。

```powershell
scp .\build-server\infra\jenkins\Dockerfile ubuntu@BUILD_PUBLIC_IP:~/build-server/infra/jenkins/
scp .\build-server\scripts\rebuild-jenkins.sh ubuntu@BUILD_PUBLIC_IP:~/build-server/scripts/
```

在构建机执行以下命令。脚本针对本手册的默认安装目录，先拉取 Jenkins LTS JDK 21 基础镜像，再备份当前 Dockerfile 和 .env，使用基础镜像自带的 Debian 源重新构建 Jenkins。若本机已导入新版 lts-jdk21，可在第一条命令末尾加 `--local` 跳过拉取。

```bash
sudo bash ~/build-server/scripts/rebuild-jenkins.sh
sudo docker compose -f /opt/cicd/jenkins/compose.yaml exec jenkins docker version
```

看到 Docker Client 和 Server 后回到第 6.3 节获取 Jenkins 解锁码。此流程保留 Jenkins 数据卷，不重新安装 Harbor。若第一步卡在 docker pull，故障发生在基础镜像下载阶段，需要先解决 Docker Hub 连通性。

### 6.4 查询 Harbor 登录账号和密码

已经打开两个网页时从这里继续。下方命令在 **8 GB 构建机的 SSH 终端** 执行。当前使用 root 登录，可以省略 sudo。

1. 浏览器打开 `https://构建机公网IP`。首次使用自签证书时，先核对证书指纹。
2. 登录页的用户名输入小写 `admin`。
3. 在构建机运行下面的命令。将输出的单行字符串粘贴到 Harbor 密码框，点击「登录」。不要把输出贴到聊天或发截图。

```bash
sudo sed -n 's/^HARBOR_ADMIN_PASSWORD=//p' /opt/cicd/build.env
```

如果没有输出，检查安装时实际写入 Harbor 的配置。下面的命令只读取管理员初始密码字段。

```bash
sudo python3 -c "import yaml; print(yaml.safe_load(open('/opt/cicd/harbor/harbor/harbor.yml'))['harbor_admin_password'])"
```

**这两处都只记录安装时的密码。** 如果已经在网页改过密码，用修改后的密码。修改 build.env 或重新启动容器不会重置已有账号。若已登录，保持会话，在右上角账号菜单中查看修改密码选项。不要通过删除 Harbor 数据目录解决登录问题。

| 登录或使用场景 | 用户名 | 密码来源 |
|---|---|---|
| Harbor 网页管理 | admin | 上方初始密码或后来设置的新密码 |
| Harbor 内部数据库 | 无需手动登录 | HARBOR_DB_PASSWORD 只供安装器使用 |
| Jenkins 首次解锁 | 无需填写 | 第 6.3 节的 initialAdminPassword |
| Jenkins 日常登录 | 初始化时自建的用户 | 创建该用户时设置的密码 |
| Jenkins 推送镜像 | Harbor 推送机器人完整用户名 | 第 6.6 节创建的推送密钥 |
| 笔记本拉取镜像 | Harbor 拉取机器人完整用户名 | 第 6.6 节创建的只读密钥 |

### 6.5 在 Harbor 新建私有项目

1. 登录后打开左侧「项目 / Projects」，搜索 `demo`。如果已有该项目，直接进入并确认访问级别为私有。
2. 若没有，点「新建项目 / New Project」，名称填 `demo`，不勾选公开访问，存储配额保留默认值，点击确定。
3. 打开项目，确认顶部名称为 demo。第一次进入「镜像仓库 / Repositories」列表为空是正常的。
4. 第 9 节首次推送 `构建机公网IP/demo/app:源码SHA` 后会自动出现 app 仓库。这里的 demo 是 Harbor 项目名，app 是镜像仓库名，Gitee 源码仓库仍叫 cicd-app。

### 6.6 在 demo 内创建两个机器人账户

进入「项目 → demo → 机器人账户 / Robot Accounts」，点击「新建机器人账户」。按表格分别创建两次。若页面先显示权限组，展开 Repository 再选具体操作。

| 名称框填写 | Repository 权限 | 保存到哪里 |
|---|---|---|
| `jenkins-push` | Pull、Push | Jenkins 凭据 `harbor-push` |
| `laptop-pull` | 只勾选 Pull | 笔记本 Bootstrap 的交互提示 |

1. 名称框只输入表中的短名称，选择有效期并记录到期日。无需授予删除镜像、项目管理等权限。
2. 提交后立即复制完整用户名和 Secret，或下载机器人凭据文件并保存在私密位置。不要提交到任一 Gitee 仓库。
3. 完整用户名可能形如 `robot$demo+jenkins-push`。以页面或下载文件中的 name 为准，保留前缀、美元符号和加号。网页输入框直接粘贴，不加引号。
4. 回到列表确认两个机器人均已启用。若原密钥丢失，在对应机器人操作菜单选择刷新密钥，并同步更新 Jenkins 或笔记本上的凭据。刷新后旧密钥会失效。

可在构建机测试推送机器人的登录。输入完整用户名后按回车，再根据提示粘贴 Secret。密码输入时终端不会显示字符。

```bash
registry=$(sudo sed -n 's/^HARBOR_HOST=//p' /opt/cicd/build.env)
read -rp 'Harbor robot username: ' robot
authdir=$(mktemp -d)
docker --config "$authdir" login "$registry" --username "$robot"
docker --config "$authdir" logout "$registry"
rm -f "$authdir/config.json"
rmdir "$authdir"
```

看到 `Login Succeeded` 表示认证成功。实际推送权限在第 9 节验证。若出现 x509 错误，先检查构建机的 `/etc/docker/certs.d/公网IP/ca.crt`。若出现 unauthorized，核对机器人完整用户名、密钥及有效期。[Harbor 项目机器人官方说明](https://goharbor.io/docs/main/working-with-projects/project-configuration/create-robot-accounts/)

### 6.7 完成 Jenkins 网页初始化

已进入 Jenkins 首页可从第 4 步开始。若页面断开，在笔记本 PowerShell 运行 `ssh -N -L 18081:127.0.0.1:18080 root@BUILD_PUBLIC_IP` 并保持窗口运行，然后打开 `http://localhost:18081`。

1. **Unlock Jenkins** 页面输入第 6.3 节得到的 Jenkins 解锁码。
2. **Customize Jenkins** 页面选择「选择插件来安装」。使用离线补丁的环境已预置插件，取消额外下载或跳过安装，继续创建用户。
3. 创建首个管理员，记录自己的账号和密码。仅通过本机隧道访问时，Jenkins URL 可填写 `http://localhost:18081/`。保存后进入首页。
4. 进入「系统管理 → 插件 → 已安装」，搜索 Pipeline、Git、Credentials Binding、Pipeline: Declarative 和 Git Client。确认插件已启用，首页「新建任务」能选择「流水线 / Pipeline」。
5. 进入「系统管理 → 节点 → Built-In Node → 配置」，将执行器数量设为 1 并保存。该节点可使用宿主机 Docker socket，只让可信用户修改任务和 Jenkinsfile。

### 6.8 在 Jenkins 中保存三组凭据

打开「系统管理 / Manage Jenkins → 凭据 / Credentials → 系统 / System → 全局凭据 / Global credentials (unrestricted) → 添加凭据 / Add Credentials」。若看到 Stores scoped to Jenkins，先选其中的 System。

每组凭据单独创建一次。类型选择 `Username with password`，范围选择 `Global`。ID 需要手动输入，不能留空让 Jenkins 随机生成。

| ID | Username | Password | Description 可填写 |
|---|---|---|---|
| `harbor-push` | 第 6.6 节推送机器人的完整用户名 | 该机器人的 Secret | 推送到 Harbor demo |
| `gitee-source-read` | 有 cicd-app 读取权限的 Gitee 用户名 | 该身份可用于 Git HTTPS 的密码或令牌 | 读取源码 |
| `gitee-gitops-write` | 有 cicd-gitops 的 main 写权限的 Gitee 用户名 | 该身份可用于 Git HTTPS 的密码或令牌 | 更新部署清单 |

每次点击「创建 / Create」后返回列表，检查 ID 是否完全一致。若 ID 已存在，先核对用途，需更换密钥时点该条记录的「更新」。`laptop-pull` 留给笔记本，不放到 Jenkins。[Jenkins 凭据说明](https://www.jenkins.io/doc/book/using/using-credentials/)

**完成标志** 为 Harbor 中有私有项目 demo 和两个启用的机器人，Jenkins 中有三个指定 ID，且可新建流水线。接下来执行第 7 节。运行 Bootstrap 时依次输入 laptop-pull 的完整用户名和 Secret。第 9 节直接复用已建凭据。

## 7. 在另一台 Windows x64 笔记本部署

### 7.0 使用便携包准备目标机

将 `laptop-deploy.zip` 复制到运行 Docker Desktop、Milvus、MinIO 和 cpolar 的目标电脑下载目录。仅在目标机执行以下 PowerShell 命令。选用长期保留的目录，k3d 节点会挂载里面的证书。首次解压时使用新目录，已有部署时不要覆盖配置。

```powershell
Expand-Archive "$env:USERPROFILE\Downloads\laptop-deploy.zip" -DestinationPath C:\cicd
Set-Location C:\cicd
$env:Path = "C:\cicd\laptop\.runtime;$env:Path"
powershell -NoProfile -ExecutionPolicy Bypass -File .\laptop\prepare.ps1
```

1. 先启动 Docker Desktop 的 Linux 容器环境，确认两个原有容器处于运行状态。脚本会检查工具、容器和已有配置。
2. 第一次提示输入 8 GB 构建机公网 IPv4，第二次输入 cpolar 在线隧道显示的公网主机名和端口，例如 `18.tcp.cpolar.top:12222`。以实际显示为准。6445 是目标电脑的本地端口。
3. 脚本通过 root 的 SSH 下载 Harbor 公钥证书。确认目标电脑出口 IP 已获构建机安全组 22、443 端口授权。若目标电脑没有 SSH 权限，可先用有权限的设备取回公钥证书并复制到 `C:\cicd\laptop\.runtime\harbor-ca.crt` 后重试。不要复制私钥。用构建机 `sha256sum /opt/cicd/certs/fullchain.pem` 对照脚本打印的文件摘要。
4. 运行 `notepad C:\cicd\laptop\infra\local\.env`，填入已有 MinIO 的业务访问键 MINIO_ACCESS_KEY 和 MINIO_SECRET_KEY，保存文件。新 PG 和 Redis 的密码已随机生成。配置模板默认使用 k3d 配套的 rancher/k3s:v1.35.5-k3s1。
5. 确认 Docker Desktop 当前上下文指向目标机本地引擎，再执行下方命令。新开 PowerShell 后重新执行 Set-Location 和 PATH 两行。首次启动需要联网获取 k3s、PG、Redis 等镜像。

```powershell
docker context show
powershell -NoProfile -ExecutionPolicy Bypass -File .\laptop\scripts\local.ps1 -Action Bootstrap
```

按提示输入 laptop-pull 的完整机器人用户名和密钥。成功后直接进入第 7.1 节检查。第 10 节的集群注册文件从这台目标电脑传出，若直接传到控制机，需允许目标电脑访问控制机 SSH。注册文件含密钥，不要发到聊天中。第 8 节的控制机安装文件仍在原电脑。

### 手动准备方式（已完成 7.0 时跳过）


在构建机导出 Harbor 公钥证书，私钥留在构建机。

```bash
sudo install -m 0644 /opt/cicd/certs/fullchain.pem /home/ubuntu/harbor-ca.crt
openssl x509 -in /home/ubuntu/harbor-ca.crt -noout -fingerprint -sha256
```

回到笔记本执行下载。

```powershell
scp ubuntu@BUILD_PUBLIC_IP:/home/ubuntu/harbor-ca.crt laptop/.runtime/harbor-ca.crt
```

笔记本可用 `certutil -hashfile laptop/.runtime/harbor-ca.crt SHA256` 与服务器 `sha256sum` 比较文件指纹，确认未取错证书。

先在 cpolar 把唯一 TCP 隧道本地目标改为 `127.0.0.1:6445`，记录真实公网主机和端口，填配置。创建集群前确认 SAN 主机名正确；集群创建后改配置文件不会自动重签服务证书。

```powershell
.\laptop\scripts\local.ps1 -Action Bootstrap
```

Bootstrap 顺序执行：

1. 创建共享 Docker 网络 `cicd-deps`，创建 k3d 集群 `workload`，将 Harbor CA 只读配置到节点信任路径，API 映射127.0.0.1:6445，业务 NodePort 映射127.0.0.1:18080。
2. 创建 demo 命名空间和 Argo 命名空间级授权。
3. 检查已有 Milvus/MinIO 容器运行状态，并**追加**加入 cicd-deps 网络，不改原有网络、数据卷、端口、启动参数。
4. Compose 启动新 PostgreSQL 与 Redis，等待健康检查；创建 Kubernetes Service/EndpointSlice，指向四个依赖在共享 Docker 网络中的 IP。
5. 创建应用 Secret（PG/Redis密码、既有MinIO应用凭据）；交互输入 Harbor **只读机器人**用户名与 token，创建 imagePullSecret。
6. 导出只对 demo 命名空间授权的 Argo 集群注册 Secret 到 `laptop/.runtime/argocd-cluster.json`。

这里通过 Kubernetes Service 名 `postgres`、`redis`、`milvus`、`minio` 访问依赖，不依赖 Pod 是否能解析 Docker 网络别名。**依赖容器被重建、IP变化或 Docker 网络变动后，重跑 Dependencies 刷新 EndpointSlice：**

```powershell
.\laptop\scripts\local.ps1 -Action Dependencies
.\laptop\scripts\local.ps1 -Action PullSecret    # 机器人token轮换时
.\laptop\scripts\local.ps1 -Action ExportCluster # API地址/注册凭据变化时
```

Bootstrap 面向首次部署，不会跳过已存在的 k3d 集群；中途失败时按上面独立 Action 续跑，不要删集群重来。现有容器若使用 host 网络或不能接入 bridge 网络，脚本会失败，需要先按实际网络设计调整，不能停止它们强行迁移。

新 PG/Redis 的数据分别在 `cicd-local_postgres_data`、`cicd-local_redis_data`；已有 Milvus/MinIO 的数据仍在原位置。业务凭据文件和 `laptop/.runtime` 都不能进 Git；建议限制当前 Windows 用户读取该目录。Argo 使用长期 ServiceAccount token，仅授权 demo，能够读取该命名空间 Secret；妥善保管并定期轮换，不导出集群管理员 kubeconfig给云端。

### 7.1 检查笔记本各阶段

```powershell
k3d cluster list
kubectl --context k3d-workload get nodes
docker compose --env-file laptop/infra/local/.env -f laptop/infra/local/compose.yaml ps
kubectl --context k3d-workload -n demo get svc,endpointslice
kubectl --context k3d-workload -n demo get secret harbor-pull app-secrets argocd-deployer-token
Test-Path laptop/.runtime/argocd-cluster.json
```

核对节点为 Ready，postgres 和 redis 为 healthy，四个依赖均有 Service 和带地址的 EndpointSlice，三个 Secret 均能查到，最后一项返回 True。此时业务 Deployment 还未创建，暂时不用检查 18080。

### 7.2 在交给 Argo CD 前验证隧道

在笔记本执行以下只读命令。它通过公网入口检查 Kubernetes API，同时使用本机已有的集群 CA 进行验证。不要把本机管理员 kubeconfig 上传到 ECS。

```powershell
. .\laptop\config\local.ps1
kubectl --context k3d-workload --server="$ApiServer" --request-timeout=15s get --raw=/readyz
```

预期返回 `ok`。如果入口限制来源，可以在第 10 节通过控制机验证。若本机直连成功但指定公网地址失败，检查 TCP 隧道本地端口、地址和证书 SAN。若尚未生成注册文件，在确认 token 就绪后单独运行 `.\laptop\scripts\local.ps1 -Action ExportCluster`。

## 8. 云控制机：Docker 内的 Argo CD

**已有集群出现 rollout 超时** 时，从项目根目录执行以下 PowerShell 命令，只上传修复脚本。

```powershell
scp .\control-server\scripts\use-imported.py root@CONTROL_PUBLIC_IP:/root/
```

在 4 GB 控制机执行 `python3 /root/use-imported.py`。脚本先检查 k3d-control-server-0 的 CRI 镜像，必要时读取 /opt/cicd/pause-3.6-amd64.tar、/opt/cicd/argo-images.tar 或宿主 Docker 同名镜像。缺少镜像会列出名称并停止，补齐后重跑。全部就绪后只修补 argocd 命名空间内以 argocd- 开头的 Deployment 和 StatefulSet 的拉取策略。执行 `cicd-kubectl -n argocd get pods -w` 确认所有组件就绪。不要重新应用原始清单，否则会恢复 Always。

控制机工具包内含 pause。三个 Argo CD 组件的 Linux amd64 镜像另存于 control-server/vendor/argo-images.tar。k3d 首次创建节点仍需要 Docker 可用的节点及辅助镜像。

若 pause 已导入且缺少 Argo CD、Dex 和 Redis，在当前电脑项目根目录执行：

```powershell
scp .\control-server\vendor\argo-images.tar .\control-server\vendor\argo-images.tar.sha256 root@CONTROL_PUBLIC_IP:/opt/cicd/
```

在 4 GB 控制机校验并运行已上传的修复脚本。若脚本在 /root/control-server/scripts/ 下，请替换命令中的路径。

```bash
cd /opt/cicd
sha256sum -c argo-images.tar.sha256 && python3 /root/use-imported.py
cicd-kubectl -n argocd get pods -w
```

等待各组件 READY 的分子与分母一致后按 Ctrl+C 退出。若仍有异常，执行 `cicd-kubectl -n argocd get events --sort-by=.lastTimestamp | tail -20` 查看最近事件。

本地预下载模式使用 k3d v5.9.0、kubectl v1.35.0 和 Argo CD v3.6.6。若 control-server/vendor 下三个文件齐全，在上传目录并创建 /opt/cicd/vendor 和 control.env 后执行以下命令，跳过下方三条 curl 下载命令。模板中的摘要对应这套文件，更换版本时同步更换摘要。K3S_IMAGE 已预填，Argo CD 组件使用预先导入的镜像。

```bash
sudo cp ~/control-server/vendor/{k3d-linux-amd64,kubectl,argocd-install.yaml} /opt/cicd/vendor/
sudo nano /opt/cicd/control.env
```

在笔记本项目根目录执行 `scp -r control-server ubuntu@CONTROL_PUBLIC_IP:~/`，然后在控制机执行以下命令。

```bash
sudo mkdir -p /opt/cicd/vendor
sudo cp ~/control-server/config/control.env.example /opt/cicd/control.env
sudo chmod 600 /opt/cicd/control.env
```

从官方来源下载并保存固定版本文件（下面变量需先填，不使用 latest）：

```bash
K3D_VERSION='v已选版本'
KUBECTL_VERSION='v与k3s匹配的版本'
ARGOCD_VERSION='v已选版本'
sudo curl -fL "https://github.com/k3d-io/k3d/releases/download/${K3D_VERSION}/k3d-linux-amd64" -o /opt/cicd/vendor/k3d-linux-amd64
sudo curl -fL "https://dl.k8s.io/release/${KUBECTL_VERSION}/bin/linux/amd64/kubectl" -o /opt/cicd/vendor/kubectl
sudo curl -fL "https://raw.githubusercontent.com/argoproj/argo-cd/${ARGOCD_VERSION}/manifests/install.yaml" -o /opt/cicd/vendor/argocd-install.yaml
sha256sum /opt/cicd/vendor/k3d-linux-amd64 /opt/cicd/vendor/kubectl /opt/cicd/vendor/argocd-install.yaml
sudo nano /opt/cicd/control.env
```

与官方校验/签名信息比对后，把文件 SHA256 填入配置；记录版本与下载来源供后续复现。仅自己计算下载文件的哈希只能锁定文件内容，不能代替来源真实性验证。选择与 k3d 支持范围一致的 k3s 镜像和与 Kubernetes 兼容的 Argo 版本；两端可使用相同 k3s 版本，kubectl 与服务端保持官方支持的版本偏差。参考 [k3d Releases](https://github.com/k3d-io/k3d/releases)、[k3s Releases](https://github.com/k3s-io/k3s/releases)、[Argo CD Releases](https://github.com/argoproj/argo-cd/releases)。模板不将未联合验证的最新版本强行组合。

### 8.1 填写 control.env

三条下载命令与配置的对应关系如下。保留配置模板中的绝对路径，校验值只复制 sha256sum 输出每行最左侧的 64 个字符。

| 下载文件 | 路径变量 | 校验值变量 |
|---|---|---|
| k3d-linux-amd64 | K3D_BINARY | K3D_SHA256 |
| kubectl | KUBECTL_BINARY | KUBECTL_SHA256 |
| argocd-install.yaml | ARGOCD_MANIFEST | ARGOCD_MANIFEST_SHA256 |

把 `K3S_IMAGE` 填成与笔记本 `$K3sImage` 相同的镜像全名。下载使用的版本变量只在当前 Bash 会话有效，重新登录后要重新赋值。

```bash
sudo grep -c CHANGE_ME /opt/cicd/control.env
sudo ls -lh /opt/cicd/vendor
```

占位符计数应为 0，三个文件都应存在且非空。安装过程中等待节点就绪和 Argo CD 镜像下载。如果中途超时，先运行 `sudo k3d cluster list`。若 control 已存在并已生成 cicd-kubectl，可用 `sudo cicd-kubectl -n argocd get events --sort-by=.lastTimestamp` 查找拉取或资源错误。

### 8.2 获取管理员密码并转发页面

```bash
sudo bash ~/control-server/scripts/setup-control.sh
sudo cicd-kubectl -n argocd get pods
sudo cicd-kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d
echo
sudo cicd-kubectl -n argocd port-forward --address 127.0.0.1 svc/argocd-server 18443:443
```

port-forward 保持运行。笔记本另开终端：

```powershell
ssh -N -L 18443:127.0.0.1:18443 ubuntu@CONTROL_PUBLIC_IP
```

访问 `https://localhost:18443`，使用 admin 和初始密码登录，核对服务证书并修改管理员密码。该 UI 不需要 cpolar；使用的是 SSH，不占 cpolar 的 TCP 隧道配额。不要将 UI 或控制集群管理员 API 暴露公网。

## 9. Jenkins 配置与首次构建

本节目标是让 Jenkins 从 Gitee 读取 `cicd-app/main`，测试、构建并推送 Harbor 镜像，再把镜像引用写入 `cicd-gitops/main`。本节可以在 Argo CD 尚未注册集群时完成。完成后再执行第 10 节。

| 操作位置 | 本节做什么 |
|---|---|
| 当前管理电脑 | 打开网页、管理两个 Gitee 仓库、核对版本 |
| 8 GB 云构建机 | 运行 Jenkins 和 Harbor，检查 Docker 和镜像源 |
| 4 GB 云控制机和目标笔记本 | 本节无需登录或重新安装 |

### 9.1 打开管理页面

已打开 Jenkins 和 Harbor 的用户直接进入 9.2。若 Jenkins 页面打不开，在管理电脑 PowerShell 新开一个窗口，替换公网 IP 后执行以下命令，保持窗口运行。

```powershell
ssh -N -L 18081:127.0.0.1:18080 root@BUILD_PUBLIC_IP
```

浏览器访问 [Jenkins](http://localhost:18081/)，使用初始化时创建的管理员登录。另开标签页访问 `https://BUILD_PUBLIC_IP`，使用 Harbor 管理员登录。若忘记初始密码，参阅第 6.4 节。

### 9.2 检查 Gitee 文件和流水线默认参数

1. 打开 Gitee 源码仓库 `cicd-app`，切到 `main`。首页应直接看到 `Jenkinsfile`、`Dockerfile`、`scripts/test.sh` 和 `demo/`。若首页只有 source 目录，按第 5 节调整仓库结构，流水线使用仓库根目录作为构建上下文。
2. 打开 `cicd-gitops` 的 `main` 分支，确认有 `apps/demo/deployment.json`、`apps/demo/kustomization.yaml`、`apps/demo/service.yaml` 和 `apps/demo/configmap.yaml`。首次发布前 image 中包含 BOOTSTRAP 属于正常情况。
3. 回到 `cicd-app`，打开 `Jenkinsfile`。如果仓库在离线补丁发布前已创建，搜索 `command -v jq`。若未找到，先将本项目 [source/Jenkinsfile](source/Jenkinsfile) 的 jq 更新逻辑合并到 Gitee 版本。离线 Jenkins 已带 jq，旧版只调用 Python 可能失败。
4. 在 Gitee 点击编辑，找到 `parameters` 段。只改表中的默认值，保留参数名。下面示例假设构建机 IP 为 `203.0.113.10`、Gitee 空间路径为 `myteam`，实际使用时替换这两个值。

| 参数 | 示例 defaultValue | 如何确定 |
|---|---|---|
| HARBOR | `203.0.113.10` | 与登录 Harbor 的公网 IP 一致，不带 https://、路径或末尾斜杠 |
| IMAGE_PATH | `demo/app` | demo 为已创建的私有项目，app 为镜像仓库 |
| GITOPS_URL | `https://gitee.com/myteam/cicd-gitops.git` | 在清单仓库点击克隆，复制 HTTPS 地址 |

5. 提交修改到 main。若主分支受保护，先走合并请求。确认 main 上的文件已无 BUILD_PUBLIC_IP、YOUR_OWNER、YOUR_GITOPS。记录这次提交的完整 40 位 SHA。自动轮询构建会使用默认值，只改某一次手动构建参数无法替代这一步。

### 9.3 检查 8 GB 构建机

在 8 GB 服务器以 root 执行。下方以本手册的离线 Jenkins 安装为准。

```bash
cd /opt/cicd/jenkins
docker compose ps
docker compose exec -T jenkins sh -ec 'git --version && docker version && docker buildx version && jq --version'
docker compose exec -T jenkins curl -sS -o /dev/null -w '%{http_code}\n' https://gitee.com/
docker image inspect nginx:stable-alpine --format '{{.Id}}'
```

- Jenkins 容器应在运行，docker version 应输出 Client 和 Server。若只有 Client 或提示 permission denied，检查 `stat -c %g /var/run/docker.sock` 与 `grep '^DOCKER_GID=' .env` 是否一致。不要把 Docker socket 改为全员可写。
- Gitee 返回 200 或重定向状态表示能访问首页。仓库访问权限在 9.5 检查。
- **之前 Docker Hub 拉取失败时尤其注意**，离线安装 Jenkins 只解决 Jenkins 自身启动。示例 Dockerfile 仍使用 `nginx:stable-alpine`，且 Jenkinsfile 的 `docker build --pull` 会尝试更新基础镜像。若构建机可联网，执行 `docker pull nginx:stable-alpine` 验证后继续。若无法拉取，按下面的离线分支处理。

#### 仅在无法访问 Docker Hub 时执行

在可以访问 Docker Hub 的 Docker Desktop 电脑上打开 PowerShell。若本机已有对应 Linux amd64 镜像，可跳过 pull。

```powershell
docker pull --platform linux/amd64 nginx:stable-alpine
docker image inspect nginx:stable-alpine --format '{{.Os}}/{{.Architecture}}'
docker save -o nginx-base.tar nginx:stable-alpine
scp .\nginx-base.tar root@BUILD_PUBLIC_IP:/opt/cicd/
```

确认上面显示 linux/amd64。在构建机执行以下命令。

```bash
docker load -i /opt/cicd/nginx-base.tar
docker image inspect nginx:stable-alpine --format '{{.Id}}'
docker compose exec -T jenkins docker image inspect nginx:stable-alpine --format '{{.Id}}'
```

两边镜像 ID 应一致。回到 Gitee 的 `cicd-app/Jenkinsfile`，把 `docker build --pull --label` 改成 `docker build --pull=false --label`，保留同一行其余部分，提交到 main 并重新记录源码 SHA。这个选项仅取消强制更新，仍需确保构建器能看到已加载的基础镜像。若使用单独的 buildx 容器构建器，检查 `docker buildx ls`，优先使用宿主 Docker 默认构建器。已使用自定义业务 Dockerfile 时，按实际 FROM 镜像逐个检查。

### 9.4 检查 Jenkins 凭据

在 Jenkins 首页选择「系统管理 → 凭据 → 系统 → 全局凭据」。如果第 6.8 节已创建以下三项，检查 ID 后继续。缺少的项目点击「添加凭据」，类型选 Username with password，范围选 Global，按下表填写。ID 区分大小写，Description 只供阅读。

| ID | Username 和 Password | 谁会用 |
|---|---|---|
| `gitee-source-read` | 可读取 cicd-app 的 Gitee 用户名及 Git HTTPS 凭据 | 任务配置里的源码检出 |
| `harbor-push` | 完整的 Harbor 推送机器人用户名及 Secret，保留 $ 和 + | Build and push |
| `gitee-gitops-write` | 可读取 cicd-gitops 并推送 main 的 Gitee 用户名及 Git HTTPS 凭据 | Update GitOps |

如果 GitOps 主分支启用保护，确认机器人被允许按照仓库规则推送。当前脚本直接推送 main，仅允许合并请求的仓库需要另行适配。笔记本的 laptop-pull 凭据留在本地集群。

### 9.5 新建流水线任务

1. Jenkins 首页点击左侧「新建任务 / New Item」。任务名建议填写 `cicd-app-main`。已有同名任务时直接进入该任务，点击「配置 / Configure」。
2. 选择「流水线 / Pipeline」，点击确定。若没有该类型，检查第 6.7 节的 Pipeline 和 Declarative 插件是否已启用。
3. 在「常规 / General」可填描述“构建 cicd-app 并更新 cicd-gitops”。保留默认选项。参数、并发和轮询均由 Jenkinsfile 管理，无需在网页重复创建。
4. 「构建触发器 / Triggers」初次配置保持默认。首次读取 Jenkinsfile 后，`pollSCM('H/2 * * * *')` 会安排约每两分钟检查源码变更。无需开放 Jenkins 的公网端口或配置 Gitee Webhook。
5. 滚动到最下方「流水线 / Pipeline」，按以下表格设置。

| Jenkins 页面字段 | 选择或填写 |
|---|---|
| Definition / 定义 | Pipeline script from SCM |
| SCM | Git |
| Repository URL | `https://gitee.com/myteam/cicd-app.git`，myteam 替换为真实空间路径 |
| Credentials / 凭据 | 选择 `gitee-source-read` 对应条目 |
| Branches to build → Branch Specifier | 将默认 `*/master` 改成 `*/main`，只留这一条 |
| Repository browser | Auto 或默认 |
| Additional Behaviours | 留空 |
| Script Path / 脚本路径 | `Jenkinsfile`，首字母大写，无目录前缀 |
| Lightweight checkout / 轻量级检出 | 首次可取消勾选，便于从日志检查完整检出过程 |

6. 如果仓库地址下方出现红色 Failed to connect to repository，先核对 HTTPS 克隆地址、凭据和 main 分支。确认没有错误后点击「保存 / Save」。不要在此处选择 cicd-gitops，否则会读取错误的 Jenkinsfile。

### 9.6 首次手动执行

若首次日志出现 `HARBOR: unbound variable`，请返回任务首页刷新，选「带参数构建」，填写构建机公网 IP、`demo/app` 和实际 GitOps 仓库 HTTPS 地址。这个错误发生在 docker login 之前。若旧流水线没有参数页，检查 Gitee 的 main 分支 Jenkinsfile 是否包含 parameters 和将 params 映射到 environment 的配置。把本地模板合并进远端时保留真实 IP、仓库地址和已有的离线构建设置。

1. 进入 `cicd-app-main`，点击「立即构建 / Build Now」。首次通常还没有参数页，任务会读取 main 分支中的默认值。
2. 如果显示「带参数构建 / Build with Parameters」，逐项核对 HARBOR、IMAGE_PATH 和 GITOPS_URL，再点 Build。若参数仍是旧值，本次先手动更正，同时检查 Gitee 上的默认值。
3. 点击左侧「构建历史」中的最新编号，例如 #1，再点击「控制台输出 / Console Output」。记录日志中 Checking out Revision 对应的源码 SHA。
4. 按下表逐段检查，最后应看到 `Finished: SUCCESS`。第一次构建可能需要下载应用依赖，任务总超时为 40 分钟。

| 阶段 | 应观察到的结果 | 失败时优先检查 |
|---|---|---|
| 加载 Jenkinsfile | 日志显示从 cicd-app 读取 Jenkinsfile | 仓库、脚本路径、分支和读凭据 |
| Source and test | 检出 main，演示检查通过 | scripts/test.sh、demo 文件及实际测试命令 |
| Build and push | Login Succeeded，推送后输出 sha256 摘要 | Docker 权限、基础镜像、Harbor 证书和机器人 |
| Update GitOps | 出现 deploy 提交和 main 推送记录，或内容相同无需更新 | jq、写凭据、分支保护和清单路径 |

构建结束会执行 deleteDir 清空工作区。需要排障时查看 Console Output，不要依赖事后在 Workspace 中找临时文件。

### 9.7 核对发布版本

1. **Gitee → cicd-app → 提交记录**。找到这次 Jenkins 检出的提交，复制完整 SHA。构建过程中若有人又提交，以该次日志为准。
2. **Harbor → 项目 → demo → 镜像仓库 → app → 制品**。找到标签等于完整源码 SHA 的制品，复制其 sha256 摘要。
3. **Gitee → cicd-gitops → main → apps/demo/deployment.json**。打开文件，检查 `spec.template.metadata.annotations["cicd/source-sha"]` 等于源码 SHA，`spec.template.spec.containers[0].image` 格式为 `构建机IP/demo/app:源码SHA@sha256:镜像摘要`。确认 BOOTSTRAP 已被替换。
4. 清单仓库最新提交消息通常为 `deploy: source 源码SHA`。该提交自己的 Git SHA 与源码提交不同。后续 Argo CD 显示的是清单仓库版本。

若当前管理电脑按第 5 节准备了本地 gitops 仓库，可在项目根目录执行下面的 PowerShell 命令。输入 Jenkins 本次检出的完整 SHA，不依赖当前电脑源码是否已同步。

```powershell
git -C gitops pull --ff-only origin main
if ($LASTEXITCODE -ne 0) { throw '清单仓库更新失败' }
$sha = (Read-Host 'Jenkins 检出的完整源码 SHA').Trim()
if ($sha -notmatch '^[0-9a-f]{40}$') { throw '请输入 40 位 SHA' }
$pod = (Get-Content -Raw gitops/apps/demo/deployment.json | ConvertFrom-Json).spec.template
$image = $pod.spec.containers[0].image
$image
if ($pod.metadata.annotations.'cicd/source-sha' -ne $sha -or $image -notmatch ":$sha@sha256:[0-9a-f]{64}$") {
    throw '源码版本与 GitOps 镜像不一致'
}
```

### 9.8 常见错误和重试

| Console Output 关键词 | 处理步骤 |
|---|---|
| Could not find credentials / credentialsId | 按 9.4 核对 ID、凭据类型及作用域，确保任务可以访问 |
| Couldn't find any revision | 检查 main 是否已推送，分支设为 `*/main` |
| docker: permission denied | 按 9.3 核对 socket 组 ID。修改 .env 后，在构建机 Jenkins 目录执行 `docker compose up -d --no-build --pull never --force-recreate jenkins` |
| x509: certificate signed by unknown authority | 检查 8 GB 机器 `/etc/docker/certs.d/构建机公网IP/ca.crt` 与第 6 节证书一致，HARBOR 不含协议 |
| unauthorized / denied | 确认使用 jenkins-push 完整名称，机器人未过期并同时拥有 demo 项目 Pull 和 Push 权限 |
| load metadata / registry-1.docker.io | 回到 9.3，检查业务基础镜像和 --pull 选项 |
| python3: not found | 检查 Gitee 版本是否包含 jq 分支，并在 Jenkins 容器执行 jq --version |
| rejected / non-fast-forward | 检查清单 main 最新提交及机器人写权限，保留他人提交，不要强推 |
| 标签不可变导致重试失败 | 先核对 Harbor 中已存在的 SHA 和制品摘要。若仅写清单失败，可在清单仓库通过审核补齐该版本的 image 和 source-sha，避免覆盖原镜像 |

**第 9 节完成条件** 为 Jenkins 构建成功、Harbor 可查到对应制品、清单文件的源码 SHA 和镜像摘要一致。接下来到 4 GB 控制机执行第 10 节。若 Argo CD 本身仍未 Ready，可以先完成本节，再处理控制机问题。

## 10. 用 Argo CD 将 Gitee 清单同步到目标笔记本

本节使用已安装的脚本。4 GB 控制机运行 Argo CD，运行 Docker Desktop 和 cpolar 的另一台 Windows 笔记本提供目标集群。8 GB 的 8.138.91.45 只提供 Harbor 和 Jenkins。下方控制机登录账号按 root 编写。

### 10.1 先确认发布版本和 Argo CD 状态

打开 [Gitee 部署清单](https://gitee.com/San_gitee/cicd-gitops/blob/main/apps/demo/deployment.json)，检查 `spec.template.spec.containers[0].image`。应类似 `8.138.91.45/demo/app:完整源码SHA@sha256:摘要`。若仍显示 BOOTSTRAP、旧 IP 或旧版本，先完成第 9 节的 GitOps 推送。可以先执行 10.2 至 10.4，暂缓 10.5。仅有 Harbor 镜像不能证明 Jenkins 已提交清单。

在 **4 GB 控制机** 执行以下命令。

```bash
cicd-kubectl get nodes
cicd-kubectl -n argocd get pods
ls /root/control-server/scripts/register-{repo,application}.sh
ls /root/control-server/infra/argocd/application.yaml
```

节点应为 Ready，argocd-server、argocd-repo-server、argocd-application-controller 和 Redis 的 READY 分子分母应一致。如果脚本缺失，在管理电脑项目根目录用 `scp -r control-server/scripts control-server/infra root@CONTROL_PUBLIC_IP:/root/control-server/` 补传目录，无需重装控制机。

### 10.2 在实际运行应用的笔记本验证 cpolar

在目标笔记本打开 PowerShell。以下命令假定便携包解压在 C:\cicd。保持此窗口，下一步继续使用。

```powershell
Set-Location C:\cicd
$env:Path = "C:\cicd\laptop\.runtime;$env:Path"
. .\laptop\config\local.ps1
$ApiServer
$HarborHost
kubectl --context k3d-workload get nodes
kubectl --context k3d-workload -n demo get secret harbor-pull app-secrets argocd-deployer-token
kubectl --context k3d-workload --server="$ApiServer" --request-timeout=15s get --raw=/readyz
```

- `$ApiServer` 必须为当前 cpolar TCP 公网主机和端口组成的 HTTPS 地址。仅当在线列表仍显示原地址时才使用 `https://18.tcp.cpolar.top:12222`。本地目标为 127.0.0.1:6445。
- `$HarborHost` 应为 `8.138.91.45`。如果之前写成 139，先核对节点的 registries.yaml、Harbor 公钥证书和拉取凭据。仅修改 Windows 配置文件不会自动更新已运行节点。
- 节点应为 Ready，三个 Secret 存在，最后返回 ok。如果报 x509 错误，先分清是 cpolar 的 k3s API 证书还是拉取 Harbor 镜像时的证书。不要关闭 TLS 校验。

### 10.3 通过 SSH 注册目标集群

在上一步的 **目标笔记本 PowerShell** 中运行。提示时填写 4 GB 云控制机公网 IP。目标笔记本的出口 IP 需要能访问该机 TCP 22。首次连接核对主机指纹。注册文件包含长期 token，下面只通过 SSH 标准输入传输，不需要把文件复制到云端目录。

```powershell
$ControlIP = Read-Host '4 GB 控制机公网 IP'
powershell -NoProfile -ExecutionPolicy Bypass -File .\laptop\scripts\local.ps1 -Action ExportCluster
if ($LASTEXITCODE -ne 0) { throw '导出失败，停止注册' }
$file = '.\laptop\.runtime\argocd-cluster.json'
$cluster = Get-Content -Raw -Encoding UTF8 $file | ConvertFrom-Json
$auth = $cluster.stringData.config | ConvertFrom-Json
if (!$auth.tlsClientConfig.caData -or !$auth.bearerToken -or $cluster.stringData.server -ne $ApiServer) { throw '请核对集群 CA、Token 和公网地址' }
Get-Content -Raw -Encoding UTF8 $file | ssh -T "root@$ControlIP" "/usr/local/sbin/cicd-kubectl apply -f -"
if ($LASTEXITCODE -ne 0) { throw 'SSH 注册失败，保留文件以便重试' }
Remove-Item -LiteralPath $file
Remove-Variable cluster,auth
```

预期为 `secret/laptop-cluster created`、`configured` 或 `unchanged`。如 SSH 登录使用密码，请在本地 SSH 提示时输入。不要把 token 或 JSON 内容发到聊天。

### 10.4 在 4 GB 控制机注册 Gitee 清单仓库

```bash
bash /root/control-server/scripts/register-repo.sh
```

| 脚本提示 | 输入内容 |
|---|---|
| Gitee GitOps HTTPS URL | `https://gitee.com/San_gitee/cicd-gitops.git` |
| Gitee read-only account username | 能读取此私有仓库的 Gitee 账号 |
| Gitee password/token accepted by Git HTTPS | 该账号的 Git HTTPS 凭据，输入时终端不回显 |

结果应为 `secret/gitee-gitops created` 或已更新。进入 Argo CD → Settings → Repositories，核对仓库地址及连接状态。Settings → Clusters 应显示 laptop-k3s。首次注册且尚无应用时，集群状态可能仍为 Unknown，创建应用后复查。若页面已关闭，按第 8.2 节重新打开转发。

### 10.5 在 4 GB 控制机创建应用并自动同步

确认 10.1 的清单版本正确后执行以下命令，自动读取已注册的地址，避免手抄错误。

```bash
cd /root/control-server
repo=$(cicd-kubectl -n argocd get secret gitee-gitops -o jsonpath='{.data.url}' | base64 -d)
server=$(cicd-kubectl -n argocd get secret laptop-cluster -o jsonpath='{.data.server}' | base64 -d)
printf 'GitOps=%s\nKubernetes=%s\n' "$repo" "$server"
```

确认第一行是 cicd-gitops，第二行是目标笔记本的 cpolar HTTPS 地址。核对无误后在同一个终端执行。

```bash
printf '%s\n%s\n' "$repo" "$server" | bash scripts/register-application.sh
cicd-kubectl -n argocd get appproject laptop
cicd-kubectl -n argocd get application demo -w
```

脚本创建项目 laptop 和应用 demo，直接跟踪 main 分支 apps/demo，目标命名空间为 demo。自动同步已启用，清单移除已托管资源时会自动清理，手工修改可能被自动恢复。无需再在网页创建同名应用。看到 Synced 和 Healthy 后按 Ctrl+C 结束观察。

### 10.6 核对部署结果

在 Argo CD → Applications → demo 查看资源树，展开 Deployment、ReplicaSet 和 Pod。如果长时间没有就绪，在 **控制机** 执行以下命令查看原因。

```bash
cicd-kubectl -n argocd get application demo -o jsonpath='{range .status.conditions[*]}{.type}{" "}{.message}{"\n"}{end}'
cicd-kubectl -n argocd get application demo -o jsonpath='{.status.operationState.message}{"\n"}'
```

在 **目标笔记本** 的 PowerShell 执行以下命令。

```powershell
kubectl --context k3d-workload -n demo get deploy,pods,svc
kubectl --context k3d-workload -n demo get events --sort-by=.lastTimestamp
(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:18080/health).Content
```

| 现象 | 首先检查 |
|---|---|
| repository authentication failed | 10.4 的 Gitee 凭据和 URL，确认有权限读取 cicd-gitops |
| connection timeout | cpolar TCP 隧道是否在线、控制机出站能否访问实际公网端口 |
| Unauthorized 或 Forbidden | 目标集群 demo 的 SA、RoleBinding 和 token，重新执行 10.3 |
| ImagePullBackOff | 目标笔记本事件中的 registry IP、证书、harbor-pull 和镜像标签 |
| Synced 但未 Healthy | 查看目标笔记本 Pod 事件、app-secrets 及 readiness 探针 |
| 本机健康但公网页面失败 | cpolar HTTP 隧道是否指向本机 18080，TCP 隧道仍保留给 6445 |

本机 /health 返回 ok 后，继续第 11 节的第二次发布与回滚验收。

## 11. 验收、业务接入与回滚

控制机查看：

```bash
sudo cicd-kubectl -n argocd get application demo -o jsonpath='{.status.sync.status}{" "}{.status.health.status}{"\n"}'
```

应输出 `Synced Healthy`；笔记本查看：

```powershell
.\laptop\scripts\local.ps1 -Action Status
kubectl --context k3d-workload -n demo get pods -o wide
kubectl --context k3d-workload -n demo get deploy demo -o jsonpath='{.spec.template.spec.containers[0].image}'
kubectl --context k3d-workload -n demo get deploy demo -o jsonpath='{.spec.template.metadata.annotations.cicd/source-sha}'
```

访问本机 `http://localhost:18080/` 和业务 cpolar HTTPS 域名，应显示新页面；`/health` 应返回 ok。修改 demo/index.html 提交到源码 main，再次确认 Jenkins、Harbor、GitOps 与页面一致。**示例 Nginx 不会实际使用数据库/向量库**，因此页面成功仅验证部署链路，不代表四项依赖的业务连接已验证。

接真实项目时替换 Dockerfile、测试入口和 Kubernetes 容器资源；应用监听 `0.0.0.0:8080`，提供 `/health`，按实际语言将 configmap/secret 的变量名改成应用需要的格式。PG/Redis/MinIO/Milvus 地址在集群内使用服务名，不要写 localhost。业务访问已有 Milvus 的认证若已开启，另行在本地 app-secrets 中加入对应用户名/密码/token，不能把它放 ConfigMap。新 PG 默认库 app、用户 app；MinIO bucket 和对象访问权限需按业务初始化，脚本不会创建或删除已有 bucket。

回滚应在**独立 GitOps 仓库** revert 出问题的部署提交并 push main，Argo 自动回到上一版 image/digest。不要直接在 Argo UI 强行回滚后任由自动同步覆盖，不要把 `kubectl rollout undo` 当持久回滚。回滚所需镜像 digest 必须仍存在 Harbor。数据库变更不随镜像回滚，采用兼容迁移并备份。

必须补做故障验收：测试失败时不推镜像/不改 GitOps；发布错误镜像时 Argo 报不健康；revert 恢复健康；断开 cpolar 时 Argo 报连接错误，恢复隧道后重新同步；重启 Docker Desktop 后依赖与集群能恢复。本脚本不会在健康失败时自动改写 GitOps 回退，以免与自动同步互相覆盖。

### 11.1 用第二次发布验证自动化

在笔记本修改 `source/demo/index.html`，加入可识别的版本文字，例如“第二次发布”。保存后执行以下命令。

```powershell
git -C source diff -- demo/index.html
git -C source add demo/index.html
git -C source commit -m "Show second demo release"
git -C source push origin main
git -C source rev-parse HEAD
```

等待 Jenkins 轮询并完成构建，再运行第 9.7 节的版本核对。确认 Argo CD 显示新 GitOps 提交已同步后，在笔记本执行以下检查。

```powershell
kubectl --context k3d-workload -n demo rollout status deployment/demo --timeout=180s
kubectl --context k3d-workload -n demo get pods -o wide
(Invoke-WebRequest -UseBasicParsing http://127.0.0.1:18080/).Content
```

页面应包含刚添加的文字。此时再从其他网络打开 cpolar 的业务 HTTPS 域名，确认公网入口也能看到同一版本。

### 11.2 回滚演练

仅在已有两个成功版本且需要回退时执行。先确认 Jenkins 没有正在进行的发布，拉取最新清单并找到需要撤销的 `deploy: source ...` 提交。

```powershell
git -C gitops pull --ff-only origin main
git -C gitops status --short
git -C gitops log -5 --oneline -- apps/demo/deployment.json
```

工作区干净后，将下面的占位符替换为上一步左侧的 GitOps 提交号。先检查该提交是否只包含预期变更。

```powershell
git -C gitops show --stat GITOPS_COMMIT
git -C gitops revert --no-edit GITOPS_COMMIT
git -C gitops push origin main
```

若出现冲突，先停止推送，使用 `git -C gitops revert --abort` 取消未完成的撤销。回滚成功后重新检查 Synced、Healthy 和页面内容。此时部署版本应与旧版一致，源码 main 仍保留新提交。下一次源码构建前应修复或撤销引发问题的源码改动。

## 12. 数据保护、启动恢复与排障

**已有 Milvus/MinIO 原数据不迁移、不清空。** 本地脚本只追加网络连接。旧 PG 如果有数据，新建 PG 不会自动继承；先逻辑导出 `pg_dump`，测试恢复到新容器，核对记录及业务再切换。已有 Redis 如需复用，同理应改配置/脚本，而非直接启动空实例。

不要运行 `docker compose down -v`、删除现有数据目录或清空 Docker Desktop。备份应覆盖：Harbor `/data/harbor`、Harbor配置和证书、Jenkins命名卷、两端k3d的数据和必要配置、PG逻辑备份、Redis持久数据、已有Milvus/MinIO官方一致性备份、Gitee仓库和Secret安全副本。Milvus备份要覆盖其元数据与对象数据，不能只复制单个容器目录。镜像保留策略至少保护当前与待回滚版本。

Docker Desktop 需要保持运行，笔记本不能休眠，cpolar 保持后台在线。桌面退出或笔记本断网时业务与 CD 都会受影响，本架构适合开发/验证环境，不能作为高可用生产承诺。重启后可执行 `k3d cluster start workload`，确认既有容器运行，再跑 Dependencies 刷新IP；控制机使用 `sudo k3d cluster start control`。

| 问题 | 优先检查 |
|---|---|
| Harbor x509 unknown authority | 宿主机 `/etc/docker/certs.d/IP/ca.crt`、Jenkins信任、k3d节点CA挂载；不是只在浏览器装证书 |
| Harbor SAN不匹配 | 镜像地址是否与证书IP一致，公网IP变更需重签和分发 |
| Jenkins无法推送 | Harbor项目是否存在、机器人Pull+Push权限、构建机访问自身公网IP、证书信任 |
| Argo集群连接超时 | 唯一TCP隧道是否改到6445、cpolar在线地址、Docker Desktop运行状态 |
| Argo证书主机名错误 | ApiTlsSan是否包含cpolar真实TCP主机名，server地址是否已变化 |
| Argo显示集群无权限 | cluster Secret namespaces=demo，SA/RoleBinding是否存在；不能拿过期token替代长期注册凭据 |
| ImagePullBackOff | Harbor可达性、节点CA、harbor-pull有效期、命名空间及镜像digest是否存在 |
| Milvus/MinIO连接失败 | 现有容器名、内部端口、共享网络IP、EndpointSlice及应用认证；重建容器后重跑Dependencies |
| 新PG/Redis unhealthy | 旧命名卷是否已有不同密码、资源不足、日志；改变env不会自动改变旧库密码 |
| 应用一直Progressing | readiness、启动耗时、资源限制、业务日志；不能只看Jenkins绿色 |
| GitOps无更新 | 测试/推送是否成功、Gitee写入权限、main冲突、仓库路径apps/demo是否正确 |
| HTTP域名打不开业务 | 先本机curl18080，再检查HTTP隧道目标是否仍为8080 |

常用排障：

```powershell
docker compose --env-file laptop/infra/local/.env -f laptop/infra/local/compose.yaml ps
docker compose --env-file laptop/infra/local/.env -f laptop/infra/local/compose.yaml logs --tail 100
kubectl --context k3d-workload -n demo describe pod POD_NAME
kubectl --context k3d-workload -n demo logs deployment/demo --tail=100
kubectl --context k3d-workload -n demo get svc,endpointslice
docker network inspect cicd-deps
```

云构建机/控制机定期检查磁盘和内存，清理缓存时保留在用镜像与回滚digest。不要随意执行 `docker system prune -a --volumes`。证书、Gitee凭据、Harbor机器人和ServiceAccount token均需记录到期与轮换流程。

## 13. 可选：不用 cpolar 的 API 备用通道

主方案只占一条 cpolar TCP 隧道。若将来改用反向 SSH，可把该隧道完全腾出：本地配置 ConnectivityMode=SSH，ApiTlsSan=控制机私网IP，ApiServer=`https://控制机私网IP:16445`，在控制机单独配置受限tunnel账号、`AllowTcpForwarding remote`、`GatewayPorts clientspecified` 与 `PermitListen 私网IP:16445`，再执行 local.ps1 -Action Tunnel。必须限制22来源、主机指纹和密钥权限，16445不得对公网开放。当前setup-control不会自动启用该备用通道，不要在未配置sshd时直接运行。更换通道涉及本地证书SAN与集群注册，先计划再操作。

## 14. 验证范围与参考

示例项目支持检查从源码提交到页面更新的流程。容器名已预填。请按环境填写云端 IP、cpolar 实际地址、版本和凭据。尚未在两台 ECS 和 Docker Desktop 上完成端到端验收。

参考：[k3d服务暴露与NodePort](https://k3d.io/stable/usage/exposing_services/)、[Argo声明式配置](https://argo-cd.readthedocs.io/en/latest/operator-manual/declarative-setup/)、[Jenkins Docker安装](https://www.jenkins.io/doc/book/installing/docker/)、[Harbor机器人权限](https://goharbor.io/docs/main/working-with-projects/project-configuration/create-robot-accounts/)、[cpolar隧道文档](https://www.cpolar.com/docs)。
