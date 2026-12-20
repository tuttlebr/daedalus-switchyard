---
name: switchyard-provider-config
description: Audit or edit Switchyard provider TOMLs and test reasoning controls, extra_body and overrides on authorized endpoints.
---

# Switchyard providers

Resolve the repo from this file. Read its instructions and Git status.
Preserve local work and untracked specs. Review all `config/llms/**/*.toml`
unless scoped. Review is read-only. Separate edit, traffic and deployment
authority. Never request key values in chat or store them in TOML.

1. Discover `routes_*.toml`, includes and `config/api-spec/*`. Track orphan
   fragments and missing specs. Render with `scripts/render_routes.py`.
   Later includes override recursively, then entrypoint values win.
2. Follow [validation](references/validation.md) for each client and target.
   Check spec provenance, references, unions and restrictions against current
   official model docs. Inspect pinned gateway code, patches, defaults,
   translation and response streams. Validate the full outgoing request
   including model, input/messages, tools, streaming and nested fields.
   Mark uncertain support explicitly. Schema permissiveness proves little.
3. For edits, resolve missing endpoint, transport, model IDs, quality,
   latency, budget, capabilities, history, token limits, header/environment
   variable names and entrypoint choices from evidence or brief questions.
   Explain unsupported choices and gateway gaps. Never silently substitute
   models or drop features.
4. Map `low`, `high`, `max` separately from aliases and native reasoning.
   Public `none` is retired. Native values depend on provider and model.
   Preserve caller overrides. Only Decision profiles include a classifier.
   Check efficient and capable stage targets separately from aliases.
   Edit the owning fragment, preserve formatting, comments and unrelated
   policy, resolve references and diff every affected render.
5. For authorized [live checks](references/live-validation.md) require an
   explicit route and bounded endpoints. Execute the selected matrix.
   If blocked, prepare commands and request only missing choices or access.
   Trace shared changes through Agent, gateway and serving consumers.
   Preserve LAN paths. Check bounded read-only `daedalus` gateway logs
   with pinned context when relevant. Keep raw logs private.

Report coverage by file, client, target and route. Separate provider evidence,
gateway support, synthetic tests and live observations. Include severity,
location, spec pointer or dated URL, gateway source, impact, minimal fix,
diff, checks and gaps. Save reports as local Markdown.
