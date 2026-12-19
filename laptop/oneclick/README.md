# CrossBorder-AI-Hub 一键发布

适用于已完成 demo 部署的 Windows 笔记本。解压到 D:\CICD\oneclick，保持文件同级。这个包发布 Gitee main 已提交的源码，不上传开发电脑上的未提交文件，不重装基础设施。

## 首次准备

1. 开发电脑确认 https://gitee.com/San_gitee/cicd-app 的 main 根目录有 release/Jenkinsfile.hub、frontend、backend、shared，迁移模板与本包一致。在清单仓库核对 apps/demo 仅有允许替换的演示资源。Argo CD 的 prune 会清理已移除的演示资源。保留回退提交号。
2. 目标笔记本保持 Docker Desktop、原依赖、k3d-workload、cpolar TCP 6445 运行，初次验收前暂停业务 HTTP 隧道。需要 Python 3.9+、Windows PowerShell、ssh、kubectl、docker。没有 Python 时可用 winget install -e --id Python.Python.3.12，安装后重新打开终端。
3. 在能连接构建机的电脑执行 ssh -N -L 18081:127.0.0.1:18080 root@8.138.91.45，保持窗口开启，访问 http://127.0.0.1:18081 。禁用旧任务 cicd-app-main 并等待其结束。确认已有 gitee-source-read、gitee-gitops-write、harbor-push 三项 Jenkins 凭据。不要同时运行其他发布任务。
4. Jenkins 右上角个人账号 → Security / 安全 → API Token → Add new Token，命名 hub-laptop，生成后保存到密码管理器。需要该用户能读取任务配置、构建、确认发布，首次无 hub-main 时还需创建任务权限。勿将令牌保存到本包。只对自己确认的本机 SSH 转发选择 y。
5. 双击 Check.cmd 只检查工具、节点、依赖端点、harbor-pull 类型及活动迁移。只读检查不会连接 Jenkins。若缺少拉取凭据，在 D:\CICD 下执行 .\laptop\scripts\local.ps1 -Action PullSecret 。

## 每次发布

1. 双击 Deploy.cmd。使用 D:\CICD\hub.env，缺失项从集群 hub-env 和原 laptop\infra\local\.env 补充。已存在的 hub.env 优先。没有任何旧配置时默认单 PostgreSQL 库 app、用户 app、Redis DB 0、LLM mock，生成独立 SECRET_KEY。自定义数据库请提前复制 hub.env.example 到 D:\CICD\hub.env 并填写。凭据文件及其备份均为明文，只允许本机管理员和自己读取，不要放进 Git。
2. 填写缺失凭据和可选业务域名。已有可信 18081 隧道输入 y，否则回车由脚本建立临时 SSH 隧道，按需输入构建机 root 登录信息。首次 SSH 连接请核对主机指纹。输入 Jenkins 用户名、个人 API Token，令牌输入时不回显。只使用本机 SSH 转发，无需开放 Jenkins 公网端口。
3. 自动创建或复用 hub-main。已有运行中构建会接续该构建。检查控制台链接和两个镜像的 SHA 是否与计划发布的 main 提交一致。等待镜像推送期间不要关闭窗口。
4. 脚本在 D:\CICD\backups\postgres 创建 .dump 和 .txt 报告，核对目标容器、库名、表归属、Alembic 版本、摘要。备份校验不能代替独立恢复演练。报告里的 e2c6f1a9b47d 是打包时的版本，升级源码后以实际迁移链为准。
5. 确认已在测试库演练、备份可恢复、变更兼容在线旧版本后输入 DEPLOY。每次都会执行 alembic upgrade head。若旧库有表却无迁移记录、版本未知、发现其他业务数据，先退出，不要强行迁移。退出后 Jenkins 可能仍在等待，可在控制台终止。
6. 脚本更新 hub-env，运行 Job，只有 Kubernetes 标记 Complete 后才尝试批准当前 Jenkins 构建。若提示审批接口不可用，请在同一构建点击 Proceed。不要提前在其他窗口批准。等待 GitOps 提交、三项工作负载和本机接口。配置变化时会额外重启 API、Worker 以读取新值。
7. 若原 laptop/config/local.ps1 存在 ControlHost 会尝试 SSH 到控制机查询 Argo CD，否则提示填写控制机地址，留空跳过。若状态暂未更新，可稍后在控制机执行 cicd-kubectl -n argocd get application demo。
8. 本机 http://127.0.0.1:18080/ 验证登录、刷新、异步任务、文件上传和向量检索，确认无演示账号风险后恢复 HTTP 隧道指向 18080。脚本不自动创建业务管理员、不执行 seed、不改动 cpolar 公网开关。数据库和 Redis 验证通过不代表模型、Milvus、MinIO 和外网可用。

## 中断或失败

先核对 Jenkins 构建和 kubectl --context k3d-workload -n demo get jobs,pods。迁移失败时用 kubectl --context k3d-workload -n demo logs job/实际名称 查看原因。备份成功后仍需人工判断异常迁移记录。脚本不自动反向迁移或恢复 Secret。若 Secret 已更新，检查旧配置和现有 Pod。若 Jenkins 已推送清单，先判断是否只需等待 Argo，不要直接重复发布。回退应检查数据库兼容性后在 cicd-gitops 仓库 revert 对应的发布提交。
## Jenkins 401 单独诊断

已建立到构建机的本机 18081 转发后双击 Test-Jenkins.cmd。浏览器登录同一地址后打开 http://127.0.0.1:18081/whoAmI/api/json，取 name 字段作为用户 ID。个人安全设置中新建 API Token，复制生成时显示的值，不要填写网页登录密码或 Token 名称。脚本只访问登录页和身份接口，不触发构建。成功后再运行 Deploy.cmd。
