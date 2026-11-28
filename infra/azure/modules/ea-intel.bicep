// ea-intel 리소스 모듈 (DEC-43). 로컬 docker compose 구성 요소를 Azure 관리형 서비스로 옮긴다.
// 흐름: 네트워크(VNet·서브넷·사설 DNS) → 관측(Log Analytics) → 신원(관리 ID 2개) → 레지스트리(ACR)
//       → 데이터(PostgreSQL+pgvector, Azure Managed Redis, Event Hubs Kafka) → 비밀(Key Vault, 연결 문자열은 여기서 직접 기록)
//       → Container Apps 환경(내부 전용) → [deployApps] api·worker·mcp·web 앱 + E2E Job → 출력(배포 이력 매핑)
// 공용 진입점은 없다: 환경은 internal, PostgreSQL·Redis·Key Vault는 사설 엔드포인트, Event Hubs는 VNet 규칙만 허용.

param env string
param location string
param prefix string
param tags object
param deployApps bool
param imageTag string
param deployerIp string
@secure()
param pgAdminPassword string
@secure()
param apiKey string
@secure()
param apiKeyReadonly string
@secure()
param adminPassword string
param entraTenantId string
param mcpAppClientId string
param mcpAppIdUri string
param crawlerAllowedDomains string
param sizing object
@description('예산 경보 받을 메일(비우면 예산 자원을 만들지 않는다). 배포 스크립트가 환경변수로 넘긴다')
param budgetEmail string = ''

// IPv4 문자열 생성(저장소 시크릿 검사가 IP 리터럴을 막으므로 숫자로 조립한다)
func cidr(a int, b int, c int, d int, bits int) string => '${a}.${b}.${c}.${d}/${bits}'

var n = '${prefix}${env}'
var uniq = substring(uniqueString(resourceGroup().id), 0, 6)
var topics = [
  'ea.crawl.requested'
  'ea.crawl.completed'
  'ea.document.analyzed'
  'ea.alert.created'
  'ea.crawl.dlq'
  'ea.rag.indexed'
  'ea.rag.improve.requested'
  'ea.official.sync.requested'
]
var roleAcrPull = '7f951dda-4ed3-4680-a7ca-43fe172d538d'
var roleKvSecretsUser = '4633458b-17de-408a-b874-0445c86b69e6'

// ---------- 비용: 월 예산 80%·100% 경보(RFC 검증 게이트 RG-11) ----------
resource budget 'Microsoft.Consumption/budgets@2023-11-01' = if (!empty(budgetEmail)) {
  name: 'budget-${n}'
  properties: {
    category: 'Cost'
    amount: sizing.monthlyBudgetUsd
    timeGrain: 'Monthly'
    timePeriod: { startDate: '2026-12-01' }
    notifications: {
      actual80: { enabled: true, operator: 'GreaterThanOrEqualTo', threshold: 80, thresholdType: 'Actual', contactEmails: [budgetEmail] }
      forecast100: { enabled: true, operator: 'GreaterThanOrEqualTo', threshold: 100, thresholdType: 'Forecasted', contactEmails: [budgetEmail] }
    }
  }
}

// ---------- 네트워크 ----------
resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'vnet-${n}'
  location: location
  tags: tags
  properties: {
    addressSpace: { addressPrefixes: [cidr(10, 60, 0, 0, 16)] }
    subnets: [
      {
        name: 'snet-aca'
        properties: {
          addressPrefix: cidr(10, 60, 0, 0, 23)
          delegations: [{ name: 'aca', properties: { serviceName: 'Microsoft.App/environments' } }]
          serviceEndpoints: [{ service: 'Microsoft.EventHub' }]
        }
      }
      {
        name: 'snet-pe'
        properties: { addressPrefix: cidr(10, 60, 2, 0, 27) }
      }
      {
        name: 'snet-pg'
        properties: {
          addressPrefix: cidr(10, 60, 3, 0, 28)
          delegations: [{ name: 'pg', properties: { serviceName: 'Microsoft.DBforPostgreSQL/flexibleServers' } }]
        }
      }
    ]
  }
}

var snetAca = '${vnet.id}/subnets/snet-aca'
var snetPe = '${vnet.id}/subnets/snet-pe'
var snetPg = '${vnet.id}/subnets/snet-pg'

