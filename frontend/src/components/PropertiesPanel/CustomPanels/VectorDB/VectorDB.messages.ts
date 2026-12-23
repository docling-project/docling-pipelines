import { defineMessages } from 'react-intl';
import type { MessageDescriptor } from 'react-intl';
import type { SingleStoreFieldError } from './providers/singlestore';
import type { WeaviateFieldError } from './providers/weaviate';

export const messages = defineMessages({
  featureMappingTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.featureMappingTitle',
    defaultMessage: 'Map features to resource columns',
  },
  featureMappingDesc: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.featureMappingDesc',
    defaultMessage: 'Select features from connected nodes and add them to your target resource columns',
  },
  addFeatureMappings: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.addFeatureMappings',
    defaultMessage: 'Add feature mappings',
  },
  provider: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.provider',
    defaultMessage: 'Provider',
  },
  selectProvider: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.selectProvider',
    defaultMessage: 'Select provider',
  },
  connectionTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.connectionTitle',
    defaultMessage: 'Connection',
  },
  authenticationTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.authenticationTitle',
    defaultMessage: 'Authentication',
  },
  advancedTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.advancedTitle',
    defaultMessage: 'Advanced',
  },
  host: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.host',
    defaultMessage: 'Host',
  },
  port: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.port',
    defaultMessage: 'Port',
  },
  useSsl: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.useSsl',
    defaultMessage: 'Use SSL/TLS',
  },
  verifySslCerts: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.verifySslCerts',
    defaultMessage: 'Verify SSL Certificates',
  },
  off: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.off',
    defaultMessage: 'Off',
  },
  on: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.on',
    defaultMessage: 'On',
  },
  databaseName: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.databaseName',
    defaultMessage: 'Database Name',
  },
  secureTls: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.secureTls',
    defaultMessage: 'Secure (TLS/SSL)',
  },
  authMethod: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.authMethod',
    defaultMessage: 'Authentication method',
  },
  selectMethod: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.selectMethod',
    defaultMessage: 'Select method',
  },
  authNone: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.authNone',
    defaultMessage: 'None',
  },
  authBasic: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.authBasic',
    defaultMessage: 'Basic (username / password)',
  },
  authJwt: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.authJwt',
    defaultMessage: 'JWT token',
  },
  authAws: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.authAws',
    defaultMessage: 'AWS IAM',
  },
  username: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.username',
    defaultMessage: 'Username',
  },
  password: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.password',
    defaultMessage: 'Password',
  },
  jwtToken: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.jwtToken',
    defaultMessage: 'JWT Token',
  },
  awsRegion: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.awsRegion',
    defaultMessage: 'AWS Region',
  },
  authType: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.authType',
    defaultMessage: 'Auth Type',
  },
  selectAuthType: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.selectAuthType',
    defaultMessage: 'Select auth type',
  },
  passwordTooltip: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.passwordTooltip',
    defaultMessage: 'Password for password-based authentication.',
  },
  token: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.token',
    defaultMessage: 'Token',
  },
  tokenTooltip: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.tokenTooltip',
    defaultMessage: 'API token for Milvus cloud or wx.data deployments.',
  },
  uri: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.uri',
    defaultMessage: 'URI',
  },
  additionalConfig: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.additionalConfig',
    defaultMessage: 'Additional configuration (JSON)',
  },
  additionalConfigHelperText: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.additionalConfigHelperText',
    defaultMessage: 'Extra provider-specific options not covered above',
  },
  additionalConfigInvalid: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.additionalConfigInvalid',
    defaultMessage: 'Must be a valid JSON object',
  },
  errorTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.errorTitle',
    defaultMessage: 'Error',
  },
  advancedConfigInvalidError: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.advancedConfigInvalidError',
    defaultMessage: 'Advanced JSON configuration must be a valid JSON object before opening feature mappings.',
  },
  milvusLiteBinaryWarningTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.milvusLiteBinaryWarningTitle',
    defaultMessage: 'Milvus Lite restriction',
  },
  milvusLiteBinaryWarning: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.milvusLiteBinaryWarning',
    defaultMessage:
      'Milvus Lite does not support binary vectors. Use standalone, grpc, or uri deployments for binary vector indexes, or set Quantization to "None" in the upstream Embeddings operator.',
  },
  openSearchBinaryWarningTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.openSearchBinaryWarningTitle',
    defaultMessage: 'OpenSearch restriction',
  },
  openSearchBinaryWarning: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.openSearchBinaryWarning',
    defaultMessage:
      'OpenSearch does not support binary vectors. Use a provider that supports binary vectors (such as Milvus), or set Quantization to "None" in the upstream Embeddings operator.',
  },
  weaviateConnectionType: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateConnectionType',
    defaultMessage: 'Connection type',
  },
  weaviateConnectionTypeHelper: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateConnectionTypeHelper',
    defaultMessage:
      'Choose Custom endpoint to enter the host and HTTP/gRPC ports for a local or remote Weaviate instance. Choose Weaviate Cloud to enter the cluster URL from the Weaviate Cloud console.',
  },
  weaviateSelectConnectionType: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateSelectConnectionType',
    defaultMessage: 'Select connection type',
  },
  weaviateConnectionCustom: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateConnectionCustom',
    defaultMessage: 'Custom endpoint',
  },
  weaviateConnectionCloud: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateConnectionCloud',
    defaultMessage: 'Weaviate Cloud',
  },
  weaviateClusterUrl: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateClusterUrl',
    defaultMessage: 'Cluster URL',
  },
  weaviateHttpPort: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateHttpPort',
    defaultMessage: 'HTTP port',
  },
  weaviateHttpTls: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateHttpTls',
    defaultMessage: 'HTTP TLS',
  },
  weaviateGrpcHost: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateGrpcHost',
    defaultMessage: 'gRPC host',
  },
  weaviateGrpcHostHelper: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateGrpcHostHelper',
    defaultMessage: 'Leave empty to use the host above',
  },
  weaviateGrpcPort: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateGrpcPort',
    defaultMessage: 'gRPC port',
  },
  weaviateGrpcTls: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateGrpcTls',
    defaultMessage: 'gRPC TLS',
  },
  weaviateSelectGrpcTls: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateSelectGrpcTls',
    defaultMessage: 'Select gRPC TLS setting',
  },
  weaviateGrpcTlsInherit: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateGrpcTlsInherit',
    defaultMessage: 'Same as HTTP',
  },
  weaviateTlsAlertTitle: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateTlsAlertTitle',
    defaultMessage: 'TLS required',
  },
  weaviateTlsAlert: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateTlsAlert',
    defaultMessage:
      'Both HTTP and gRPC must use TLS when authentication is configured. Credentials must not be sent over an unencrypted connection.',
  },
  weaviateAuthApiKey: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateAuthApiKey',
    defaultMessage: 'API key',
  },
  weaviateAuthBearerToken: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateAuthBearerToken',
    defaultMessage: 'Bearer token',
  },
  weaviateErrorConnectionType: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateErrorConnectionType',
    defaultMessage: 'Select Custom endpoint or Weaviate Cloud',
  },
  weaviateErrorStoredCredentials: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateErrorStoredCredentials',
    defaultMessage: 'The saved username or password is missing or invalid. Select another authentication method here, or correct the credentials in the flow configuration.',
  },
  weaviateErrorRequired: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateErrorRequired',
    defaultMessage: 'This field is required',
  },
  weaviateErrorEndpointWhitespace: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateErrorEndpointWhitespace',
    defaultMessage: 'Remove spaces before or after the address',
  },
  weaviateErrorPortRange: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateErrorPortRange',
    defaultMessage: 'Enter a port from 1 to 65535',
  },
  weaviateErrorVaultIncomplete: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateErrorVaultIncomplete',
    defaultMessage: 'Enter one Vault reference as vault://provider/path with an optional #key',
  },
  weaviateErrorTlsRequired: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.weaviateErrorTlsRequired',
    defaultMessage: 'TLS must be on when authentication is configured',
  },
  singlestoreDatabase: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreDatabase',
    defaultMessage: 'Database',
  },
  singlestoreDatabaseHelper: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreDatabaseHelper',
    defaultMessage: 'An existing database. It is not created for you.',
  },
  singlestoreTableName: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreTableName',
    defaultMessage: 'Table name',
  },
  singlestoreTableNameHelper: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreTableNameHelper',
    defaultMessage: 'The table is created when it does not exist.',
  },
  singlestoreSslMode: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreSslMode',
    defaultMessage: 'SSL mode',
  },
  singlestoreSelectSslMode: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreSelectSslMode',
    defaultMessage: 'Select SSL mode',
  },
  singlestoreSslModeDisable: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreSslModeDisable',
    defaultMessage: 'Disable (no encryption)',
  },
  singlestoreSslModeRequire: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreSslModeRequire',
    defaultMessage: 'Require (encrypt only)',
  },
  singlestoreSslModeVerifyCa: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreSslModeVerifyCa',
    defaultMessage: 'Verify CA',
  },
  singlestoreSslModeVerifyIdentity: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreSslModeVerifyIdentity',
    defaultMessage: 'Verify identity',
  },
  singlestoreSslCa: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreSslCa',
    defaultMessage: 'CA bundle path',
  },
  singlestoreSslCaHelper: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreSslCaHelper',
    defaultMessage: 'Used by Verify CA and Verify identity. Leave empty to use the system trust store.',
  },
  singlestoreErrorRequired: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreErrorRequired',
    defaultMessage: 'This field is required',
  },
  singlestoreErrorHostInvalid: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreErrorHostInvalid',
    defaultMessage: 'Enter a host name or IP address, not a URL, and remove spaces before or after it',
  },
  singlestoreErrorPortRange: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreErrorPortRange',
    defaultMessage: 'Enter a port from 1 to 65535',
  },
  singlestoreErrorIdentifierInvalid: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreErrorIdentifierInvalid',
    defaultMessage:
      'Use up to 64 letters, numbers, and underscores, starting with a letter or underscore',
  },
  singlestoreErrorSslMode: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreErrorSslMode',
    defaultMessage: 'Select Disable, Require, Verify CA, or Verify identity',
  },
  singlestoreErrorVaultIncomplete: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreErrorVaultIncomplete',
    defaultMessage: 'Enter one Vault reference as vault://provider/path with an optional #key',
  },
  singlestoreErrorPasswordRequiresTls: {
    id: 'src.components.PropertiesPanel.CustomPanels.VectorDB.singlestoreErrorPasswordRequiresTls',
    defaultMessage: 'Encryption must be on when a password is set. Select Require or a Verify option, or remove the password.',
  },
});

/** Localized message for each SingleStore field validation code. */
export const singlestoreErrorMessages: Record<SingleStoreFieldError, MessageDescriptor> = {
  required: messages.singlestoreErrorRequired,
  host_invalid: messages.singlestoreErrorHostInvalid,
  port_range: messages.singlestoreErrorPortRange,
  identifier_invalid: messages.singlestoreErrorIdentifierInvalid,
  unsupported_ssl_mode: messages.singlestoreErrorSslMode,
  vault_reference_incomplete: messages.singlestoreErrorVaultIncomplete,
  password_requires_tls: messages.singlestoreErrorPasswordRequiresTls,
};

/** Localized message for each Weaviate field validation code. */
export const weaviateErrorMessages: Record<WeaviateFieldError, MessageDescriptor> = {
  unsupported_connection_type: messages.weaviateErrorConnectionType,
  required: messages.weaviateErrorRequired,
  endpoint_whitespace: messages.weaviateErrorEndpointWhitespace,
  port_range: messages.weaviateErrorPortRange,
  vault_reference_incomplete: messages.weaviateErrorVaultIncomplete,
  tls_required: messages.weaviateErrorTlsRequired,
};
