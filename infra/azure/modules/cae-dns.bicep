// Container Apps 내부 환경 기본 도메인용 사설 DNS 영역 (DEC-43)
// 흐름: 환경 기본 도메인(배포 중 결정) → 사설 DNS 영역 → 와일드카드 A 레코드(환경 정적 IP) → VNet 연결
param zoneName string
param staticIp string
param vnetId string
param linkName string
param tags object

resource zone 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: zoneName
  location: 'global'
  tags: tags
}
resource wildcard 'Microsoft.Network/privateDnsZones/A@2024-06-01' = {
  parent: zone
  name: '*'
  properties: { ttl: 300, aRecords: [{ ipv4Address: staticIp }] }
}
resource link 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = {
  parent: zone
  name: linkName
  location: 'global'
  properties: { virtualNetwork: { id: vnetId }, registrationEnabled: false }
}