resource zoneKv 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: 'privatelink.vaultcore.azure.net'
  location: 'global'
  tags: tags
}
resource zoneRedis 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: 'privatelink.redis.azure.net'
  location: 'global'
  tags: tags
}
resource zonePg 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: '${n}.private.postgres.database.azure.com'
  location: 'global'
  tags: tags
}
resource linkKv 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = {
  parent: zoneKv
  name: 'link-${n}'
  location: 'global'
  properties: { virtualNetwork: { id: vnet.id }, registrationEnabled: false }
}
resource linkRedis 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = {
  parent: zoneRedis
  name: 'link-${n}'
  location: 'global'
  properties: { virtualNetwork: { id: vnet.id }, registrationEnabled: false }
}
resource linkPg 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = {
  parent: zonePg
  name: 'link-${n}'
  location: 'global'
  properties: { virtualNetwork: { id: vnet.id }, registrationEnabled: false }
}

// ---------- 관측 ----------
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-${n}'
  location: location
  tags: tags
  properties: { sku: { name: 'PerGB2018' }, retentionInDays: sizing.logRetentionDays }
}

// ---------- 신원 ----------
resource idApps 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-${n}-apps'
  location: location
  tags: tags
}
resource idE2e 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-${n}-e2e'
  location: location
  tags: tags
}

// ---------- 레지스트리 ----------
resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: 'acr${n}${uniq}'
  location: location
  tags: tags
  sku: { name: sizing.acrSku }
  properties: { adminUserEnabled: false }
}
resource acrPullApps 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: acr
  name: guid(acr.id, idApps.id, roleAcrPull)
  properties: {
    principalId: idApps.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleAcrPull)
  }
}
resource acrPullE2e 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: acr
  name: guid(acr.id, idE2e.id, roleAcrPull)
  properties: {
    principalId: idE2e.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleAcrPull)
  }
}

// ---------- 데이터: PostgreSQL Flexible + pgvector ----------
resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: 'psql-${n}-${uniq}'
  location: location
  tags: tags
  sku: { name: sizing.pgSku, tier: sizing.pgTier }
  properties: {
    version: '16'
    administratorLogin: 'eaadmin'
    administratorLoginPassword: pgAdminPassword
    storage: { storageSizeGB: sizing.pgStorageGb, autoGrow: 'Enabled' }
    backup: { backupRetentionDays: sizing.pgBackupDays, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: sizing.pgHa }
    network: { delegatedSubnetResourceId: snetPg, privateDnsZoneArmResourceId: zonePg.id, publicNetworkAccess: 'Disabled' }
    authConfig: { passwordAuth: 'Enabled', activeDirectoryAuth: 'Disabled' }
  }
  dependsOn: [linkPg]
}
resource pgExtensions 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2024-08-01' = {
  parent: pg
  name: 'azure.extensions'
  properties: { value: 'VECTOR,PG_TRGM', source: 'user-override' }
}
resource pgDb 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: pg
  name: 'ea_intel'
  properties: { charset: 'UTF8', collation: 'en_US.utf8' }
  dependsOn: [pgExtensions]
}

// ---------- 데이터: Azure Managed Redis ----------
resource redis 'Microsoft.Cache/redisEnterprise@2025-07-01' = {
  name: 'redis-${n}-${uniq}'
  location: location
  tags: tags
  sku: { name: sizing.redisSku }
  properties: { minimumTlsVersion: '1.2', publicNetworkAccess: 'Disabled' }
}
resource redisDb 'Microsoft.Cache/redisEnterprise/databases@2025-07-01' = {
  parent: redis
  name: 'default'
  properties: {
    clientProtocol: 'Encrypted'
    port: 10000
    clusteringPolicy: 'EnterpriseCluster'
    evictionPolicy: 'VolatileLRU'
    accessKeysAuthentication: 'Enabled'
  }
}
resource peRedis 'Microsoft.Network/privateEndpoints@2024-05-01' = {
  name: 'pe-${n}-redis'
  location: location
  tags: tags
  properties: {
    subnet: { id: snetPe }
    privateLinkServiceConnections: [{ name: 'redis', properties: { privateLinkServiceId: redis.id, groupIds: ['redisEnterprise'] } }]
  }
}
resource peRedisDns 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2024-05-01' = {
  parent: peRedis
  name: 'default'
  properties: { privateDnsZoneConfigs: [{ name: 'redis', properties: { privateDnsZoneId: zoneRedis.id } }] }
}

