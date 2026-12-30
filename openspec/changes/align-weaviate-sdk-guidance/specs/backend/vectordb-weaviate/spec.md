## MODIFIED Requirements

### Requirement: Opt-in environment-based Weaviate transport trust

The Weaviate provider SHALL accept boolean `provider_config.trust_env`, default false, and SHALL forward it to the SDK's additional configuration for both self-hosted and Cloud connections. Runtime writes and metadata enrichment SHALL use the same setting. TLS certificate and hostname verification SHALL remain enabled. The existing gRPC trust configuration SHALL remain unchanged.

#### Scenario: Default does not opt the standard transport into environment settings
- **WHEN** a Weaviate configuration omits `trust_env` or sets it to false
- **THEN** its SDK additional configuration has `trust_env` false and the standard HTTPS transport does not opt into environment CA or proxy configuration

#### Scenario: OIDC session limitation
- **WHEN** the pinned SDK uses a separate OIDC HTTP session for bearer-token or username/password authentication
- **THEN** the documentation and generated configuration help SHALL explain that the OIDC session honors `trust_env` for environment CA and supported proxy settings, while gRPC certificate trust is configured separately

#### Scenario: Environment trust enabled
- **WHEN** `trust_env` is true
- **THEN** the SDK may use `SSL_CERT_FILE`, `SSL_CERT_DIR`, and its supported proxy environment settings

#### Scenario: Private CA trusted explicitly
- **WHEN** `trust_env` is true, `SSL_CERT_FILE` points to a valid CA bundle, and a TLS server presents a hostname-matching certificate issued by that CA
- **THEN** the HTTPS connection accepts the certificate without modifying certifi or disabling verification

#### Scenario: Untrusted certificate remains rejected
- **WHEN** `trust_env` is true but the server certificate is not trusted by the configured CA bundle
- **THEN** the connection fails without disabling certificate or hostname verification

#### Scenario: Runtime and enrichment use the same option
- **WHEN** a Weaviate node enables `trust_env`
- **THEN** both its runtime adapter and its metadata enrichment pass true into the shared Weaviate client

#### Scenario: Malformed environment trust is rejected before connecting
- **WHEN** `trust_env` is explicitly set to `null` or to a value that does not validate as a boolean
- **THEN** runtime configuration validation rejects it and flow enrichment reports a configuration error naming `trust_env` without echoing the value or attempting a connection

#### Scenario: Other providers unaffected
- **WHEN** an OpenSearch or Milvus node connects
- **THEN** its connection construction and certificate handling are unchanged
