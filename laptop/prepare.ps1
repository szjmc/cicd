$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$env:Path = "$PSScriptRoot\.runtime;$env:Path"
& .\scripts\local.ps1 -Action Check
if ((docker info --format '{{.OSType}}') -ne 'linux') { throw 'Switch Docker Desktop to Linux containers.' }
foreach ($name in 'milvus-standalone','milvus-minio') {
    if ((docker inspect --format '{{.State.Status}}' $name) -ne 'running') { throw "Start $name first." }
}
if ((Test-Path config/local.ps1) -or (Test-Path infra/local/.env)) {
    throw 'Configuration already exists. Edit config/local.ps1 and infra/local/.env directly.'
}
$ip = Read-Host '8 GB Harbor server public IPv4'
if ($ip -notmatch '^\d+\.\d+\.\d+\.\d+$' -or ![ipaddress]::TryParse($ip,[ref]$null)) { throw 'Invalid IPv4' }
$tcp = (Read-Host 'cpolar public TCP host:port').Trim() -replace '^tcp://',''
if ($tcp -notmatch '^([a-zA-Z0-9.-]+):([0-9]{1,5})$' -or [int]$Matches[2] -notin 1..65535) { throw 'Invalid TCP endpoint' }
$dns = $Matches[1]
$ca = Join-Path $PSScriptRoot '.runtime/harbor-ca.crt'
if (!(Test-Path $ca)) {
    scp "root@${ip}:/opt/cicd/certs/fullchain.pem" $ca
    if ($LASTEXITCODE) { throw 'Copy fullchain.pem to laptop/.runtime/harbor-ca.crt then retry.' }
}
Get-FileHash $ca -Algorithm SHA256 | Format-List Hash
$cfg = Get-Content config/local.example.ps1 -Raw -Encoding UTF8
$cfg.Replace('harbor.example.com',$ip).Replace('YOUR_TCP_HOST.cpolar.top:YOUR_TCP_PORT',$tcp).Replace('YOUR_TCP_HOST.cpolar.top',$dns) | Set-Content config/local.ps1 -Encoding UTF8
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
Get-Content infra/local/dependencies.env.example | ForEach-Object {
    if ($_ -match '^(POSTGRES_PASSWORD|REDIS_PASSWORD)=CHANGE_ME$') {
        $bytes = New-Object byte[] 24
        $rng.GetBytes($bytes)
        $Matches[1] + '=' + [BitConverter]::ToString($bytes).Replace('-','')
    } else { $_ }
} | Set-Content infra/local/.env -Encoding ASCII
$rng.Dispose()
Write-Host 'Verify the certificate hash and fill MINIO_ACCESS_KEY / MINIO_SECRET_KEY in infra/local/.env before Bootstrap.'
