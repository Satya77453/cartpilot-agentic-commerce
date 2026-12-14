// CartPilot - Azure deployment (resource-group scope).
// Uses only services/SKUs allowed in the AI1000 lab: App Service (F1/B1, Linux), Azure AI Services (S0)
// with a gpt-5.4-mini deployment, Key Vault (standard), user-assigned managed identity, Log Analytics,
// Application Insights and diagnostic settings.
targetScope = 'resourceGroup'

@description('Region. The lab allows eastus, eastus2, canadacentral, swedencentral.')
@allowed(['eastus', 'eastus2', 'canadacentral', 'swedencentral'])
param location string = 'eastus2'

@description('Short prefix for resource names (lowercase letters/numbers).')
@maxLength(12)
param namePrefix string = 'cartpilot'

@description('App Service plan SKU. F1 = free (60 CPU-min/day), B1 = basic (recommended for the demo).')
@allowed(['F1', 'B1'])
param appServiceSku string = 'B1'

@description('Deploy the model with this template. Set false if you deploy it in the Foundry portal.')
param deployModel bool = true
param modelName string = 'gpt-5.4-mini'
param modelVersion string = '2026-03-17'
@description('Deployment type: GlobalStandard (pay per token).')
param modelSkuName string = 'GlobalStandard'
@description('Capacity in thousands of tokens per minute. Keep it small to protect the budget.')
param modelCapacity int = 20

@secure()
param mandateSigningSeed string = newGuid()
@secure()
param sessionSecret string = newGuid()

var suffix = toLower(substring(uniqueString(resourceGroup().id, namePrefix), 0, 8))
var appName = '${namePrefix}-${suffix}'
var aiName = 'ai-${namePrefix}-${suffix}'
var kvName = 'kv${namePrefix}${suffix}'
var roleKeyVaultSecretsUser = '4633458b-17de-408a-b874-0445c86b69e6'
var roleOpenAIUser = '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-${appName}'
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    workspaceCapping: { dailyQuotaGb: 1 }
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-${appName}'
  location: location
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logs.id
  }
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-${appName}'
  location: location
}

resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: take(kvName, 24)
  location: location
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 7
    publicNetworkAccess: 'Enabled'
  }
}

resource secretSeed 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'mandate-signing-seed'
  properties: { value: mandateSigningSeed }
}

resource secretSession 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'session-secret'
  properties: { value: sessionSecret }
}

resource ai 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: aiName
  location: location
  kind: 'AIServices'
  sku: { name: 'S0' }
  properties: {
    customSubDomainName: aiName
    publicNetworkAccess: 'Enabled'
  }
}

resource model 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = if (deployModel) {
  parent: ai
  name: modelName
  sku: { name: modelSkuName, capacity: modelCapacity }
  properties: {
    model: { format: 'OpenAI', name: modelName, version: modelVersion }
  }
}

resource secretAiKey 'Microsoft.KeyVault/vaults/secrets@2023-07-01' = {
  parent: kv
  name: 'ai-services-key'
  properties: { value: ai.listKeys().key1 }
}

resource kvRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: guid(kv.id, identity.id, roleKeyVaultSecretsUser)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleKeyVaultSecretsUser)
  }
}

resource aiRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: ai
  name: guid(ai.id, identity.id, roleOpenAIUser)
  properties: {
    principalId: identity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleOpenAIUser)
  }
}

resource plan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: 'plan-${appName}'
  location: location
  kind: 'linux'
  sku: { name: appServiceSku }
  properties: { reserved: true }
}

resource web 'Microsoft.Web/sites@2023-12-01' = {
  name: appName
  location: location
  kind: 'app,linux'
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${identity.id}': {} }
  }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    keyVaultReferenceIdentity: identity.id
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.12'
      appCommandLine: 'python -m cartpilot.server'
      alwaysOn: appServiceSku != 'F1'
      minTlsVersion: '1.2'
      ftpsState: 'Disabled'
      http20Enabled: true
      appSettings: [
        { name: 'SCM_DO_BUILD_DURING_DEPLOYMENT', value: 'true' }
        { name: 'WEBSITES_PORT', value: '8000' }
        { name: 'LLM_PROVIDER', value: 'azure' }
        { name: 'AZURE_OPENAI_ENDPOINT', value: 'https://${aiName}.openai.azure.com' }
        { name: 'AZURE_OPENAI_DEPLOYMENT', value: modelName }
        { name: 'AZURE_OPENAI_API_VERSION', value: 'v1' }
        { name: 'AZURE_OPENAI_USE_ENTRA', value: 'true' }
        { name: 'AZURE_CLIENT_ID', value: identity.properties.clientId }
        { name: 'CONTENT_SAFETY_ENDPOINT', value: 'https://${aiName}.cognitiveservices.azure.com' }
        { name: 'CONTENT_SAFETY_KEY', value: '@Microsoft.KeyVault(SecretUri=${secretAiKey.properties.secretUri})' }
        { name: 'MANDATE_SIGNING_SEED', value: '@Microsoft.KeyVault(SecretUri=${secretSeed.properties.secretUri})' }
        { name: 'SESSION_SECRET', value: '@Microsoft.KeyVault(SecretUri=${secretSession.properties.secretUri})' }
        { name: 'DB_PATH', value: '/home/data/cartpilot.db' }
        { name: 'SESSION_TOKEN_BUDGET', value: '120000' }
        { name: 'LOG_JSON', value: 'true' }
        { name: 'DEMO_MODE', value: 'true' }
        { name: 'APPLICATIONINSIGHTS_CONNECTION_STRING', value: appInsights.properties.ConnectionString }
      ]
    }
  }
  dependsOn: [kvRole, aiRole]
}

resource webDiag 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  name: 'to-log-analytics'
  scope: web
  properties: {
    workspaceId: logs.id
    logs: [
      { category: 'AppServiceConsoleLogs', enabled: true }
      { category: 'AppServiceHTTPLogs', enabled: true }
      { category: 'AppServiceAppLogs', enabled: true }
    ]
  }
}

output webAppName string = web.name
output webAppUrl string = 'https://${web.properties.defaultHostName}'
output aiServicesName string = ai.name
output keyVaultName string = kv.name
output logAnalyticsWorkspace string = logs.name
