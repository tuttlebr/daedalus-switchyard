# Standalone decision routing

Check the composed `routes_*.toml` profile first. The
[blended profile](../README.md#blended-automatic-routing) uses Stage, which
can change effort on each continuation and needs no Decision API.
The other shipped profiles use the standalone native
`decision_api` route for `daedalus`, with `classify_trigger = "user_turn"`.
The task categories are `low`, `high` and `max`. Each profile can independently
set `default_target`, explicit aliases and native provider settings.
Select a provider explicitly for validation, probing and deployment. The `stage`
table name remains for tooling; no `[routes.stage.stage]` is needed.

The decision model judges the whole task once. A Daedalus run keeps its target
through tool calls, steering, retries and final synthesis. The next run gets a
fresh choice, including in the same conversation. An uncertain decision, a
rejected score or an unavailable judge selects the configured default for the
run. Explicit profile aliases bypass classification.

The agent sends an opaque `x-switchyard-task-id` for the run. It reads
`x-model-router-selected-model` from the gateway response headers, so even
a stream interrupted before completion can carry its serving target into a
retry. If that header is unavailable, a completed response's model metadata
also supplies the target. The agent sends the target as
`x-switchyard-previous-target` on the next automatic call. The gateway checks it against the
current route's configured choices and default. This lets another replica
on the same profile continue the run without a judge call. Changing a target's
provider or model in a later configuration changes where that target goes.
The agent's per-attempt correlation ID
remains distinct. Provider session affinity is configured on the provider client.

A target with a verified combined input and output capacity can declare
`serving_context_tokens`. On Chat and Responses completions, the gateway sends
`x-switchyard-context-window` for the target that actually served the request,
including fallback and explicit passthrough. A target without a declared capacity
omits the header. The local Inkling targets declare 524,288 tokens. Update the
field when the serving recipe changes. The classifier has its own input limit.

Direct API clients can use a fresh task ID for each independent task and reuse
it for retries and tool calls. A session ID plus a stable turn ID or replayed
history also identifies a user turn. A client can carry the serving target from
the preceding response to continue across replicas. The per-route assignment
table is bounded and local to each gateway process. A request without an
acknowledged target or a recognizable task is classified normally. Restart or
eviction can require a new decision when a client relies solely on that table.

If a target fails before output, the existing provider fallback can try
`default_target` once it exhausts that target's configured retries. A successful
fallback becomes the serving target for subsequent calls. Errors after output
begins follow the existing stream and partial-result handling.

Change category criteria and probability gates in
`config/routing/four-category.toml`. Each root profile selects a classifier
from `config/decision/` and its target models from `config/llms/`. The root
profile can override either fragment.
Caller-supplied reasoning fields override a selected target's defaults through
a shallow merge; omit those overrides when measuring the configured mapping.

The gateway sends each new task to the decision service selected by the route.
The shipped Decision profiles select [Nemotron](../config/decision/nemotron.toml).
Switchyard checks the served model ID, reads the current context limit and
fits the text state to the checkpoint's decision template. The question has
three effort options and an `uncertain` option. The gateway uses the default
target for uncertain decisions, rejected scores or classifier failure.

Routing does not provide a local-processing or privacy boundary. Nemotron
sees the opening task and six recent messages. The gateway also keeps the
latest user instruction outside that window. The [input limits](decision-input-limits.md)
describe how fitting and fallback differ across decision services. Check
classification events separately from the serving target.

## Implementation and local checks

`patches/decision-api-standalone.patch` extends the pinned runner. The Dockerfile
applies it after the existing native classifier, metadata and discovery patches,
runs the native Rust contract tests and builds the server. The task-retention
patch adds the `user_turn` lifecycle. An explicitly configured standalone
`every_request` route preserves per-request decisions. Native Switchyard
documents the `every_request`, `user_turn` and `new_session` triggers for
its generic classifier. [Upstream trigger semantics](https://github.com/NVIDIA-NeMo/Switchyard/blob/336196f6fbfc97ddc71c1700f6092e564e9f23c2/docs/routing_algorithms/llm_classifier_routing.md#when-the-judge-runs)

The built gateway can be tested entirely against local HTTP fixtures:

```bash
SWITCHYARD_TEST_BINARY=/path/to/switchyard-server \
  python3 -m unittest discover -s tests -p test_decision_api.py -v
SWITCHYARD_TEST_BINARY=/path/to/switchyard-server \
  python3 -m unittest discover -s tests -p test_fireworks_chat_transport.py -v
```

The local cases exercise task retention and reset, legacy per-request routing,
Chat Completions and Responses, streaming, probability gates, classifier errors,
provider fallback and explicit profile bypass.

## Check a routing change

1. Validate the selected provider file against the intended built image. Promote
   compatible image/configuration together through the deployment capability gate.
2. Run `make test ROUTES_FILE=<selected-provider-file>` for live route smoke
   checks against the intended gateway. This sends model traffic and does not
   run the separate 20-question judge probe.
3. Run the 20-question probe against a reachable decision service using the
   command below. With `--check-policy`, the command exits nonzero if the
   winning category differs from the expected one or misses its gate. The
   ambiguous case should select `uncertain` and fall back. A rejected
   `max` score that serves `high` still counts as a miss. Omit the flag
   to inspect the scores without enforcing the shared rubric.
4. Replay representative multi-step tasks against the automatic alias and fixed
   `daedalus/high`. Include healthy continuations, failures requiring recovery,
   difficult synthesis after successful tools, and local-sensitive work. Record
   the winning label, probability, accepted flag, selected target, fallback
   reasons, task outcomes, tool correctness, latency and token use per call.
5. Keep a held-out QA set. Judge the policy by task quality and measured cost or latency. A target share
   of lower-effort choices says little about either. Discovery,
   tokenization, input fitting and classification share the selected classifier's
   `timeout_ms` budget. Measure its
   overhead with the answering path, including failures and fallback.

```bash
python3 scripts/test_decision_judge.py routes_local.toml --check-policy \
  --output /tmp/decision-routing-probe.json
```

The probe sends a single user message with no tools. Repeat the same words
through the Agent with its instructions and tool catalog. Compare short
rewrites with drafting a message from notes, and fixed calculations with
finding a schedule that satisfies multiple constraints. Check the final text
and unexpected tool calls even when both routes return all the requested facts.

## Rollback

Before rollout, retain the deployed image reference and Helm revision. A rollback
must restore the matching image and route configuration. If the checkpoint
also changed, restore the matching decision service release. The gateway
snapshot covers Switchyard alone. See the root README for the deployment
script's private backup and `restore.sh`. Preserve Secret contents, LAN exposure and fixed ports. An old source
file alone does not establish the configuration of the running release.

Keep validation results in a private local directory. The built gateway suite
tests protocol behavior, including compatibility with historical Composite fixtures.
Check deployed routing against its source, probe the selected provider, and compare
task quality on matched cases.