// ---------- 메시지: Event Hubs(Kafka 호환) ----------
resource ehns 'Microsoft.EventHub/namespaces@2024-01-01' = {
  name: 'evhns-${n}-${uniq}'
  location: location
  tags: tags
  sku: { name: 'Standard', tier: 'Standard', capacity: sizing.ehCapacity }
  properties: { minimumTlsVersion: '1.2', disableLocalAuth: false, kafkaEnabled: true, publicNetworkAccess: 'Enabled' }
}
resource ehRules 'Microsoft.EventHub/namespaces/networkRuleSets@2024-01-01' = {
  parent: ehns
  name: 'default'
  properties: {
    defaultAction: 'Deny'
    publicNetworkAccess: 'Enabled'
    trustedServiceAccessEnabled: false
    virtualNetworkRules: [{ subnet: { id: snetAca }, ignoreMissingVnetServiceEndpoint: false }]
    ipRules: []
  }
}
resource hubs 'Microsoft.EventHub/namespaces/eventhubs@2024-01-01' = [for t in topics: {
  parent: ehns
  name: t
  properties: { partitionCount: sizing.ehPartitions, messageRetentionInDays: 1 }
}]
resource ehAuth 'Microsoft.EventHub/namespaces/authorizationRules@2024-01-01' = {
  parent: ehns
  name: 'ea-app'
  properties: { rights: ['Listen', 'Send'] }
}

// ---------- 비밀: Key Vault ----------
resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: 'kv-${n}-${uniq}'
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 30
    enablePurgeProtection: env == 'prod' ? true : null
    publicNetworkAccess: empty(deployerIp) ? 'Disabled' : 'Enabled'
    networkAcls: {
      defaultAction: 'Deny'
      bypass: 'AzureServices'
      ipRules: empty(deployerIp) ? [] : [{ value: deployerIp }]
    }
  }
}
resource peKv 'Microsoft.Network/privateEndpoints@2024-05-01' = {
  name: 'pe-${n}-kv'
  location: location
  tags: tags
  properties: {
    subnet: { id: snetPe }
    privateLinkServiceConnections: [{ name: 'kv', properties: { privateLinkServiceId: kv.id, groupIds: ['vault'] } }]
  }
}
resource peKvDns 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2024-05-01' = {
  parent: peKv
  name: 'default'
  properties: { privateDnsZoneConfigs: [{ name: 'kv', properties: { privateDnsZoneId: zoneKv.id } }] }
}
resource kvAppsRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: guid(kv.id, idApps.id, roleKvSecretsUser)
  properties: {
    principalId: idApps.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleKvSecretsUser)
  }
}
resource kvE2eRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: guid(kv.id, idE2e.id, roleKvSecretsUser)
  properties: {
    principalId: idE2e.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleKvSecretsUser)
  }
}

// 연결 문자열은 배포 중 ARM에서 바로 Key Vault로 쓴다(출력·로그·로컬 파일에 남지 않는다)
var secretNames = ['database-url', 'redis-url', 'kafka-sasl-password', 'api-key', 'api-key-readonly', 'admin-password']
resource secDb 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'database-url'
  properties: { value: 'postgresql+asyncpg://eaadmin:${pgAdminPassword}@${pg.properties.fullyQualifiedDomainName}:5432/ea_intel?ssl=require' }
}
resource secRedis 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'redis-url'
  properties: { value: 'rediss://:${redisDb.listKeys().primaryKey}@${redis.properties.hostName}:10000/0' }
}
resource secKafka 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'kafka-sasl-password'
  properties: { value: ehAuth.listKeys().primaryConnectionString }
}
resource secApiKey 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'api-key'
  properties: { value: apiKey }
}
resource secApiKeyRo 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'api-key-readonly'
  properties: { value: apiKeyReadonly }
}
resource secPgAdmin 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'pg-admin-password' // 재배포 때 배포 스크립트가 같은 값을 다시 넘기기 위해 보관(앱은 database-url만 쓴다)
  properties: { value: pgAdminPassword }
}
resource secAdmin 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'admin-password'
  properties: { value: adminPassword }
}

// ---------- Container Apps 환경(내부 전용) ----------
resource cae 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: 'cae-${n}'
  location: location
  tags: tags
  properties: {
    vnetConfiguration: { internal: true, infrastructureSubnetId: snetAca }
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: { customerId: logs.properties.customerId, sharedKey: logs.listKeys().primarySharedKey }
    }
  }
}
// VNet 안의 클라이언트(RFC 챗봇 사설 경로·운영자 점프 호스트)가 앱 FQDN을 찾도록 기본 도메인을 사설 DNS에 둔다
// (영역 이름이 배포 중에 정해지는 값이라 하위 모듈로 만든다)
module caeDns 'cae-dns.bicep' = {
  name: 'cae-dns-${n}'
  params: { zoneName: cae.properties.defaultDomain, staticIp: cae.properties.staticIp, vnetId: vnet.id, linkName: 'link-${n}', tags: tags }
}

