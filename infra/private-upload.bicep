param suffix string
param location string
param storageName string
param containerName string

var endpointCidr = '10.82.0.0/27'

resource storage 'Microsoft.Storage/storageAccounts@2024-01-01' existing = { name: storageName }
resource service 'Microsoft.Storage/storageAccounts/blobServices@2024-01-01' existing = {
  parent: storage
  name: 'default'
}
resource corpus 'Microsoft.Storage/storageAccounts/blobServices/containers@2024-01-01' existing = {
  parent: service
  name: containerName
}
resource outboundIp 'Microsoft.Network/publicIPAddresses@2024-05-01' = {
  name: 'pip-upload-${suffix}'
  location: location
  sku: { name: 'Standard' }
  properties: { publicIPAllocationMethod: 'Static' }
}
resource nat 'Microsoft.Network/natGateways@2024-05-01' = {
  name: 'nat-upload-${suffix}'
  location: location
  sku: { name: 'Standard' }
  properties: { publicIpAddresses: [{ id: outboundIp.id }] }
}
resource vnet 'Microsoft.Network/virtualNetworks@2024-05-01' = {
  name: 'vnet-fiqgraph-${suffix}'
  location: location
  properties: {
    addressSpace: { addressPrefixes: ['10.82.0.0/24'] }
    subnets: [
      {
        name: 'upload'
        properties: {
          addressPrefix: '10.82.0.32/28'
          natGateway: { id: nat.id }
          delegations: [{ name: 'aci', properties: { serviceName: 'Microsoft.ContainerInstance/containerGroups' } }]
        }
      }
      {
        name: 'endpoints'
        properties: { addressPrefix: endpointCidr, privateEndpointNetworkPolicies: 'Disabled' }
      }
      {
        name: 'apps'
        properties: {
          addressPrefix: '10.82.0.64/26'
          delegations: [{ name: 'aca', properties: { serviceName: 'Microsoft.App/environments' } }]
        }
      }
    ]
  }
}
resource zone 'Microsoft.Network/privateDnsZones@2024-06-01' = {
  name: 'privatelink.blob.${environment().suffixes.storage}'
  location: 'global'
}
resource dnsLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2024-06-01' = {
  parent: zone
  name: vnet.name
  location: 'global'
  properties: { registrationEnabled: false, virtualNetwork: { id: vnet.id } }
}
resource endpoint 'Microsoft.Network/privateEndpoints@2024-05-01' = {
  name: 'pe-blob-${suffix}'
  location: location
  properties: {
    subnet: { id: '${vnet.id}/subnets/endpoints' }
    privateLinkServiceConnections: [{
      name: 'corpus'
      properties: { privateLinkServiceId: storage.id, groupIds: ['blob'] }
    }]
  }
}
resource dnsGroup 'Microsoft.Network/privateEndpoints/privateDnsZoneGroups@2024-05-01' = {
  parent: endpoint
  name: 'default'
  properties: { privateDnsZoneConfigs: [{ name: 'blob', properties: { privateDnsZoneId: zone.id } }] }
}
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-upload-${suffix}'
  location: location
}
var writer = 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
resource uploadAccess 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: corpus
  name: guid(corpus.id, identity.id, writer)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', writer)
  }
}

output uploadSubnetId string = '${vnet.id}/subnets/upload'
output uploadIdentityName string = identity.name
output endpointSubnet string = endpointCidr
