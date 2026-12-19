param([string]$Root='D:\CICD')
$ErrorActionPreference='Stop'
function DockerCall {
    $result = & docker @args
    if ($LASTEXITCODE -ne 0) { throw "Docker 命令失败，退出码 $LASTEXITCODE。请检查上方报错。" }
    $result
}
function Query([string]$Sql) {
    DockerCall exec $pg psql -X -w -U $userName -d $db -v ON_ERROR_STOP=1 -At -c $Sql
}
function ChooseValue($label,$value) {
    if (!$value) { $value = Read-Host $label }
    if ($value -notmatch '^[a-zA-Z_][a-zA-Z0-9_-]{0,62}$') { throw "请检查$label，仅支持常规英文名称。" }
    return $value
}
try {
    Write-Host '[1/5] 检查 Docker Desktop 和目标数据库' -ForegroundColor Cyan
    if (!(Get-Command docker -ErrorAction SilentlyContinue)) { throw '请在已安装 Docker Desktop 的目标笔记本运行。' }
    $null = DockerCall version --format '{{.Server.Version}}'
    $file = Join-Path $Root 'hub.env'
    $db = $null
    $userName = $null
    if (Test-Path -LiteralPath $file) {
        $lines = @(Get-Content -LiteralPath $file -Encoding UTF8 | Where-Object { $_ -match '^DATABASE_URL=' })
        if ($lines.Count -ne 1) { throw 'hub.env 应有且仅有一行 DATABASE_URL=...' }
        if ($lines[0] -notmatch '^DATABASE_URL=postgresql(?:\+psycopg2)?://([^:@/]+):[^@/]+@postgres:5432/([^/?#]+)$') {
            throw '仅支持 postgres:5432 上的单库标准连接串。请检查地址、密码编码和库名，不会自动改用其他数据库。'
        }
        $userName=$Matches[1]
        $db=$Matches[2]
        if ($lines[0] -match 'REPLACE|替换为') { throw '请先填写 hub.env 的 DATABASE_URL。' }
        if (Select-String -LiteralPath $file -Pattern '^(BUSINESS|ANALYTICS)_DATABASE_URL=.+' -Quiet) { throw '检测到双库模式，需分别确认备份对象。' }
    } else {
        Write-Warning "未找到 $file，请输入实际业务库信息。本次仅备份，不创建配置。"
    }
    $db=ChooseValue '数据库名称（原模板为 app）' $db
    $userName=ChooseValue '数据库用户名（原模板为 app）' $userName
    $ids=@(DockerCall ps --filter 'label=com.docker.compose.project=cicd-local' --filter 'label=com.docker.compose.service=postgres' --filter 'network=cicd-deps' -q)
    if ($ids.Count -eq 1) { $pg=$ids[0] }
    else {
        DockerCall ps --format 'table {{.Names}}  {{.Image}}  {{.Status}}' | Out-Host
        $pg=Read-Host '未唯一识别，请输入正确的 PostgreSQL 容器名'
        if ($pg -notmatch '^[a-zA-Z0-9][a-zA-Z0-9_.-]*$') { throw '容器名称无效' }
    }
    $name=DockerCall inspect --format '{{.Name}}' $pg
    Write-Host "目标容器 $name   数据库 $db   用户 $userName"
    $actual=Query 'SELECT current_database()'
    if ($actual -cne $db) { throw '数据库名称不一致，已停止。' }
    Write-Host '[2/5] 检查表、数据库大小和 Alembic 版本' -ForegroundColor Cyan
    $size=Query 'SELECT pg_size_pretty(pg_database_size(current_database()))'
    $tables=Query "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema') AND schemaname NOT LIKE 'pg_%'"
    $verTable=Query "SELECT to_regclass('public.alembic_version') IS NOT NULL"
    $versions=@()
    if ($verTable -eq 't') { $versions=@(Query 'SELECT version_num FROM public.alembic_version ORDER BY 1') }
    $rev=if ($versions.Count) { $versions -join ', ' } else { '无版本记录' }
    Write-Host "大小 $size   用户表 $tables   Alembic $rev"
    if ([int]$tables -gt 0) { Query "SELECT schemaname||'.'||tablename FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema') AND schemaname NOT LIKE 'pg_%' ORDER BY 1 LIMIT 15" | Out-Host }
    $dir=Join-Path $Root 'backups\postgres'
    $null=New-Item -Type Directory -Force -Path $dir
    $base=$db+'_'+(Get-Date -Format 'yyyyMMdd_HHmmss')+'_'+[guid]::NewGuid().ToString('N').Substring(0,8)
    $remote="/tmp/$base.dump"
    $dest=Join-Path $dir "$base.dump"
    Write-Host '[3/5] 创建 PostgreSQL 自定义格式备份' -ForegroundColor Cyan
    try {
        DockerCall exec $pg pg_dump -w -U $userName -d $db -Fc -f $remote
        Write-Host '[4/5] 验证归档并复制到笔记本' -ForegroundColor Cyan
        DockerCall exec $pg pg_restore -f /dev/null $remote
        $expected=((DockerCall exec $pg sha256sum $remote) -split '\s+')[0]
        DockerCall cp "${pg}:$remote" "$dest.partial"
        $hash=(Get-FileHash -LiteralPath "$dest.partial" -Algorithm SHA256).Hash
        if ($hash -ne $expected -or (Get-Item -LiteralPath "$dest.partial").Length -eq 0) { throw '备份校验失败，请重新执行。' }
        Move-Item -LiteralPath "$dest.partial" -Destination $dest
    } finally {
        try { DockerCall exec $pg rm -f $remote } catch { Write-Warning "请检查临时文件 $remote" }
    }
    Write-Host '[5/5] 备份完成，归档可读且 SHA256 一致' -ForegroundColor Green
    Write-Host $dest
    $note=if ($versions.Count -eq 0 -and [int]$tables -eq 0 -and $verTable -eq 'f') {
        '未发现用户表。确认目标库后继续第 6 步，首次发布需执行迁移。'
    } elseif ($versions.Count -eq 1 -and $versions[0] -eq 'e2c6f1a9b47d') {
        '版本与本次检查的源码一致。发布前仍需核对实际构建版本。'
    } else { '有表但无版本记录、版本不同或存在多个版本。请先核对表归属和迁移链，不要直接放行发布。' }
    @("Container=$name","Database=$db","Size=$size","Tables=$tables","Revision=$rev","SHA256=$hash",$note) | Set-Content -LiteralPath "$dest.txt" -Encoding UTF8
    Write-Host $note -ForegroundColor Yellow
} catch {
    Write-Host "未完成：$($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
