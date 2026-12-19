param(
  [ValidateSet('Check','Bootstrap','Init','Dependencies','PullSecret','ExportCluster','Tunnel','Status')]
  [string]$Action = 'Check',
  [string]$Config = "$PSScriptRoot/../config/local.ps1"
)
$ErrorActionPreference = 'Stop'
function Native([string]$Exe, [string[]]$Arguments) {
  & $Exe @Arguments
  if ($LASTEXITCODE -ne 0) { throw "$Exe failed: $LASTEXITCODE" }
}
function Capture([string]$Exe, [string[]]$Arguments) {
  $result = & $Exe @Arguments
  if ($LASTEXITCODE -ne 0) { throw "$Exe failed: $LASTEXITCODE" }
  return ($result -join "`n")
}
function WriteJson($Value, $Path) {
  $json = ConvertTo-Json -InputObject $Value -Depth 30
  [IO.File]::WriteAllText($Path, $json, (New-Object Text.UTF8Encoding($false)))
}
if ($Action -eq 'Check') {
  foreach ($t in @('docker','kubectl','k3d','ssh')) { Get-Command $t -ErrorAction Stop | Select-Object Name,Source }
  Native docker @('info')
  return
}
if (!(Test-Path $Config)) { throw 'Copy config/local.example.ps1 to config/local.ps1 first.' }
. $Config
if ($Namespace -ne 'demo' -or $ClusterName -notmatch '^[a-z0-9-]+$') { throw 'This template requires namespace demo and a valid cluster name.' }
$context = "k3d-$ClusterName"
$runtime = Join-Path $PSScriptRoot '../.runtime'
New-Item -ItemType Directory -Force $runtime | Out-Null
$runtime = (Resolve-Path $runtime).Path
switch ($Action) {
  'Bootstrap' {
    & $PSCommandPath -Action Init -Config $Config
    & $PSCommandPath -Action Dependencies -Config $Config
    & $PSCommandPath -Action PullSecret -Config $Config
    & $PSCommandPath -Action ExportCluster -Config $Config
  }
  'Dependencies' {
    if ($DependencyNetwork -ne 'cicd-deps') { throw 'Compose requires network cicd-deps.' }
    $compose = Join-Path $PSScriptRoot '../infra/local/compose.yaml'
    $envFile = Join-Path $PSScriptRoot '../infra/local/.env'
    if (!(Test-Path $envFile)) { throw 'Copy infra/local/dependencies.env.example to infra/local/.env and configure passwords.' }
    $vars = @{}
    foreach ($line in Get-Content $envFile) {
      if ($line -match '^([A-Z_]+)=(.*)$') { $vars[$matches[1]]=$matches[2] }
    }
    foreach ($k in @('POSTGRES_PASSWORD','REDIS_PASSWORD','MINIO_ACCESS_KEY','MINIO_SECRET_KEY')) {
      if (!$vars[$k] -or $vars[$k] -eq 'CHANGE_ME') {
        throw "Set $k in infra/local/.env (single-line raw values; no quotes)."
      }
    }
    foreach ($existing in @($ExistingMilvusContainer,$ExistingMinioContainer)) {
      if (!$existing -or $existing -match 'CHANGE_ME') { throw 'Set existing Milvus/MinIO container names first.' }
      $detail = Capture docker @('inspect',$existing) | ConvertFrom-Json
      if (!$detail[0].State.Running) { throw "Existing container $existing is not running." }
      if (!$detail[0].NetworkSettings.Networks.PSObject.Properties[$DependencyNetwork]) {
        Native docker @('network','connect',$DependencyNetwork,$existing)
      }
    }
    Native docker @('compose','--env-file',$envFile,'-f',$compose,'up','-d','--wait','--wait-timeout','420')
    # Kubernetes Service + EndpointSlice provides reliable DNS to external Docker containers.
    # Refresh these endpoints after recreating/moving any dependency container.
    $services = @(
      @{Name='postgres';Container=(Capture docker @('compose','--env-file',$envFile,'-f',$compose,'ps','-q','postgres'));Port=5432},
      @{Name='redis';Container=(Capture docker @('compose','--env-file',$envFile,'-f',$compose,'ps','-q','redis'));Port=6379},
      @{Name='milvus';Container=$ExistingMilvusContainer;Port=$MilvusPort},
      @{Name='minio';Container=$ExistingMinioContainer;Port=$MinioPort}
    )
    $items = @()
    foreach ($service in $services) {
      $detail = Capture docker @('inspect',$service.Container) | ConvertFrom-Json
      $ip = $detail[0].NetworkSettings.Networks.PSObject.Properties[$DependencyNetwork].Value.IPAddress
      if (!$ip) { throw "Missing shared-network IP for $($service.Name)" }
      $items += @{apiVersion='v1';kind='Service';metadata=@{name=$service.Name;namespace=$Namespace};
        spec=@{ports=@(@{name='tcp';port=[int]$service.Port;targetPort=[int]$service.Port})}}
      $items += @{apiVersion='discovery.k8s.io/v1';kind='EndpointSlice';
        metadata=@{name="$($service.Name)-docker";namespace=$Namespace;labels=@{'kubernetes.io/service-name'=$service.Name;'endpointslice.kubernetes.io/managed-by'='cicd-local-script'}};
        addressType='IPv4';ports=@(@{name='tcp';protocol='TCP';port=[int]$service.Port});
        endpoints=@(@{addresses=@($ip);conditions=@{ready=$true}})}
    }
    $endpoints = Join-Path $runtime 'dependency-endpoints.json'
    WriteJson @{apiVersion='v1';kind='List';items=$items} $endpoints
    Native kubectl @('--context',$context,'apply','-f',$endpoints)

    $secret = Join-Path $runtime 'app-secrets.json'
    try {
      WriteJson @{apiVersion='v1';kind='Secret';metadata=@{name='app-secrets';namespace=$Namespace};type='Opaque';stringData=@{
        POSTGRES_PASSWORD=$vars['POSTGRES_PASSWORD']; REDIS_PASSWORD=$vars['REDIS_PASSWORD'];
        MINIO_ACCESS_KEY=$vars['MINIO_ACCESS_KEY'];MINIO_SECRET_KEY=$vars['MINIO_SECRET_KEY']}} $secret
      Native kubectl @('--context',$context,'apply','-f',$secret)
    } finally { Remove-Item -LiteralPath $secret -ErrorAction SilentlyContinue }
  }
  'Init' {
    if ($K3sImage -match 'CHANGE_ME') { throw 'Set a reviewed K3sImage version first.' }
    if (!(Test-Path $HarborCA)) { throw 'Copy and verify Harbor public certificate first.' }
    if ($ConnectivityMode -eq 'SSH') {
      $ApiServer = "https://${ControlPrivateIP}:16445"
      $ApiTlsSan = $ControlPrivateIP
    }
    if (!$ApiTlsSan -or $ApiTlsSan -match 'example.com|YOUR_') { throw 'Set the real cpolar TCP hostname/API TLS SAN first.' }
    $networks = Capture docker @('network','ls','--format','{{.Name}}')
    if ($DependencyNetwork -notin ($networks -split '\r?\n')) { Native docker @('network','create',$DependencyNetwork) }
    $registries = @{
      configs = @{
        $HarborHost = @{ tls = @{ ca_file = '/etc/rancher/k3s/certs/harbor-ca.crt' } }
      }
    }
    $regPath = Join-Path $runtime 'registries.yaml'
    WriteJson $registries $regPath
    $caPath = (Resolve-Path $HarborCA).Path.Replace('\','/')
    Native k3d @('cluster','create',$ClusterName,'--image',$K3sImage,
      '--servers','1','--agents','0','--api-port','127.0.0.1:6445',
      '--port','127.0.0.1:18080:30080@server:0','--network',$DependencyNetwork,
      '--k3s-arg',"--tls-san=$ApiTlsSan@server:*",'--registry-config',$regPath,
      '--volume',"${caPath}:/etc/rancher/k3s/certs/harbor-ca.crt:ro@all",'--wait')
    Native kubectl @('--context',$context,'wait','--for=condition=Ready','nodes','--all','--timeout=180s')
    $nsFile = Join-Path $runtime 'namespace.json'
    WriteJson @{apiVersion='v1';kind='Namespace';metadata=@{name=$Namespace}} $nsFile
    Native kubectl @('--context',$context,'apply','-f',$nsFile)
    Native kubectl @('--context',$context,'apply','-f',"$PSScriptRoot/../infra/local/argocd-rbac.yaml")
  }
  'PullSecret' {
    $user = Read-Host 'Harbor pull-only robot username'
    $secure = Read-Host 'Harbor robot token' -AsSecureString
    $ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    $file = Join-Path $runtime 'pull-secret.json'
    try {
      $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
      $auth = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes("${user}:$password"))
      $dc = @{auths=@{$HarborHost=@{auth=$auth}}} | ConvertTo-Json -Depth 10 -Compress
      WriteJson @{apiVersion='v1';kind='Secret';metadata=@{name='harbor-pull';namespace=$Namespace};
        type='kubernetes.io/dockerconfigjson';data=@{'.dockerconfigjson'=[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($dc))}} $file
      Native kubectl @('--context',$context,'apply','-f',$file)
    } finally {
      [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr)
      $password=$null; $auth=$null; $dc=$null
      Remove-Item -LiteralPath $file -ErrorAction SilentlyContinue
    }
  }
  'ExportCluster' {
    if ($ConnectivityMode -eq 'SSH') { $ApiServer = "https://${ControlPrivateIP}:16445" }
    $uri = [uri]$ApiServer
    if ($uri.Scheme -ne 'https' -or $ApiServer -match 'example.com|YOUR_') { throw 'Set real HTTPS ApiServer first.' }
    $cfg = Capture kubectl @('--context',$context,'config','view','--raw','--minify','-o','json') | ConvertFrom-Json
    $secret = Capture kubectl @('--context',$context,'-n',$Namespace,'get','secret','argocd-deployer-token','-o','json') | ConvertFrom-Json
    if (!$secret.data.token) { throw 'ServiceAccount token not ready; retry in a few seconds.' }
    $token = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($secret.data.token))
    $configJson = @{bearerToken=$token;tlsClientConfig=@{insecure=$false;caData=$cfg.clusters[0].cluster.'certificate-authority-data'}} | ConvertTo-Json -Depth 10 -Compress
    $out = Join-Path $runtime 'argocd-cluster.json'
    WriteJson @{apiVersion='v1';kind='Secret';metadata=@{name='laptop-cluster';namespace='argocd';labels=@{'argocd.argoproj.io/secret-type'='cluster'}};
      type='Opaque';stringData=@{name='laptop-k3s';server=$ApiServer;namespaces=$Namespace;clusterResources='false';config=$configJson}} $out
    Write-Host "Sensitive cluster credential exported to $out; transfer securely to control node, apply, then remove both copies."
  }
  'Tunnel' {
    if ($ConnectivityMode -ne 'SSH') { throw 'Domain mode uses your tunnel provider; this action is for SSH fallback only.' }
    if ($ControlPrivateIP -notmatch '^\d+\.\d+\.\d+\.\d+$' -or $ControlHost -notmatch '^[a-zA-Z0-9][a-zA-Z0-9.-]*$') { throw 'Invalid control address.' }
    Native ssh @('-N','-T','-i',$TunnelKey,'-o','ExitOnForwardFailure=yes','-o','ServerAliveInterval=30',
      '-o','ServerAliveCountMax=3','-R',"${ControlPrivateIP}:16445:127.0.0.1:6445","tunnel@$ControlHost")
  }
  'Status' {
    Native kubectl @('--context',$context,'get','nodes')
    Native kubectl @('--context',$context,'-n',$Namespace,'get','deploy,pods,svc')
    Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:18080/health'
  }
}
