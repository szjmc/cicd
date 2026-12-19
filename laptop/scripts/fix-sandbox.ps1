$ErrorActionPreference = 'Stop'
$node = 'k3d-workload-server-0'
$ctx = 'k3d-workload'
$ctr = @('exec',$node,'ctr','--address','/run/k3s/containerd/containerd.sock','-n','k8s.io','images')
function Import-NodeImage([string]$FileName,[string]$Hash,[string]$Ref) {
    $file = Join-Path $PSScriptRoot $FileName
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $Hash) { throw "Checksum mismatch: $file" }
    $remote = "/tmp/cicd-$([guid]::NewGuid().ToString('N')).tar"
    docker cp $file "${node}:$remote"
    if ($LASTEXITCODE) { throw 'docker cp failed' }
    try {
        docker @ctr import $remote
        if ($LASTEXITCODE) { throw 'containerd import failed' }
        $refs = docker @ctr ls -q
        if ($LASTEXITCODE -or $Ref -notin $refs) { throw "Missing tag: $Ref" }
        Write-Host "Verified $Ref"
    } finally {
        docker exec $node rm -f $remote
    }
}
kubectl --context $ctx get node $node
if ($LASTEXITCODE) { throw 'Check Docker Desktop and k3d-workload context.' }
Import-NodeImage 'pause-3.6-amd64.tar' '19ea2d017eff6332d0b4f8738c447a0af3642bdcd6b14bcbbcdde65924f36143' 'docker.io/rancher/mirrored-pause:3.6'
if (Test-Path (Join-Path $PSScriptRoot 'coredns-1.14.3.tar')) {
    $dns = kubectl --context $ctx -n kube-system get deployment coredns -o json | ConvertFrom-Json
    if ($LASTEXITCODE -eq 0 -and !$dns.status.readyReplicas -and $dns.spec.template.spec.containers[0].image -match '^(docker[.]io/)?rancher/mirrored-coredns-coredns:1[.]14[.]3$') {
        Import-NodeImage 'coredns-1.14.3.tar' '9bcfc1af32bac4a65f4293a1b4660fe0efe83a6a05a8fdde9e9a2349d08d859d' 'docker.io/rancher/mirrored-coredns-coredns:1.14.3'
    }
}
kubectl --context $ctx -n demo get pods -o wide
kubectl --context $ctx -n kube-system get pods -l k8s-app=kube-dns
