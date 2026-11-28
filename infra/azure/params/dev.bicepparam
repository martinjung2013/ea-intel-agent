// ea-intel DEV 환경 파라미터 (DEC-43). 비밀은 배포 스크립트가 환경변수로만 넘긴다(이 파일에 값 없음)
using '../main.bicep'

param env = 'dev'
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
param crawlerAllowedDomains = 'www.korea.kr,www.molit.go.kr,www.reb.or.kr,www.fsc.go.kr,www.moef.go.kr,mofe.go.kr,www.nts.go.kr,www.mois.go.kr,quotes.toscrape.com'
param budgetEmail = readEnvironmentVariable('EA_BUDGET_EMAIL', '')
param sizing = {
  monthlyBudgetUsd: 300
  pgSku: 'Standard_B1ms'
  pgTier: 'Burstable'
  pgHa: 'Disabled'
  pgBackupDays: 7
  pgStorageGb: 32
  redisSku: 'Balanced_B0'
  ehCapacity: 1
  ehPartitions: 2
  acrSku: 'Basic'
  apiCpu: '0.5'
  apiMemory: '1Gi'
  apiMin: 0
  apiMax: 1
  workerCpu: '1.0'
  workerMemory: '2Gi'
  logRetentionDays: 30
}
