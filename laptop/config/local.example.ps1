$ClusterName = 'workload'
$K3sImage = 'rancher/k3s:v1.35.5-k3s1' # 选定版本的 Docker 标签，版本中的 + 改为 -
$ControlHost = 'CONTROL_PUBLIC_IP'
$ControlPrivateIP = '10.0.0.20'
$TunnelKey = "$env:USERPROFILE/.ssh/cicd_tunnel"
$HarborHost = 'harbor.example.com'
$Namespace = 'demo'
$DependencyNetwork = 'cicd-deps'
$ConnectivityMode = 'Domain' # Domain = cpolar TCP 入口，或 SSH 备用方案
$ApiServer = 'https://YOUR_TCP_HOST.cpolar.top:YOUR_TCP_PORT'
$ApiTlsSan = 'YOUR_TCP_HOST.cpolar.top' # 只填当前 TCP 隧道的主机名，不含协议/端口
$HarborCA = "$PSScriptRoot/../.runtime/harbor-ca.crt"

$ExistingMilvusContainer = 'milvus-standalone'
$ExistingMinioContainer = 'milvus-minio'
# Container internal service ports, not published Windows host ports.
$MilvusPort = 19530
$MinioPort = 9000
