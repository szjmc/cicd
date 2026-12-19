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

