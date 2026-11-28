// ea-intel PROD 환경 파라미터 (DEC-43). 비밀은 배포 스크립트가 환경변수로만 넘긴다(이 파일에 값 없음)
using '../main.bicep'

param env = 'prod'
param location = 'koreacentral'
param prefix = 'eaintel'
param deployApps = bool(readEnvironmentVariable('EA_DEPLOY_APPS', 'false'))
param imageTag = readEnvironmentVariable('EA_IMAGE_TAG', 'none')
param deployerIp = readEnvironmentVariable('EA_DEPLOYER_IP', '')
param pgAdminPassword = readEnvironmentVariable('EA_PG_PASSWORD', '')
param apiKey = readEnvironmentVariable('EA_API_KEY', '')
param apiKeyReadonly = readEnvironmentVariable('EA_API_KEY_RO', '')
param adminPassword = readEnvironmentVariable('EA_ADMIN_PASSWORD', '')
param mcpAppClientId = readEnvironmentVariable('EA_MCP_APP_CLIENT_ID', '')
param mcpAppIdUri = readEnvironmentVariable('EA_MCP_APP_ID_URI', '')
param crawlerAllowedDomains = 'www.korea.kr,www.molit.go.kr,www.reb.or.kr,www.fsc.go.kr,www.moef.go.kr,mofe.go.kr,www.nts.go.kr,www.mois.go.kr'
param budgetEmail = readEnvironmentVariable('EA_BUDGET_EMAIL', '')
param sizing = {
  monthlyBudgetUsd: 1500
  pgSku: 'Standard_D2ds_v5'
  pgTier: 'GeneralPurpose'
  pgHa: 'ZoneRedundant'
  pgBackupDays: 14
  pgStorageGb: 64
  redisSku: 'Balanced_B1'
  ehCapacity: 1
  ehPartitions: 4
  acrSku: 'Standard'
  apiCpu: '1.0'
  apiMemory: '2Gi'
  apiMin: 2
  apiMax: 4
  workerCpu: '2.0'
  workerMemory: '4Gi'
  logRetentionDays: 90
}
