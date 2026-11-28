// ea-intel Azure 배포 진입점 (DEC-43). 구독 범위: 리소스 그룹을 만들고 리소스 모듈을 배포한다.
// 흐름: 환경 파라미터(params/<env>.bicepparam) → 리소스 그룹 → modules/ea-intel.bicep(네트워크·데이터·비밀·앱) → 출력(배포 이력에 기록)
// 2단계 배포: 1차 deployApps=false(기반 자원, 이미지 푸시 전) → 이미지 빌드·푸시 → 2차 deployApps=true(컨테이너 앱·E2E Job)
targetScope = 'subscription'

@description('환경 이름: dev | stg | prod')
@allowed(['dev', 'stg', 'prod'])
param env string

@description('Azure 지역')
param location string = 'koreacentral'

@description('리소스 이름 접두사(소문자·숫자, 3~10자)')
@minLength(3)
@maxLength(10)
param prefix string = 'eaintel'

@description('컨테이너 앱·E2E Job 배포 여부(이미지 푸시 뒤 true)')
param deployApps bool = false

@description('이미지 태그(git 커밋 12자리 + 프로필). 배포 이력과 같은 값')
param imageTag string = 'none'

@description('Key Vault에 비밀을 쓰는 배포자 PC의 공인 IP(CIDR). 비우면 Key Vault 공용 접근 차단')
param deployerIp string = ''

@secure()
@description('PostgreSQL 관리자 비밀번호(배포 스크립트가 임의 생성, 출력하지 않음)')
param pgAdminPassword string

@secure()
@description('ea-intel API 키(운영자·서비스용)')
param apiKey string

@secure()
@description('챗봇 경로 읽기 전용 API 키(G-I4)')
param apiKeyReadonly string

@secure()
@description('최초 관리자 비밀번호(사용자가 0명일 때만 사용)')
param adminPassword string

@description('Entra 테넌트 ID(MCP Entra 모드, G-I1)')
param entraTenantId string = tenant().tenantId

@description('EA MCP 앱 등록의 클라이언트 ID(토큰 aud). 앱 등록 전이면 빈 값 — 그때는 deployApps=false만 가능')
param mcpAppClientId string = ''

@description('EA MCP 앱 ID URI(관리 ID 토큰 resource)')
param mcpAppIdUri string = ''

@description('수집 허용 도메인(정확한 호스트명, 쉼표). 검토 근거: docs/02_분석/03_수집대상_및_법적검토.md §4')
param crawlerAllowedDomains string

@description('환경별 규모 설정')
param sizing object

@description('예산 경보 메일(RG-11). 비우면 예산 자원 없음')
param budgetEmail string = ''

var rgName = 'rg-${prefix}-${env}-krc'
var tags = {
  system: 'ea-intel'
  env: env
  'managed-by': 'bicep'
  decision: 'DEC-43'
}

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: rgName
  location: location
  tags: tags
}

module core 'modules/ea-intel.bicep' = {
  scope: rg
  name: 'ea-intel-${env}'
  params: {
    env: env
    location: location
    prefix: prefix
    tags: tags
    deployApps: deployApps
    imageTag: imageTag
    deployerIp: deployerIp
    pgAdminPassword: pgAdminPassword
    apiKey: apiKey
    apiKeyReadonly: apiKeyReadonly
    adminPassword: adminPassword
    entraTenantId: entraTenantId
    mcpAppClientId: mcpAppClientId
    mcpAppIdUri: mcpAppIdUri
    crawlerAllowedDomains: crawlerAllowedDomains
    sizing: sizing
    budgetEmail: budgetEmail
  }
}

output resourceGroup string = rg.name
output acrLoginServer string = core.outputs.acrLoginServer
output keyVaultName string = core.outputs.keyVaultName
output environmentDomain string = core.outputs.environmentDomain
output resources array = core.outputs.resources
