<#
.SYNOPSIS
  ea-intel Azure 배포(DEV·STG·PROD) — 사용자가 직접 실행한다(DEC-43, 에이전트는 작성·판정만).
.DESCRIPTION
  흐름: 사전 점검(로그인·확장·작업 트리·로컬 시험) → [PROD] 승인 게이트(같은 커밋 STG 엄격 E2E 통과 + 승인 기록)
        → 비밀 준비(Key Vault 기존 값 재사용, 없으면 임의 생성 — 화면·파일에 출력하지 않음)
        → 1차 배포(기반 자원) → EA MCP Entra 앱 보장 → 이미지 빌드(BUILD_PROFILE=환경, PROD만 주석 제거)·푸시
        → 2차 배포(앱·E2E Job) → E2E Job 실행·판정 → 배포 이력 기록(deploy/history/<env>/<id>.json)
  비용이 발생한다. 끝나면 ea-down.ps1로 삭제할 수 있다.
.EXAMPLE
  pwsh infra/azure/scripts/ea-deploy.ps1 -Env stg -DetectIp
  pwsh infra/azure/scripts/ea-deploy.ps1 -Env prod -DetectIp
#>
param(
    [Parameter(Mandatory)][ValidateSet('dev', 'stg', 'prod')][string]$Env,
    [string]$DeployerIp = '',
    [switch]$DetectIp,
    [string]$Location = 'koreacentral',
    [string]$RfcChatbotPrincipalId = '',
    [string]$BudgetEmail = ''   # 월 예산 80%·100% 경보 수신(RG-11). 파일에 남기지 않고 환경변수로만 넘긴다
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
$root = (Resolve-Path (Join-Path $PSScriptRoot '../../..')).Path
Set-Location $root
$prefix = 'eaintel'
$rg = "rg-$prefix-$Env-krc"
$buildProfile = $Env
$secretEnv = 'EA_PG_PASSWORD', 'EA_API_KEY', 'EA_API_KEY_RO', 'EA_ADMIN_PASSWORD'

function Step([string]$m) { Write-Host "==> $m" -ForegroundColor Cyan }
function New-Secret([int]$len = 32) {
    # 영문·숫자만(연결 문자열 URL 인코딩 문제 방지)
    $chars = [char[]]'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'
    $bytes = [byte[]]::new($len); [Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
    -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
}
function Get-KvSecret([string]$vault, [string]$name) {
    if (-not $vault) { return $null }
    try { return (az keyvault secret show --vault-name $vault --name $name --query value -o tsv 2>$null) } catch { return $null }
}

try {
    # ---------- 사전 점검 ----------
    Step '사전 점검'
    $acct = az account show --query '{sub:id, tenant:tenantId}' -o json | ConvertFrom-Json
    if (-not (az extension list --query "[?name=='containerapp'].name" -o tsv)) {
        throw "az containerapp 확장이 필요하다: az extension add -n containerapp"
    }
    docker version --format '{{.Server.Version}}' | Out-Null
    if (git status --porcelain) { throw '커밋되지 않은 변경이 있다 — 배포 이력의 커밋과 실제 소스가 달라진다' }
    $commit = (git rev-parse --short=12 HEAD).Trim()
    $tag = "$commit-$Env"
    if ($DetectIp) { $DeployerIp = (Invoke-RestMethod -Uri 'https://api.ipify.org' -TimeoutSec 10).Trim() + '/32' }
    if ($Env -eq 'prod') {
        Step 'PROD 승인 게이트'
        python -X utf8 tools/deploy_history.py gate --env prod --commit $commit
        if ($LASTEXITCODE -ne 0) { throw 'PROD 게이트 닫힘 — 같은 커밋 STG 배포(엄격 E2E 통과)와 승인 기록이 필요하다' }
    }
    Step '로컬 시험(백엔드·MCP·흐름 주석·배포 이력)'
    Push-Location backend; $env:PYTHONUTF8 = '1'; .venv/Scripts/python -m pytest -q; Pop-Location
    Push-Location mcp_server; ../backend/.venv/Scripts/python -m pytest -q; Pop-Location
    python -X utf8 tools/flow_doc_check.py
    python -X utf8 tools/deploy_history.py verify

    # ---------- 비밀 준비(출력 금지) ----------
    Step '비밀 준비(Key Vault 재사용 또는 생성)'
    $kvName = az keyvault list -g $rg --query '[0].name' -o tsv 2>$null
    $map = @{ EA_PG_PASSWORD = 'pg-admin-password'; EA_API_KEY = 'api-key'; EA_API_KEY_RO = 'api-key-readonly'; EA_ADMIN_PASSWORD = 'admin-password' }
    foreach ($k in $map.Keys) {
        $v = Get-KvSecret $kvName $map[$k]
        if (-not $v) { $v = (New-Secret) + $(if ($k -eq 'EA_ADMIN_PASSWORD') { '9!' } else { '' }) }
        Set-Item -Path "env:$k" -Value $v
    }
    $env:EA_DEPLOYER_IP = $DeployerIp
    $env:EA_BUDGET_EMAIL = $BudgetEmail

    # ---------- 1차 배포 ----------
    Step "1차 배포(기반 자원) $rg"
    $env:EA_DEPLOY_APPS = 'false'; $env:EA_IMAGE_TAG = $tag
    $base = az deployment sub create -l $Location -n "ea-intel-$Env-base" -p "infra/azure/params/$Env.bicepparam" `
        --query 'properties.outputs' -o json | ConvertFrom-Json
    $acr = $base.acrLoginServer.value

    # ---------- EA MCP Entra 앱(G-I1) ----------
    Step 'EA MCP Entra 앱·앱 역할 보장'
    $e2ePid = az identity show -g $rg -n "id-$prefix$Env-e2e" --query principalId -o tsv
    $app = & (Join-Path $PSScriptRoot 'ea-entra-app.ps1') -Env $Env -AssignPrincipalIds (@($e2ePid) + @($RfcChatbotPrincipalId | Where-Object { $_ }))
    $env:EA_MCP_APP_CLIENT_ID = $app.clientId; $env:EA_MCP_APP_ID_URI = $app.identifierUri

    # ---------- 이미지 ----------
    Step "이미지 빌드(BUILD_PROFILE=$buildProfile)·푸시 $acr"
    az acr login -n ($acr -replace '\.azurecr\.io$', '') | Out-Null
    $images = @(
        @{ name = 'ea-intel-backend'; ctx = 'backend' }, @{ name = 'ea-intel-mcp'; ctx = 'mcp_server' },
        @{ name = 'ea-intel-web'; ctx = 'frontend' }, @{ name = 'ea-intel-e2e'; ctx = 'e2e' })
    $built = @()
    foreach ($i in $images) {
        $ref = "$acr/$($i.name):$tag"
        docker build --build-context tools=./tools --build-arg BUILD_PROFILE=$buildProfile --build-arg GIT_COMMIT=$commit -t $ref $i.ctx
        docker push $ref | Out-Null
        $digest = (docker inspect --format '{{index .RepoDigests 0}}' $ref).Split('@')[1]
        $built += @{ name = $i.name; tag = $tag; digest = $digest }
    }

    # ---------- 2차 배포 ----------
    Step '2차 배포(앱·E2E Job)'
    $env:EA_DEPLOY_APPS = 'true'
    $out = az deployment sub create -l $Location -n "ea-intel-$Env-apps" -p "infra/azure/params/$Env.bicepparam" `
        --query 'properties.outputs' -o json | ConvertFrom-Json

    # ---------- E2E ----------
    Step 'E2E Job 실행(환경 안, 엄격 모드)'
    $job = "$prefix-$Env-e2e"
    $exec = az containerapp job start -n $job -g $rg --query name -o tsv
    $deadline = (Get-Date).AddMinutes(12)
    do {
        Start-Sleep -Seconds 15
        $status = az containerapp job execution show -n $job -g $rg --job-execution-name $exec --query properties.status -o tsv
    } while ($status -in @('Running', 'Processing', '') -and (Get-Date) -lt $deadline)
    $logs = (az containerapp job logs show -n $job -g $rg --execution $exec --container e2e --format text 2>$null) -join "`n"
    $summary = [regex]::Match($logs, 'SUMMARY pass=(\d+) fail=(\d+) na=(\d+) strict=(\w+)')
    $ragVer = [regex]::Match($logs, '"rag_config_version":\s*(\d+)')
    if (-not $summary.Success) { throw "E2E 결과를 읽지 못했다(상태 $status) — 로그: az containerapp job logs show -n $job -g $rg --execution $exec" }
    $e2e = @{ pass = [int]$summary.Groups[1].Value; fail = [int]$summary.Groups[2].Value; na = [int]$summary.Groups[3].Value
        strict = ($summary.Groups[4].Value -eq 'True'); job_execution = $exec }
    Write-Host ("E2E pass={0} fail={1} na={2} strict={3}" -f $e2e.pass, $e2e.fail, $e2e.na, $e2e.strict)

    # ---------- 배포 이력 ----------
    Step '배포 이력 기록'
    $stamp = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ')
    $approval = $null
    if ($Env -eq 'prod') { $approval = Get-Content "deploy/approvals/prod-$commit.json" -Raw | ConvertFrom-Json }
    $allow = (Select-String -Path "infra/azure/params/$Env.bicepparam" -Pattern "crawlerAllowedDomains = '([^']*)'").Matches[0].Groups[1].Value
    $rec = [ordered]@{
        schema = 'deploy-record/v1'; id = "$Env-$stamp"; env = $Env; system = 'ea-intel'
        deployed_at = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ'); deployer = (az account show --query user.name -o tsv)
        git = @{ commit = $commit; dirty = $false }
        build = @{ profile = $buildProfile; comments_stripped = ($Env -eq 'prod') }
        images = $built
        azure = @{ resource_group = $rg; location = $Location; resources = $out.resources.value }
        models = @{ llm_model = 'claude-opus-5-5'; embed_provider = 'hashing'
            rag_config_version = $(if ($ragVer.Success) { [int]$ragVer.Groups[1].Value } else { $null })
            crawler_allowed_domains = $allow.Split(',') }
        verification = @{ e2e = $e2e }
        approval = $(if ($approval) { @{ approver = $approval.approver; approved_at = $approval.approved_at; promoted_from = $approval.promoted_from } } else { $null })
        rollback_to = $null
    }
    $tmp = New-TemporaryFile
    ($rec | ConvertTo-Json -Depth 8) | Set-Content -Path $tmp -Encoding utf8NoBOM
    python -X utf8 tools/deploy_history.py record --file $tmp
    Remove-Item $tmp
    if ($e2e.fail -gt 0) { throw "E2E 실패 $($e2e.fail)건 — 기록은 남겼다. 원인을 고친 뒤 다시 배포한다" }
    Write-Host "완료: deploy/history/$Env/$($rec.id).json 을 커밋한다" -ForegroundColor Green
}
finally {
    foreach ($k in $secretEnv) { Remove-Item -Path "env:$k" -ErrorAction SilentlyContinue }
}
