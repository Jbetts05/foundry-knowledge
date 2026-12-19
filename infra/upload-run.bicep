param location string
param name string
param storageName string
param containerName string
param uploadSubnetId string
param uploadIdentityName string
param endpointSubnet string

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = { name: uploadIdentityName }
resource runner 'Microsoft.ContainerInstance/containerGroups@2023-05-01' = {
  name: name
  location: location
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${identity.id}': {} } }
  properties: {
    osType: 'Linux'
    restartPolicy: 'Never'
    subnetIds: [{ id: uploadSubnetId }]
    containers: [{
      name: 'upload'
      properties: {
        image: 'mcr.microsoft.com/devcontainers/python:1-3.12-bookworm'
        command: ['python3', '-u', '-c', loadTextContent('../scripts/private_upload.py')]
        resources: { requests: { cpu: 1, memoryInGB: json('1.5') } }
        environmentVariables: [
          { name: 'STORAGE_NAME', value: storageName }
          { name: 'CONTAINER_NAME', value: containerName }
          { name: 'ENDPOINT_SUBNET', value: endpointSubnet }
          { name: 'CLIENT_ID', value: identity.properties.clientId }
          { name: 'CORPUS_MANIFEST', value: string(loadJsonContent('../data/corpus_manifest.json')) }
        ]
      }
    }]
  }
}