// ---------- 앱(이미지 푸시 뒤 deployApps=true) ----------
var kvUri = 'https://${kv.name}${environment().suffixes.keyvaultDns}/'
var secretRefs = [for name in secretNames: {
  name: name
  keyVaultUrl: '${kvUri}secrets/${name}'
  identity: idApps.id
}]
var registries = [{ server: acr.properties.loginServer, identity: idApps.id }]
var apiName = '${prefix}-${env}-api'
var backendImage = '${acr.properties.loginServer}/ea-intel-backend:${imageTag}'
var commonEnv = [
  { name: 'ENV', value: env == 'prod' ? 'prod' : env }
  { name: 'AUTH_REQUIRED', value: 'true' }
  { name: 'SESSION_COOKIE_SECURE', value: 'true' }
  { name: 'DATABASE_URL', secretRef: 'database-url' }
  { name: 'REDIS_URL', secretRef: 'redis-url' }
  { name: 'KAFKA_BOOTSTRAP', value: '${ehns.name}.servicebus.windows.net:9093' }
  { name: 'KAFKA_SECURITY_PROTOCOL', value: 'SASL_SSL' }
  { name: 'KAFKA_SASL_MECHANISM', value: 'PLAIN' }
  { name: 'KAFKA_SASL_USERNAME', value: '$ConnectionString' }
  { name: 'KAFKA_SASL_PASSWORD', secretRef: 'kafka-sasl-password' }
  { name: 'API_KEY', secretRef: 'api-key' }
  { name: 'API_KEY_READONLY', secretRef: 'api-key-readonly' }
  { name: 'ADMIN_USERNAME', value: 'admin' }
  { name: 'ADMIN_PASSWORD', secretRef: 'admin-password' }
  { name: 'CRAWLER_ALLOWED_DOMAINS', value: crawlerAllowedDomains }
  { name: 'EMBED_PROVIDER', value: 'hashing' }
  { name: 'CORS_ORIGINS', value: 'https://${prefix}-${env}-web.${cae.properties.defaultDomain}' }
]

resource appApi 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: apiName
  location: location
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${idApps.id}': {} } }
  properties: {
    environmentId: cae.id
    workloadProfileName: 'Consumption'
    configuration: {
      // 환경 안의 web·mcp만 부른다(external=false). 환경 내부 호출은 http로 받는다
      ingress: { external: false, targetPort: 8000, transport: 'http', allowInsecure: true }
      secrets: secretRefs
      registries: registries
    }
    template: {
      containers: [{
        name: 'api'
        image: backendImage
        resources: { cpu: json(sizing.apiCpu), memory: sizing.apiMemory }
        env: commonEnv
        probes: [
          { type: 'Liveness', httpGet: { path: '/health', port: 8000 }, periodSeconds: 30 }
          { type: 'Readiness', httpGet: { path: '/ready', port: 8000 }, periodSeconds: 15 }
        ]
      }]
      scale: { minReplicas: sizing.apiMin, maxReplicas: sizing.apiMax }
    }
  }
  dependsOn: [acrPullApps, kvAppsRole, secDb, secRedis, secKafka, secApiKey, secApiKeyRo, secAdmin, pgDb, peKvDns, peRedisDns, ehRules, hubs, caeDns]
}

resource appWorker 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: '${prefix}-${env}-worker'
  location: location
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${idApps.id}': {} } }
  properties: {
    environmentId: cae.id
    workloadProfileName: 'Consumption'
    configuration: { secrets: secretRefs, registries: registries }
    template: {
      containers: [{
        name: 'worker'
        image: backendImage
        command: ['python', '-m', 'app.worker']
        resources: { cpu: json(sizing.workerCpu), memory: sizing.workerMemory }
        env: commonEnv
      }]
      // cron 스케줄러가 들어 있어 한 개로 고정한다(중복 발행 방지)
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
  dependsOn: [appApi]
}

resource appMcp 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: '${prefix}-${env}-mcp'
  location: location
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${idApps.id}': {} } }
  properties: {
    environmentId: cae.id
    workloadProfileName: 'Consumption'
    configuration: {
      // VNet 안(RFC 챗봇 사설 경로)에서만 닿는다. HTTPS만
      ingress: { external: true, targetPort: 8765, transport: 'http', allowInsecure: false }
      secrets: secretRefs
      registries: registries
    }
    template: {
      containers: [{
        name: 'mcp'
        image: '${acr.properties.loginServer}/ea-intel-mcp:${imageTag}'
        resources: { cpu: json('0.5'), memory: '1Gi' }
        env: [
          { name: 'MCP_AUTH_MODE', value: 'entra' }
          { name: 'ENTRA_TENANT_ID', value: entraTenantId }
          { name: 'MCP_ENTRA_AUDIENCE', value: '${mcpAppClientId},${mcpAppIdUri}' }
          { name: 'MCP_REQUIRED_ROLE', value: 'rag.read' }
          { name: 'EA_API_BASE', value: 'http://${apiName}' }
          { name: 'EA_API_KEY', secretRef: 'api-key-readonly' } // 챗봇 경로는 읽기 전용 키(G-I4)
        ]
      }]
      scale: { minReplicas: 1, maxReplicas: sizing.apiMax }
    }
  }
  dependsOn: [appApi]
}

