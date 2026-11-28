<#
.SYNOPSIS
  EA MCP Entra 앱 등록·앱 역할(rag.read)·관리 ID 역할 할당 (G-I1, DEC-43). 여러 번 실행해도 결과가 같다.
.DESCRIPTION
  흐름: 앱 등록 찾기(표시 이름) 또는 생성 → 앱 ID URI(api://ea-intel-mcp-<env>)·v2 토큰 설정 → 앱 역할 rag.read(응용 프로그램용)
        → 서비스 주체 보장 → 지정한 관리 ID(E2E Job, RFC 챗봇)에 앱 역할 할당 → { clientId, identifierUri } 반환
  클라이언트 비밀은 만들지 않는다(관리 ID 토큰만 쓴다).
#>
param(
    [Parameter(Mandatory)][ValidateSet('dev', 'stg', 'prod')][string]$Env,
    [string[]]$AssignPrincipalIds = @()
)
$ErrorActionPreference = 'Stop'
$name = "ea-intel-mcp-$Env"
$uri = "api://$name"
$roleValue = 'rag.read'

$appId = az ad app list --display-name $name --query '[0].appId' -o tsv
if (-not $appId) {
    $appId = az ad app create --display-name $name --sign-in-audience AzureADMyOrg --query appId -o tsv
}
$objId = az ad app show --id $appId --query id -o tsv
$roles = az ad app show --id $appId --query 'appRoles' -o json | ConvertFrom-Json
$role = $roles | Where-Object { $_.value -eq $roleValue }
$roleId = if ($role) { $role.id } else { [guid]::NewGuid().ToString() }
$body = @{
    identifierUris = @($uri)
    api            = @{ requestedAccessTokenVersion = 2 }
    appRoles       = @(@{ allowedMemberTypes = @('Application'); id = $roleId; value = $roleValue; isEnabled = $true
            displayName = 'RAG 조회'; description = 'ea-intel MCP 조회 도구(ask_realestate 등) 호출' })
} | ConvertTo-Json -Depth 6 -Compress
$tmp = New-TemporaryFile
Set-Content -Path $tmp -Value $body -Encoding utf8NoBOM
az rest --method PATCH --uri "https://graph.microsoft.com/v1.0/applications/$objId" --headers 'Content-Type=application/json' --body "@$tmp" | Out-Null
Remove-Item $tmp

$spId = az ad sp list --filter "appId eq '$appId'" --query '[0].id' -o tsv
if (-not $spId) { $spId = az ad sp create --id $appId --query id -o tsv }

foreach ($p in $AssignPrincipalIds) {
    $existing = az rest --method GET --uri "https://graph.microsoft.com/v1.0/servicePrincipals/$p/appRoleAssignments" `
        --query "value[?resourceId=='$spId' && appRoleId=='$roleId'] | length(@)" -o tsv
    if ($existing -eq '0') {
        $a = @{ principalId = $p; resourceId = $spId; appRoleId = $roleId } | ConvertTo-Json -Compress
        $t = New-TemporaryFile
        Set-Content -Path $t -Value $a -Encoding utf8NoBOM
        az rest --method POST --uri "https://graph.microsoft.com/v1.0/servicePrincipals/$p/appRoleAssignments" `
            --headers 'Content-Type=application/json' --body "@$t" | Out-Null
        Remove-Item $t
    }
}
[pscustomobject]@{ clientId = $appId; identifierUri = $uri }
