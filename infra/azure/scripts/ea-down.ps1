<#
.SYNOPSIS
  ea-intel Azure 환경 삭제(DEC-43) — 사용자가 직접 실행한다. 되돌릴 수 없다.
.DESCRIPTION
  흐름: 환경 이름 재입력 확인 → 리소스 그룹 삭제(PostgreSQL·Redis·Event Hubs·Key Vault 포함) → Key Vault 상태 안내
  PROD Key Vault는 삭제 보호(purge protection)가 켜져 있어 30일 동안 같은 이름을 다시 쓸 수 없다. 배포 이력 파일은 지우지 않는다.
#>
param([Parameter(Mandatory)][ValidateSet('dev', 'stg', 'prod')][string]$Env)
$ErrorActionPreference = 'Stop'
$rg = "rg-eaintel-$Env-krc"
$answer = Read-Host "리소스 그룹 $rg 와 안의 모든 자원을 삭제한다. 계속하려면 환경 이름($Env)을 입력"
if ($answer -ne $Env) { Write-Host '취소했다'; exit 1 }
az group delete -n $rg --yes
Write-Host "삭제 요청 완료: $rg. 삭제된 Key Vault 확인: az keyvault list-deleted -o table"
