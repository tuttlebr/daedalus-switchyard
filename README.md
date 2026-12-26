# Switchyard on Daedalus

Daedalus builds NVIDIA-NeMo Switchyard v0.3.0 from commit
`336196f6fbfc97ddc71c1700f6092e564e9f23c2` with local patches for target-model
aliases, Fireworks transport compatibility, credential redaction, Composite
fallback, and native decision routing. The Helm chart runs the gateway as a non-root workload in the `daedalus` namespace.

The gateway exposes OpenAI Chat Completions (`/v1/chat/completions`), OpenAI
Responses (`/v1/responses`), and Anthropic Messages (`/v1/messages`), plus
`/v1/models`, `/health`, and `/metrics`. The route file selected at deployment determines which routes the gateway serves.

Daedalus is a personal project by [Brandon Tuttle](https://github.com/tuttlebr).
It has no company affiliation.

[Get help](SUPPORT.md) · [Accessibility](SUPPORT.md#accessibility) ·
[Contribute](CONTRIBUTING.md) · [Code of conduct](CODE_OF_CONDUCT.md) ·
[Report a vulnerability](SECURITY.md#report-a-vulnerability) · [License](#license)

## Place in the Daedalus architecture

The Rust Agent sends model requests to Switchyard. The selected routing
profile chooses a target, calls its provider and streams the reply. The Agent
authorizes and runs tools. It calls Context for retrieval and infrastructure
tools, Sandbox for execution and Hindsight for bank-scoped memory.

The Agent sends each tool result and the previously served target to the
gateway. The [blended profile](routes_blended.toml) evaluates the recent
history on each request. [Decision profiles](docs/standalone-decision-routing.md)
reuse a valid target across a task, even on another replica. Explicit aliases
bypass automatic selection. Treat tool results as untrusted input.

Correlate model calls using propagated request IDs. Agent run IDs, provider
affinity, sandbox execution IDs, ingestion jobs and MCP sessions are separate
identities. When a shared contract changes, test the gateway locally and check the source routes,
rendered ConfigMaps and running image revisions across the affected services. Use
the parent monorepo’s `daedalus-co-design` skill for the joint check and its
sanitized findings.

### Connect an Agent or another client

Set the Agent's `TOOL_CALLING_LLM_MODEL_BASE_URL` to this gateway's reachable
API root ending in `/v1`, and `TOOL_CALLING_LLM_MODEL_MODEL` to `daedalus` for
automatic routing. Its explicit `workflow.model_routes` must resolve to aliases
in the selected profile. Omitting the Agent's `model_profile` uses that main
model; it does not independently turn on gateway routing.

Provider credentials belong to the gateway and are selected by `api_key_env`.
The bundled caller interface has no bearer-key requirement; an Agent client
that requires a nonempty key can use a non-secret placeholder. Frontend Daedalus
application API keys authenticate the Agent application, a separate endpoint.

Use SSE-capable clients for gateway generation. Calling the gateway directly
returns model output and proposed tool calls; your client executes those tools
and submits their results. To use Daedalus's configured tools, user scope and
chat persistence, call the Agent's frontend compatibility API instead.

## Provider configurations

Selectable provider sources are every root-level `routes_*.toml` file. Discover
that inventory instead of maintaining a fixed provider list:

```bash
ls routes_*.toml
```

Select a file explicitly for validation, probes and deployment. Deployment also
accepts an operator's saved `ROUTES_FILE` in local `.env`; caller environment or
Make command-line selection takes precedence, including explicit empty values.
No provider is chosen by filename order or an implicit default. Adding a provider file adds it
to the configuration contract tests and creates its `deploy-route_<provider>`
Make target. Each file selects reusable components and any explicit overrides.
Check the composed clients, credentials, target models, reasoning payloads,
public aliases and fallback when onboarding a provider; matching profile names
do not establish equivalent behavior.

### Composing configurations

The root files are small deployment profiles. Shared decision-service settings,
routing policy, and provider definitions live separately:

| File | What to edit there |
| --- | --- |
| `config/decision/nemotron.toml` | NVIDIA Nemotron 3.5 Decision 8B NVFP4, the local classifier for Decision profiles |
| `config/decision/groundhog.toml` | Local Groundhog decision endpoint, served model, timeout, and input limits |
| `config/decision/bison.toml` | Alternative local Bison decision profile for a service running that model |
| `config/decision/elephant.toml` | Optional Elephant profile with automatic model discovery and token fitting |
| [`config/routing/stage.toml`](config/routing/stage.toml) | Local low and high targets, escalation sensitivity and hold period |
| `config/routing/four-category.toml` | Decision route, instructions, categories and probability gates |
| `config/routing/aliases.toml` | Shared explicit low, high and max passthroughs |
| `config/llms/<provider>.toml` | Provider clients, credential references, models, generation settings, and headers |
| `routes_<profile>.toml` | Component selection and intentional differences for that combination |

For example, `routes_baseten.toml` selects:

```toml
include = [
  "config/llms/baseten.toml",
  "config/decision/nemotron.toml",
  "config/routing/four-category.toml",
]
schema_version = 1
```

To try another combination, create another root `routes_*.toml` selecting the
desired files. Fragments can also include other fragments. Every include path
is relative to the file declaring it, independently of the shell's working
directory. Includes are local paths, without globbing or environment expansion.

Files merge in listed order, and the declaring file applies last. Tables merge
recursively; later scalar values and arrays replace earlier values. A table
cannot replace a scalar or vice versa. Arrays are replaced as a whole, including
arrays of tables. Omitted keys remain inherited; there is no deletion operator.
Use a different base fragment when a combination must omit an inherited route.
Missing files, cycles, malformed includes, and table/value conflicts fail before
Helm or cluster changes. Keep overrides small and explicit to avoid new drift.

### Blended automatic routing

[The blended profile](routes_blended.toml) includes the provider targets and
the native `stage_router`. Its automatic `daedalus` route has no classifier
or remote judge. With `efficient_first`, a fresh request starts at `low`.
The gateway checks recent history on each continuation. Repeated tool
timeouts can switch the target to `high`. The availability fallback from
`low` is also `high`. The `low` target uses the local `inkling-codex` adapter
with `chat_template_kwargs.reasoning_effort` set to `high`. The `high` target
uses Mistral 5 Nano through OpenRouter. Automatic escalation can therefore
send the conversation, tool definitions and tool results to a hosted model.
Select `daedalus/low` to pin generation to the local target.

The blended local client sets `fallback_on_not_found = true`. Dynamo can
accept connections while its model is still registering. If a completion
returns HTTP 404 before streaming, Switchyard immediately tries the next
candidate on the automatic route. This applies to any such 404 on that
client, including a misconfigured URL. Requests carrying `previous_response_id`
or `conversation` keep the 404 because the missing resource may be provider
state. Explicit aliases have no alternate candidate. Other clients default
to `false`.

Deploy the image with the [404 fallback patch](patches/model-not-found-fallback.patch)
and the blended configuration together. Older images reject the new field.
For rollback, restore both the previous image and its configuration.

The pinned server spells the hold setting `capable_hold_turns`. Zero lets
the router re-evaluate the next request. A fresh task in the same session
starts on `low`. The router uses text signals. Keep negated
timeout labels out of successful tool metadata and preserve actual output.
The Agent reports `Within time limit: True` for timely commands and
`Timed out: True` for real sandbox timeouts.

Stage does not estimate the difficulty of an opening question. Request
`daedalus/high` to start on Nano. An explicit `daedalus/max` selects
Mistral 5 Flash. Both hosted targets use the OpenRouter Responses API
with reasoning enabled and provider selection restricted to `mistral/eu`.
Keep the OpenRouter credential available for both targets and deployment checks.

The [stream tests](tests/test_stream_contract.py) exercise healthy commands,
repeated timeouts, a fresh request in the same session and explicit
overrides. Test those cases through the Agent too. Compare completed answers
and tool calls on matched tasks before promoting a policy change.

### Decision profiles

These profiles share probability gates and a `high` default. A root profile
can override settings such as `[routes.stage.classifier.choices.low]`. Remove
that override to inherit the shared value again.

`routes_local.toml` uses `inkling-codex` for `low` and the base
`thinkingmachines/Inkling-2-Mini` for `high`, both with high reasoning effort.
Its `max` target uses the base model with
`max` effort. It calls the Dynamo frontend in the `daedalus-dynamo` namespace
over OpenAI Chat Completions without a provider API key. The URL and model IDs
are in `config/llms/local.toml`. Select it with `ROUTES_FILE=routes_local.toml`.

Inspect the composed configuration without resolving header variables:

```bash
python3 scripts/render_routes.py routes_baseten.toml /tmp/switchyard-composed.toml --compose-only
```

Render deployment-ready TOML with the existing `.env`/caller precedence:

```bash
bash scripts/render_routes.sh routes_baseten.toml /tmp/switchyard-routes.toml
make validate ROUTES_FILE=routes_baseten.toml
make deploy-existing ROUTES_FILE=routes_baseten.toml
```

The renderer expands includes before header substitution and removes the
`include` directive. Deployment validates, probes, and installs one flattened
snapshot, so source edits during the capability gate cannot change what is
deployed. Each source file is read once per composition; finish edits across
fragments before starting a deployment. The rendered ConfigMap is self-contained,
and existing release backups and rollback remain independent of source files.

Standalone TOML files remain supported. Switchyard itself does not understand
the local `include` directive: direct server or Helm use requires the rendered
file. Route smoke tests, judge probes, and API-key discovery also understand
composed profiles. No additional Python package or server image change is needed.

The chart's embedded `config.routesToml` is an older GLM example with the
upstream classifier's `user_turn` trigger. The standalone profiles below
also support the Daedalus run identity and serving-target handoff.
Direct Helm use must supply `--set-file config.routesToml=<rendered provider file>`
and the corresponding `apiKeySecret.keys`, just as the deployment script does.

### Classification and public aliases

On a Decision profile, automatic `daedalus` routing selects a category for the task.

| Category | Work requirements |
| --- | --- |
| `low` | Greetings, repetition, simple facts, routine queries and tool sequences, straightforward summaries, short explanations, rewrites and small tested edits |
| `high` | Conflicting evidence, interdependent constraints, complex implementation, investigation and correspondence drafted from notes |
| `max` | Exceptional reasoning or concrete high-impact decisions |

Choose the least expensive tier that can finish the hardest part of the task.
For example, listing meetings in time order usually fits `low`. Resolving
conflicts across calendars and project deadlines calls for `high`. A local
`low` target may take longer than a hosted model.

The explicit aliases `daedalus/low`, `daedalus/high` and `daedalus/max` bypass
classification. Before deploying, switch clients that request `daedalus/instant`
to `daedalus/low` or use `daedalus` for automatic routing. Public `none` is
retired. Providers can still use native reasoning values with that spelling.

On Decision profiles, tool continuations reuse the selected target. Uncertain,
below-gate, timed-out and invalid decisions select the profile's `default_target`.
A provider failure before output can try that default when it differs from the
selection. The agent carries the target that actually served the response into
the next automatic round. [Routing lifecycle](docs/standalone-decision-routing.md)

Classifier policy and provider target definitions are configured separately.
Inspect the target's `extra_body` to see its native reasoning settings.
Thresholds measure classifier preference. Category names do not prove
latency or cost ordering. Use matched quality/latency/cost evaluation before
claiming an improvement or tuning provider mappings.

```mermaid
flowchart LR
  A[Agent or API client] --> B[Switchyard]
  B -->|blended automatic| C[local low / hosted high]
  B -->|other automatic profiles| F[Decision · low / high / max]
  C --> D[Configured provider targets]
  F --> D
  B -->|Explicit alias| D
  D --> E[Provider-native payload]
```

### Provider transport and headers

Target `id` identifies a routing choice; `model` identifies the upstream model.
`extra_body` supplies defaults through a shallow top-level merge. Trusted caller
fields take precedence, including reasoning effort. Responses requests are
translated to Chat for Chat clients; native Responses clients use that transport.
On each provider request, Switchyard removes prior assistant reasoning from the
explicit conversation history, including on the local Inkling route. Visible
answers, tool arguments, results and call IDs stay in order. Each new pass uses
the selected reasoning effort and can return fresh reasoning to the caller.

Clients can send `model: "daedalus"` to `/v1/responses` for automatic routing.
The selected policy chooses the tier. Switchyard then prepares the request
for that provider. For Fireworks, the gateway makes the allowed JSON types
explicit on non-null presence checks and required-only branches in function
parameters. It keeps the original constraints, including exclusions. The
outgoing schema lives at `tools[].parameters` for Responses and
`tools[].function.parameters` for Chat. This conversion leaves the response
format, tool results and other providers' schemas alone.

Native OpenAI (`api.openai.com`) and Anthropic Messages keep reasoning paired
with tool calls. Native Responses also keeps reasoning paired with a stored
assistant message ID on endpoints requiring replay. For a compatible endpoint
with that requirement, set `requires_reasoning_replay = true` under its
`[llm_clients.<name>]` table. Switchyard applies the selected destination's
policy on each attempt. The provider manages any history referenced by
`previous_response_id`. [OpenAI function calling](https://developers.openai.com/api/docs/guides/function-calling),
[OpenAI stored item pairing](https://github.com/openai/openai-agents-python/issues/5507),
and [Anthropic extended thinking](https://platform.claude.com/docs/en/build-with-claude/thinking).

Every shipped generation target sets `extra_body.stream = true`. The
`required-streaming.patch` makes this a transport policy: even a same-format
caller sending `stream=false` receives SSE. Other `extra_body` fields remain
caller-overridable defaults. Token-counting/compaction auxiliary endpoints remain
buffered and omit `stream`; the decision classifier is a separate JSON API.
Use streaming-capable clients. The Daedalus runtime streams direct model forwards
and automation planning; the frontend folds planning SSE before validating a draft.
Deploy that frontend before the runtime/gateway policy. Old clients that expect a
single JSON completion must migrate to SSE. Do not add Responses-only `truncation`
to Chat target defaults.

Configured provider affinity headers are separate from request correlation and
routing sessions. The gateway preserves standard `user` through Responses-to-Chat
translation and allowlists `x-request-id`. Inbound arbitrary provider-affinity
headers are not forwarded with server-owned credentials.

Outbound TLS to providers, fallback targets and an HTTPS decision service offers
the hybrid `X25519MLKEM768` key exchange first and sends a classical X25519 share
in the same hello. An endpoint that supports the hybrid group negotiates it, which
keeps a recorded prompt or completion closed to someone who later breaks X25519.
Any other endpoint completes the X25519 handshake it used before.
`hybrid-key-exchange.patch` sets this order for every TLS client in the binary,
and the image build stops if the offer changes. The provider decides which group
a session uses, so confirm a new endpoint with
`openssl s_client -connect HOST:443 -groups X25519MLKEM768` before treating its
traffic as protected against later decryption.

Some provider files use `${GLOBAL_SESSION_ID}` in `llm_clients.*.extra_headers`.
Set it in the environment or `.env` when required by the selected file. Rendering
substitutes only those header values, once. Caller environment overrides `.env`;
missing/empty values, malformed references and control characters fail before
cluster changes. Rendered headers become ConfigMap values, not API-key Secret
entries. Changing a configured affinity ID requires redeployment.

```bash
bash scripts/render_routes.sh routes_fireworks.toml /tmp/switchyard-routes.toml
```

The server does not expand placeholders itself. Direct server/Helm invocation
must use the rendered file. Provider credentials remain in their configured
environment variables, discovered by `scripts/list_api_key_envs.py`.

## Automatic decision service

A Decision profile requires a separate decision service. Make its
configured endpoint reachable from the gateway. `/health` checks the gateway process,
so also check classification through the selected route when integrating a new
decision endpoint. Explicit aliases can work while automatic requests fall back
because the classifier is unavailable.

The shipped Decision profiles use [Nemotron 3.5 Decision 8B NVFP4](config/decision/nemotron.toml).
Switchyard requires `nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4` on the local
`decision-api` Service. It reads the serving limit from `/v1/models`, counts
the checkpoint's choice prompt through `/v1/tokenize`, and sends a System One
`effort` question to `/v1/systemone`. The gateway checks model identity,
option probabilities and token usage before applying the category thresholds.

Build the gateway with [the Nemotron patch](patches/decision-api-nemotron.patch)
when switching from Elephant. Older images send chat settings that Nemotron
rejects. The decision service must run the matching
[checkpoint](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4/tree/ef1a265d1bb1cf78685ef48cf249a9e3e0b28535)
on a compatible SGLang build. Check for a successful
`decision_api_input_prepared` event. A `high` response can also mean the
classifier failed and Switchyard used the default target.

The classifier sees the opening task, client instructions, six recent messages,
the latest user instruction and tool names. It omits private reasoning and
shortens only the classifier input when necessary. The text-only classifier
leaves unsupported media to the route's default target. The answering model
receives the original request. The optional Elephant, Groundhog and Bison
profiles remain available for services running those checkpoints.
See [input limits](docs/decision-input-limits.md) and
[standalone routing](docs/standalone-decision-routing.md).

Classifier service authentication uses optional `api_key_env`; the deployment
key discovery includes it. Caller credentials and arbitrary headers are not
forwarded to the judge. Routing grants no permissions or privacy guarantees.

## Validate and test

Use Python 3.11+, Bash 3.2+ (macOS `/bin/bash` included), Helm and kubectl. Select a file explicitly:

```bash
make validate ROUTES_FILE=routes_fireworks.toml
# Include new provider files automatically:
for routes in routes_*.toml; do
  make validate ROUTES_FILE="$routes"
done
```

Validation renders headers, discovers credential names, lints the chart and
performs a client-side Kubernetes dry run. It does not verify provider capability
or routing quality. The offline suite discovers every provider source:

```bash
python3 -m unittest discover -s tests -v
SWITCHYARD_TEST_BINARY=/path/to/switchyard-server \
  python3 -m unittest discover -s tests -v
```

Without the built binary, HTTP transport tests are skipped. Older algorithm
fixtures test compatibility separately from the current deployment policy.
`tests/test_responses_transport.py` discovers native Responses aliases and checks
forced streaming, target defaults, caller reasoning overrides and tool-result
IDs against a synthetic provider. It also checks native snapshot corrections;
see [native Responses snapshots](docs/responses-native-snapshots.md).
`tests/test_stream_contract.py` calls every route in every shipped profile
through both Chat and Responses. It checks that the provider receives
`stream=true` and the client receives SSE whether the caller requests streaming, sets it
to false or omits the field.
It also drops the upstream connection mid-stream and checks the terminal
`SwitchyardError` frame whose message starts with `upstream transport error: `;
the Daedalus agent retries on that frame. These fixtures do not verify real
provider capabilities.

Live probes require the intended configuration to be deployed first:

```bash
make test routes_fireworks.toml
make test ROUTES_FILE=routes_fireworks.toml TEST_BASE_URL=http://localhost:4000/v1
python3 scripts/test_decision_judge.py routes_fireworks.toml \
  --base-url http://127.0.0.1:30090/v1 --output /tmp/decision-routing-probe.json
```

These are real model requests. Route smoke sends one streaming Responses
request per configured alias, asks for `OK`, and defaults to 4096 output tokens
and 120 seconds per route. A pass needs completed, nonempty text; it is not a
quality benchmark. `TEST_TIMEOUT` and `TEST_MAX_OUTPUT_TOKENS` bound each request.
Without `TEST_BASE_URL`, the harness temporarily port-forwards the selected
context's `daedalus/service/switchyard:4000`. `TEST_NAMESPACE` and `TEST_SERVICE`
override that destination. The judge probe checks the question and score
contracts. Add [`--check-policy`](docs/standalone-decision-routing.md#check-a-routing-change)
to compare the decisions with the shared rubric. Verify answer quality
separately through the Agent. Neither probe deploys or verifies loaded/source parity.

## Repository layout

- `routes_*.toml`: selectable composition profiles and explicit overrides.
- `config/`: reusable decision-service, routing-policy and LLM fragments.
- `charts/switchyard/`: workload, Service and network policies.
- `Dockerfile` and `patches/`: pinned upstream build and transport/routing extensions.
- `scripts/deploy.sh`, `scripts/deploy_state.py`: capability gate, deployment and recovery.
- `scripts/check_capabilities.py`: generation/tool and context checks.
- `scripts/render_routes.*`: configuration composition and provider-header rendering.
- `tests/`: all-provider configuration and synthetic HTTP regressions.
- `docs/investigations/`: local investigation artifacts, ignored by Git and never added to commits.

## Build, publish, and deploy

Copy `.env.example` to `.env` if creating a new credential file. It contains a
`FIREWORKS_API_KEY` placeholder; add `OPENAI_API_KEY` when deploying the OpenAI
profile. Supply every `api_key_env` referenced by the selected file. `.env` is
ignored by Git. Caller environment values take precedence over `.env`; unrelated
variables are ignored. Credentials become Kubernetes Secret keys, not Helm
values or ConfigMap contents.

Providers with configured affinity placeholders require `GLOBAL_SESSION_ID` for shared affinity
headers. `.env.example` includes this non-secret setting; keep the existing ID
when migrating a deployment to preserve its affinity key.

Save the intended provider in `.env`, for example `ROUTES_FILE=routes_fireworks.toml`,
then use:

```bash
make deploy
# Override the saved selection for this deployment:
make deploy ROUTES_FILE=routes_openai.toml
```

`make deploy` validates the selected configuration, credentials and Kubernetes
context, renders/lints the chart, and passes the provider capability gate before
building or publishing. It builds the current checkout for `linux/amd64` with refreshed base images,
pushes the selected repository/tag, resolves that image's immutable repository
digest, and upgrades the existing release to that digest. Build, push or digest
resolution failures stop before Secret updates or release changes. This path
preserves existing resources and data; it does not uninstall the release or delete
PVCs. Its restart annotation and `imagePullPolicy: Always` also refresh containers
when the same source is redeployed.

Provider-specific convenience targets use the same path exactly once:

```bash
make deploy-route_fireworks
make deploy-route_openai
```

The Makefile discovers these targets from `routes_*.toml`; new provider files
create matching targets automatically.
To build or publish separately, use `make image` or `make publish`. To intentionally
deploy an already-published image without rebuilding:

```bash
make deploy-existing ROUTES_FILE=routes_fireworks.toml
make deploy-existing ROUTES_FILE=routes_openai.toml IMAGE_DIGEST=sha256:<digest>
```

Defaults and operator overrides:

| Setting | Default |
| --- | --- |
| `ROUTES_FILE` | Required explicit provider file; may be saved in local `.env` for deployment |
| `IMAGE_REPOSITORY` | `daedalus.ddns.me:5050/btuttle/switchyard` |
| `IMAGE_TAG` | `v0.3.0` |
| `IMAGE_PLATFORM` | `linux/amd64`, matching chart scheduling |
| `EXPECTED_CONTEXT` | `kubernetes-admin@kubernetes` |
| Namespace | `daedalus` (fixed by the deployment script) |
| `RELEASE_NAME` | `switchyard` |
| `SECRET_NAME` | `switchyard-api-key` |
| `HELM_TIMEOUT` | `10m` |
| `CAPABILITY_TIMEOUT` | `60` seconds |
| `CAPABILITY_MAX_OUTPUT_TOKENS` | `4096` |

The rebuild path discovers the pushed digest and rejects a preset `IMAGE_DIGEST`
so an old image cannot override the new build. Use `deploy-existing` for an explicit
digest or existing tag; that mode retains the same validation, backup and rollout
checks. Caller environment and Make command-line deployment settings override
`.env`. Change release/Secret names only when intending to change those resource names.

The script snapshots the selected TOML and renders header variables once, so
validation, probing and deployment use the same resolved contents even if the
source file or `.env` changes during probing. Before changing resources, the capability gate checks every
distinct provider/model/settings combination. Generation or tool failures block
deployment. Missing or insufficient advertised context limits emit warnings;
context lookup failures also warn. See the [capability gate](docs/capability-gate.md).

After the gate passes, deployment backs up live release resources and the API-key
Secret under `.deploy-backups/` (private and ignored by Git; override with
`DEPLOY_BACKUP_DIR`). It leaves an existing shared namespace untouched. Missing
Helm ownership metadata is repaired only for the two Switchyard network policies
after checking labels, ownership and complete rules against the rendered chart.
Conflicting owners or rules stop deployment before Secret/release changes.

Each deployment adds a restart annotation so Secret and mutable-image updates
reach new containers. The script checks rollout, ready EndpointSlices and HTTP
health. The intentional NodePort-only LoadBalancer class never receives a VIP,
so it uses these checks instead of Helm's load-balancer wait. Other Service
configurations retain Helm's wait.

If upgrade/readiness fails and a prior deployment can be restored, recovery
reinstates the saved live resources through a recovery Helm chart and restores
the prior Secret. The backup contains `restore.sh` for manual recovery:
`bash .deploy-backups/<deployment>/restore.sh`. Recovery creates a Helm revision.
Keep backups private because they contain credentials. Avoid rollback to an old
revision with a ClusterIP-only Service; the live snapshot preserves LAN access.

### Workload defaults

The chart runs one replica as UID/GID 1000, with a read-only root filesystem,
no privilege escalation, all capabilities dropped, `RuntimeDefault` seccomp,
and no mounted service-account token. CPU/memory requests are `50m`/`64Mi`;
limits are `1` CPU/`512Mi`. It requires `amd64` and excludes the ARM64
`daedalus-06` worker. Publish a compatible image and override `nodeSelector`
and `affinity` together if that topology changes; change `IMAGE_PLATFORM` with
those scheduling settings when building for another architecture.

The selected TOML is mounted as `routes.toml` from a ConfigMap. Startup,
readiness and liveness probes use `/health`. Logs default to `info`, shutdown
timeout to `30s`, and termination grace to 40 seconds. The PodDisruptionBudget
and Prometheus ServiceMonitor are disabled by default; the latter can scrape
`/metrics` when enabled.

## Call the route and preserve LAN access

The Service preserves HTTP NodePort **30260** for home-LAN clients throughout
`192.168.1.0/24`, including ordinary clients outside the cluster. For example,
use `http://192.168.1.234:30260/v1`; the same port works on each cluster node.
The chart's ingress policy also permits the Daedalus agent and Hindsight API
pods in the Switchyard namespace and the `app=phoenix` pods in the `phoenix`
namespace. These clients use:

```text
http://switchyard.daedalus.svc.cluster.local:4000/v1
```

The Service uses `LoadBalancer` with the unhandled
`daedalus.ai/nodeport-only` class to retain the fixed NodePort without allocating
a separate VIP. Cilium's `bpf.lbSourceRangeAllTypes=true` applies
`service.loadBalancerSourceRanges` before cross-node SNAT. The accompanying
policy permits forwarding on port 4000, including Cilium's `world` identity:
external connections retain that identity after cross-node SNAT. The Service
still restricts the original source to `192.168.1.0/24`; unrelated pods receive
no new grant. Deployment verifies the source-range filter is enabled.
If CiliumInternalIPs change, refresh `networkPolicy.nodeSourceCIDRs`.

After network changes, verify `/health`, `/v1/models` and a generation request
from a non-node LAN device, such as `daedalus-07` (`192.168.1.240`). Include
`192.168.1.234:30260` with the pod on another node to exercise external
forwarding. Deployment's cluster health checks alone do not verify this path.

The caller interface retains its HTTP contract without a new bearer-key
requirement. Provider credentials authenticate upstream requests. Local operator
checks can use `make test` or authenticated Kubernetes port forwarding.

```bash
curl http://switchyard.daedalus.svc.cluster.local:4000/v1/responses \
  -H 'Content-Type: application/json' \
  -d '{"model":"daedalus","input":"Inspect and fix the failing tests."}'
```

Use an explicit model such as `daedalus/high` to bypass classification.
Routed responses include `x-model-router-selected-model` and, when available,
`x-model-router-rationale`. The selected-model header identifies the target,
such as `high` or `xhigh`; the upstream request uses its configured `model`.

## License

The original work in this repository is licensed under the
[Apache License, Version 2.0](LICENSE).
The [upstream Switchyard source](https://github.com/NVIDIA-NeMo/Switchyard),
code included in patches and provider specifications retain their own terms.
Check the [pinned revision](Dockerfile) and provenance in `config/api-spec/`
before redistributing them.