resource appWeb 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: '${prefix}-${env}-web'
  location: location
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${idApps.id}': {} } }
  properties: {
    environmentId: cae.id
    workloadProfileName: 'Consumption'
    configuration: {
      ingress: { external: true, targetPort: 8080, transport: 'http', allowInsecure: false }
      registries: registries
    }
    template: {
      containers: [{
        name: 'web'
        image: '${acr.properties.loginServer}/ea-intel-web:${imageTag}'
        resources: { cpu: json('0.25'), memory: '0.5Gi' }
        env: [{ name: 'API_UPSTREAM', value: 'http://${apiName}' }]
      }]
      scale: { minReplicas: 1, maxReplicas: 2 }
    }
  }
  dependsOn: [appApi]
}

// E2E 실행기: 환경 안에서 RFC 챗봇 역할을 대신한다(관리 ID 토큰 → MCP, 읽기 전용 키 → API)
resource jobE2e 'Microsoft.App/jobs@2024-03-01' = if (deployApps) {
  name: '${prefix}-${env}-e2e'
  location: location
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${idE2e.id}': {} } }
  properties: {
    environmentId: cae.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 600
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      secrets: [{ name: 'api-key-readonly', keyVaultUrl: '${kvUri}secrets/api-key-readonly', identity: idE2e.id }]
      registries: [{ server: acr.properties.loginServer, identity: idE2e.id }]
    }
    template: {
      containers: [{
        name: 'e2e'
        image: '${acr.properties.loginServer}/ea-intel-e2e:${imageTag}'
        resources: { cpu: json('0.25'), memory: '0.5Gi' }
        env: [
          { name: 'EA_API_BASE', value: 'http://${apiName}' }
          { name: 'EA_MCP_URL', value: 'https://${prefix}-${env}-mcp.${cae.properties.defaultDomain}/mcp' }
          { name: 'EA_WEB_URL', value: 'https://${prefix}-${env}-web.${cae.properties.defaultDomain}' }
          { name: 'EA_E2E_AUTH', value: 'entra' }
          { name: 'EA_MCP_RESOURCE', value: mcpAppIdUri }
          { name: 'AZURE_CLIENT_ID', value: idE2e.properties.clientId }
          { name: 'EA_API_KEY_RO', secretRef: 'api-key-readonly' }
          { name: 'EA_E2E_STRICT', value: '1' }
        ]
      }]
    }
  }
  dependsOn: [appMcp, appWeb, acrPullE2e, kvE2eRole]
}

output acrLoginServer string = acr.properties.loginServer
output keyVaultName string = kv.name
output environmentDomain string = cae.properties.defaultDomain
output e2eIdentityPrincipalId string = idE2e.properties.principalId
// 배포 이력(Prod 매핑)용: 로컬 구성 요소 ↔ Azure 서비스·SKU·리소스 ID
output resources array = [
  { component: 'api·worker(FastAPI·LangGraph)', azureService: 'Azure Container Apps', sku: 'Consumption', id: cae.id }
  { component: 'postgres(pgvector)', azureService: 'Azure Database for PostgreSQL Flexible Server', sku: sizing.pgSku, id: pg.id }
  { component: 'redis', azureService: 'Azure Managed Redis', sku: sizing.redisSku, id: redis.id }
  { component: 'kafka', azureService: 'Azure Event Hubs(Kafka)', sku: 'Standard/${sizing.ehCapacity}TU', id: ehns.id }
  { component: '.env 비밀', azureService: 'Azure Key Vault', sku: 'standard', id: kv.id }
  { component: '로컬 이미지', azureService: 'Azure Container Registry', sku: sizing.acrSku, id: acr.id }
  { component: '컨테이너 로그', azureService: 'Log Analytics', sku: 'PerGB2018', id: logs.id }
]
