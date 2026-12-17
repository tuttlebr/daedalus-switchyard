# Local model request pin

The [legacy transport fixture](../tests/fixtures/legacy_transport.toml) preserves
the former Bolt routes for protocol tests. To find the aliases available for
deployment, compose the selected root `routes_*.toml` file.

The historical `daedalus/local` and `daedalus/hindsight-local`
routes requested `nvidia/NVIDIA-Nemotron-3.5-Bolt-74B-A9B-24GB` through the
shared Dynamo gateway. Both aliases selected the same weights, including
for clients configured for image input.

The historical serving artifact was pinned separately to revision
`c6cc2e8ffa353403213d6b9b18aaf8eb684d705a`. Check the deployed artifact to identify which weights and backend configuration
served a request. Evaluate output quality and application benefit separately.

| Route configuration  | Fixed local targets                |
| -------------------- | ---------------------------------- |
| Historical OpenAI variant | `local`, `hindsight_local` |
| Historical hosted-provider variant | `local`, `hindsight_local` |

Both historical profiles used a Chat client and `LOCAL_API_KEY` mechanism at
`http://inference-gateway-internal.daedalus-dynamo.svc.cluster.local:8000/v1`.
The gateway requires a valid `LOCAL_API_KEY` and routes by the target's `model`
field. A different local model can be selected using its advertised `/v1/models`
ID without changing the client URL; update model-specific options accordingly.
In those profiles the aliases were fixed passthrough routes with no classifier
or cloud fallback. Today's `routes_local.toml` uses Inkling and the shared
`daedalus/low`, `daedalus/high` and `daedalus/max` aliases.

In the fixture, the `local` target enables thinking and requests efficient reasoning with
`chat_template_kwargs = { enable_thinking = true, medium_effort = true }`. The
typed Dynamo extension `nvext = { max_thinking_tokens = 256 }` bounds a
reasoning span within the independent request output limit. It is not an
aggregate workflow reasoning ceiling. `hindsight_local` keeps its
nonthinking default and does not force a thinking-token budget. Trusted caller
fields retain the existing shallow merge precedence.

Reintroducing local destinations requires an explicit provider configuration
change, consumer compatibility checks and capability verification. Preserve
current cloud, classifier, route, credential and deployment contracts.
The `none` option and `daedalus/none` alias are retired; do not restore them for
background or vision roles.

Retiring a previous inference worker must preserve the existing gateway address,
NodePort, model-header routes, authentication and supported compatibility IDs.
Catalogue aliases must identify the actual loaded Bolt checkpoint. Keep caches
and a rollback configuration; changing these scalar route files does not itself
retire a worker or verify model-serving compatibility.
