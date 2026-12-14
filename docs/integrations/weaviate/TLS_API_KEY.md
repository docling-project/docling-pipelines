# Connect to a custom Weaviate endpoint with TLS and an API key

Use this guide to connect the Docling Pipelines VectorDB operator to a Weaviate endpoint provided by your service
operator. The UI and CLI use the same connection settings. TLS verifies the server's identity; the API key
authenticates Docling Pipelines to Weaviate. No client certificate or private key is required.

## Table of Contents

- [Enable TLS on the server side](#enable-tls-on-the-server-side)
- [Get the connection details](#get-the-connection-details)
- [Configure certificate trust](#configure-certificate-trust)
- [Connect through the UI](#connect-through-the-ui)
- [Connect through the CLI](#connect-through-the-cli)
- [Verify the connection and writes](#verify-the-connection-and-writes)

## Enable TLS on the server side

Enabling TLS does not change Weaviate collections, indexes, or data. If Weaviate already accepts the API key,
the service operator can keep that authentication setup and add TLS at a reverse proxy, load balancer, or ingress.
See [Weaviate's TLS deployment guide](https://docs.weaviate.io/weaviate/tutorials/tls-ssl).

1. **Publish TLS endpoints for both protocols.** Route the HTTPS endpoint to Weaviate's REST port and the TLS gRPC
   endpoint to its gRPC port. The gRPC route must use HTTP/2, not HTTP/1.1. If the proxy terminates TLS and connects to
   a plaintext gRPC upstream, configure HTTP/2 without TLS (`h2c`) on that upstream. Keep plaintext listeners on a
   restricted network; use TLS to the backend as well if that connection crosses an untrusted network.
2. **Install the server certificate and private key at the TLS terminator.** Use certificates whose Subject
   Alternative Names (SANs) cover the client-facing hostnames. For a self-signed endpoint, share only the public
   certificate (or the CA bundle for a private CA). For a publicly trusted CA, configure the listener to present
   the server certificate and required intermediates. The private key stays on the server or proxy.
3. **Keep API-key authentication on Weaviate.** Forward the authorization header and gRPC metadata to Weaviate.
   Confirm that the supplied key has access to the collection and that anonymous access to protected operations is
   disabled. If API-key authentication is not enabled, configure it using
   [Weaviate's authentication guide](https://docs.weaviate.io/deploy/configuration/authentication).

Both certificate options can use the same Weaviate instance. To compare them without interrupting other clients,
use separate TLS listeners or hostnames that route to that instance.

## Get the connection details

Ask your Weaviate service operator or connectivity team for:

- **The HTTPS hostname and port, and the gRPC hostname and port.** Both must use TLS and be reachable from the
  Docling Pipelines backend and any workers. The gRPC listener or proxy must support gRPC over HTTP/2. An HTTPS
  endpoint alone is not enough. Ask for the actual TLS ports; they may differ from the plaintext ports.
- **Certificate trust details.** Ask whether each listener uses a publicly trusted certificate, a self-signed server
  certificate, or a certificate issued by a private certificate authority (CA). The certificate must cover the name
  you use to connect. Prefer a DNS hostname listed in the certificate's SAN. An IP address works only if it appears
  as an IP SAN. For a public CA, the server or proxy must serve the intermediate certificates needed to complete
  the chain. For self-signed or private-CA endpoints, obtain the public certificate or CA bundle through a trusted
  channel.
- **An API key and collection name.** Use your normal secret delivery process. The UI needs permission to list
  collections. Both UI and CLI runs need permission to read the target collection's schema and write objects. If
  the collection does not exist, the key also needs permission to create it. If an existing collection is missing
  mapped scalar properties, the operator tries to add them and needs permission to update its schema. A service
  operator can add the properties in advance instead of granting schema-update permission. Reading objects back
  requires object-read permission.

[Check HTTPS without writing data](#verify-the-connection-and-writes) using the schema request below. To verify
writes, use a dedicated collection unless you intend to write objects and allow any necessary schema changes in the
supplied collection.

An on-premises deployment uses **Custom endpoint** (`connection_type: "custom"`). `"on-prem"` is not a valid
configuration value. For API-key authentication, both transports must use TLS: set `secure: true` and
`grpc_secure: true`, or omit `grpc_secure` to inherit `secure`. If you were given plaintext ports, ask for TLS-enabled
endpoints before proceeding. Changing the booleans on the client does not enable TLS on the server.

## Configure certificate trust

Set `WEAVIATE_API_KEY` in the environment of the CLI, the Python API, and any workers that connect to Weaviate.
Use `$WEAVIATE_API_KEY` as a literal reference in the flow, not the key itself. A supported
[secret-store reference](../../guides/SECRETS_GUIDE.md) is another option.

### Self-signed certificate or private CA

For a self-signed server certificate, trust the server's public certificate. For a private CA, use its CA certificate
bundle. If the HTTPS and gRPC listeners need different trust anchors, supply the appropriate bundle for each. Never
use a server private key as a trust file.

```bash
export SSL_CERT_FILE=/absolute/path/to/weaviate-https-ca.pem
export GRPC_DEFAULT_SSL_ROOTS_FILE_PATH=/absolute/path/to/weaviate-grpc-ca.pem
```

Set these variables before starting the CLI, Python API, or worker processes and restart existing processes after
changing them. Make the PEM files readable from those processes, including inside any containers. Installing a
certificate in the browser alone does not configure the backend.

Set `trust_env: true` in the flow to let the HTTPS client read `SSL_CERT_FILE`. gRPC reads its own roots file
independently of `trust_env`; the same PEM path can be used for both if both listeners share a trust anchor. If the
process also needs public roots for other services, include those in any replacement bundle as needed. Enabling
`trust_env` also enables supported environment proxy settings. Certificate and hostname verification stay on.

### Publicly trusted CA

Use the client defaults: leave `trust_env` unset or set it to `false`. Do not configure a custom CA bundle for this
connection. If you previously tested with private roots, run this scenario without those overrides in the CLI, Python
API, and worker environments. In particular, `trust_env: false` does not clear `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH`.
Both HTTPS and gRPC must validate the endpoint using their default roots.

## Connect through the UI

1. Open a flow with a VectorDB node and set **Provider** to **Weaviate**. Select **Custom endpoint** under
   **Connection type**. If you cannot select **Weaviate** or **Custom endpoint**, or if **HTTP TLS** and **gRPC TLS**
   are not both shown after selecting **Custom endpoint**, [use the CLI](#connect-through-the-cli). The provider
   menu can list **Weaviate** even when the frontend does not include its connection controls.
2. Enter **Host** and **HTTP port** with the supplied HTTPS hostname (without `https://` or a path) and port.
   Turn **HTTP TLS** on. Enter **gRPC host** and **gRPC port**, and set **gRPC TLS** to **On** or **Same as HTTP**.
   If the gRPC hostname is the same, you can leave **gRPC host** blank.
3. Under **Authentication**, choose **API key** and enter the literal reference `$WEAVIATE_API_KEY`.
4. For a self-signed certificate or private CA, open **Advanced → Additional configuration (JSON)** and add
   `{"trust_env": true}`, preserving any other options. For a publicly trusted CA, omit the setting or set it to
   `false`.
5. Open the feature mappings and select your target collection, or use **Create new** if permitted. Match the
   collection's schema. For the [sample flow](../../../sample_flows/vectordb/weaviate_integration.json), example
   mappings are `doc_id_hash` → `pk`, `content` → `text`, and `embeddings` → `vector_embeddings`.
6. Save and run the flow. In **View run**, confirm that the VectorDB node writes documents without indexing failures.
   Loading the collection list confirms connectivity for discovery, not that the flow can write.

## Connect through the CLI

In your flow's VectorDB node, set `config.provider` to `weaviate` and update `config.provider_config` with the
supplied values. Keep the rest of your flow and its feature mappings. For a runnable starting point, copy the
[sample flow](../../../sample_flows/vectordb/weaviate_integration.json); it uses Ollama with `nomic-embed-text` for
embeddings.

This example uses publicly trusted certificates. Replace the example hostnames and ports with the values provided
to you, and specify your target collection. For self-signed certificates or a private CA, set `trust_env` to `true`
after configuring the PEM files above.

```json
{
  "connection_type": "custom",
  "collection_name": "DocpipeChunks",
  "host": "weaviate.example.com",
  "port": 443,
  "secure": true,
  "grpc_host": "weaviate-grpc.example.com",
  "grpc_port": 50051,
  "grpc_secure": true,
  "auth_type": "api_key",
  "api_key": "$WEAVIATE_API_KEY",
  "trust_env": false
}
```

```bash
docling-pipelines --flow-file weaviate-flow.json --validate &&
  docling-pipelines --flow-file weaviate-flow.json
```

Validation does not index data. After the run, check that the VectorDB node processed your input and reports no
indexing failures (`chunks_failed_to_index` is `0` when shown).

## Verify the connection and writes

You can check authenticated HTTPS from a shell with the API key configured. Replace the URL with the supplied HTTPS
endpoint. For a self-signed certificate or private CA, also set `WEAVIATE_HTTPS_CA_PEM` to the same PEM used for
`SSL_CERT_FILE`. Leave `WEAVIATE_HTTPS_CA_PEM` unset for publicly trusted certificates.

```bash
export WEAVIATE_URL=https://weaviate.example.com:443
weaviate_get() (
  if [ -n "${WEAVIATE_HTTPS_CA_PEM:-}" ]; then
    set -- "$@" --cacert "$WEAVIATE_HTTPS_CA_PEM"
  fi
  printf 'Authorization: Bearer %s\n' "$WEAVIATE_API_KEY" | curl --fail --silent --show-error --header @- "$@"
)
weaviate_get "$WEAVIATE_URL/v1/schema"
```

A successful schema response verifies HTTPS certificate trust and access to that endpoint, not gRPC. A successful
VectorDB write verifies the flow can use gRPC. After the UI or CLI run, check the target collection for a record from
that run rather than relying on previously stored objects. For example, use Weaviate's console or client to check the
mapped primary key and text for a known input document.

| Symptom | What to check |
| --- | --- |
| HTTPS certificate verification fails | Check the hostname, certificate chain, and PEM path. For a private trust anchor, confirm `trust_env: true` and `SSL_CERT_FILE` are set for the Python process. |
| HTTPS works but the flow cannot connect over gRPC | Confirm the TLS-enabled gRPC host and port, HTTP/2 routing, and gRPC trust roots. A valid HTTPS endpoint does not prove the gRPC listener is reachable. |
| Authentication or authorization fails | Verify the key is available to the process that connects, is accepted by the server, and has permission for the collection and operation. An HTTP `401` or `403` from the schema check helps distinguish this from a TLS failure. |
| The operator rejects plaintext settings | Use the TLS endpoints provided by the service operator and enable TLS for both transports. Do not disable certificate verification or skip initialization checks to work around connection errors. |
