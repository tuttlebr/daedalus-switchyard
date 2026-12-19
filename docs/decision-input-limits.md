# Decision input limits

Each decision profile sets an input budget for the classifier. The answering
model receives the complete request and applies its own context limit.

## Nemotron 3.5 Decision 8B NVFP4

Bundled Decision profiles include [the Nemotron fragment](../config/decision/nemotron.toml).
The [blended stage router](../config/routing/stage.toml) has no classifier input budget.

```toml
[routes.stage.classifier]
model = "nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4"
max_input_tokens = "auto"
truncate_input = true
timeout_ms = 15000
```

Switchyard requires exactly one matching entry in `GET /v1/models` and reads
its `max_model_len` on each classification. The serving limit can be lower
than the tokenizer's architectural maximum. Switchyard reserves one position,
so a 16,384-token context allows up to 16,383 tokens for the routing read.

The [gateway patch](../patches/decision-api-nemotron.patch) matches
[SGLang's NemotronDecisionEncoder](https://github.com/sgl-project/sglang/blob/2e64d25d1312e677ba40503748eb44f7bddc7e52/python/sglang/srt/entrypoints/systemone/nemotron_decision.py)
and the [checkpoint template](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4/blob/ef1a265d1bb1cf78685ef48cf249a9e3e0b28535/decision_template.jinja).
It renders a single choice with ordered option codes, escapes control tokens
in data, and includes the state separator and readout token. It counts that
prompt through `/v1/tokenize` with `add_special_tokens = false`. Scoring uses
the original question and serialized state on `/v1/systemone`. Nemotron
rejects nonempty `chat_template_kwargs`.

## Fitting and fallback

Nemotron and Elephant share a 15-second deadline for discovery, fitting and
scoring. Both use the same excerpt policy and support up to 26 routing options.

Requests that fit keep their selected conversation context. Oversized state is
replaced by marked excerpts, preserving both ends of each field. The opening
task, latest ordinary user message and newest context receive higher priority;
unused shares from short fields are reassigned to larger excerpts. System
instructions, tool arguments and tool results are included in the budget.
Routing instructions and option definitions remain intact. Each candidate is
token-counted again before scoring. Canonical state is sent as a JSON string,
which SystemOne accepts, to avoid differences in numeric JSON formatting between
Rust and Python.

The latest user instruction is retained even when older than the six-message
tool window. Tool-result messages normalized to the user role do not replace it.
Private reasoning continues to be omitted. Unsupported media follows the
existing fallback policy.

With fitting enabled, requests larger than 64 KiB can still fit the model.
Without fitting, the gateway enforces `max_request_bytes`. Missing serving
metadata, tokenizer errors, instructions that cannot fit and a mismatch
between the measured and reported token counts all select the default target.

## Other decision profiles

[Elephant](../config/decision/elephant.toml) discovers the service's single
model with `model = "auto"`. For Elephant, the [input budget patch](../patches/decision-api-input-budget.patch)
counts the generic System One choice prompt as a chat message with thinking
disabled. That renderer also works with the GB10 Elephant runtime. Use the
matching fragment when switching checkpoints.

## Local Groundhog

`config/decision/groundhog.toml` selects `baselabs/groundhog-1` on the `decision-api`
Service in `daedalus`. Switchyard reads the model's `max_model_len` from
`/v1/models` and sends the state and routing question to `/v1/systemone`.
Groundhog renders the question with OneJev and reports the input token count and
zero output tokens. The SGLang token fitter uses a different prompt template,
so the Groundhog profile sets `truncate_input = false`.

Discovery and scoring share a 45-second deadline. The default target handles
timeouts, classifier requests over 65,536 bytes, scorer errors, and responses
whose input token count reaches the advertised serving limit.

For a service running `baselabs/bison-1`, `config/decision/bison.toml` selects
that model with the same deadline, byte limit and truncation setting.

## Verification

Inspect `decision_api_input_prepared` events for `context_limit`, `input_tokens`,
`original_request_bytes`, `request_bytes` and `truncated`. These fields record
sizes and flags without logging the prompt.
The 20-question probe discovers the same hosted limit and checks token counts
for its small synthetic cases. Gateway tests cover truncation itself.

Validation covers changing served limits, missing/invalid metadata, exact input
boundaries, tokenizer errors and deadlines, oversized instructions, Unicode tool
results, retained current tasks, unchanged answering requests and legacy routing.
Authorized live synthetic checks can additionally exercise an isolated gateway
through `/v1/decision`, without calling an answering provider. Pin the image,
routes hash, served model/limit and load when comparing fitting latency. A
successful size-boundary test does not establish routing or answer quality.
