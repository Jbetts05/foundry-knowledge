// Deployed by scripts/09_deploy_app.py into the lab's resource group: the explorer app.
// Phase 1 (deployApp=false) creates the registry and identity, so the image can be built and pushed.
// Phase 2 (deployApp=true) adds the Container App that runs it.
targetScope = 'resourceGroup'

param location string = resourceGroup().location
@description('Region for the Container Apps environment and app. The app only calls public endpoints, so it can live anywhere; pick another region when Container Apps has no capacity in the lab region.')
param appLocation string = location
param suffix string
param searchName string
param foundryName string
param storageName string
param containerName string
param chatDeployment string
param knowledgeSource string = 'ks-earnings-v2'
param plainKnowledgeSource string = 'ks-earnings-v2-plain'
param semanticConfig string = '${knowledgeSource}-semantic-configuration'
param kbGraph string = 'kb-earnings-v2-graph'
param kbPlain string = 'kb-earnings-v2-plain'
param deployApp bool = false
param image string = ''
@description('1 lets visitors run live queries (each one spends Search and Azure OpenAI capacity).')
param liveQueries string = '1'
param topicRetrieval string = '0'

var roles = {
  acrPull: '7f951dda-4ed3-4680-a7ca-43fe172d538d'
  searchIndexDataReader: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
  openAiUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
}

resource search 'Microsoft.Search/searchServices@2025-05-01' existing = {
  name: searchName
}

resource foundry 'Microsoft.CognitiveServices/accounts@2025-06-01' existing = {
  name: foundryName
}

resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: 'crfiqgraph${suffix}'
  location: location
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false }
}

// One identity pulls the image and calls Search and the models. It can read, never write.
resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-fiqgraph-explorer-${suffix}'
  location: location
}

resource pulls 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: registry
  name: guid(registry.id, identity.id, roles.acrPull)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.acrPull)
  }
}

resource readsIndexes 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: search
  name: guid(search.id, identity.id, roles.searchIndexDataReader)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.searchIndexDataReader)
  }
}

resource callsModels 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: foundry
  name: guid(foundry.id, identity.id, roles.openAiUser)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.openAiUser)
  }
}

resource appEnv 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: 'cae-fiqgraph-${suffix}'
  location: appLocation
  properties: {
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
  }
}

resource app 'Microsoft.App/containerApps@2024-03-01' = if (deployApp) {
  name: 'ca-fiqgraph-explorer'
  location: appLocation
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  dependsOn: [pulls, readsIndexes, callsModels]
  properties: {
    environmentId: appEnv.id
    workloadProfileName: 'Consumption'
    configuration: {
      ingress: { external: true, targetPort: 8000, transport: 'auto' }
      registries: [{ server: registry.properties.loginServer, identity: identity.id }]
    }
    template: {
      containers: [
        {
          name: 'explorer'
          image: image
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: [
            { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
            { name: 'LIVE_QUERIES', value: liveQueries }
            { name: 'SEARCH_ENDPOINT', value: 'https://${searchName}.search.windows.net' }
            { name: 'OPENAI_ENDPOINT', value: 'https://${foundryName}.openai.azure.com' }
            { name: 'CHAT_DEPLOYMENT', value: chatDeployment }
            { name: 'KNOWLEDGE_SOURCE', value: knowledgeSource }
            { name: 'GRAPH_INDEX', value: '${knowledgeSource}-graph-index' }
            { name: 'PLAIN_KNOWLEDGE_SOURCE', value: plainKnowledgeSource }
            { name: 'SEMANTIC_CONFIG', value: semanticConfig }
            { name: 'KB_GRAPH', value: kbGraph }
            { name: 'KB_PLAIN', value: kbPlain }
            { name: 'BLOB_CONTAINER_URL', value: 'https://${storageName}.blob.${environment().suffixes.storage}/${containerName}' }
            { name: 'TOPIC_RETRIEVAL', value: topicRetrieval }
          ]
          probes: [
            { type: 'Liveness', httpGet: { path: '/api/health', port: 8000 } }
          ]
        }
      ]
      // Scale to zero when nobody is looking; the first request after idle takes a few seconds.
      scale: { minReplicas: 0, maxReplicas: 1 }
    }
  }
}

output registryName string = registry.name
output registryServer string = registry.properties.loginServer
output identityName string = identity.name
output appUrl string = deployApp ? 'https://${app!.properties.configuration.ingress.fqdn}' : ''
