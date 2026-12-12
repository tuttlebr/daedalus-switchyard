# Contributing to Switchyard on Daedalus

I welcome documentation fixes, bug reports and focused patches.
Start with a small offline test of an alias or a clearer example of a
provider setting. This repository owns the gateway build, patches, decision
service, route files and chart. Agent tool execution has a separate owner.

Search [open and closed issues](https://github.com/tuttlebr/daedalus-switchyard/issues?q=is%3Aissue) before
starting. For a new dependency, large feature or incompatible change, describe
the use case in an issue first. Small fixes can go straight to a pull request.

## Run the offline suite

Use Python 3.11 or newer, Bash and Helm 3. From the repository root run

```bash
python3 -m unittest discover -s tests -v
```

Tests discover the shipped `routes_*.toml` profiles. Transport cases that
need a built server skip until you set `SWITCHYARD_TEST_BINARY`. The
[validation guide](README.md#validate-and-test) covers those tests, chart
checks and the separate live probes. `make test` sends real model requests.
Keep CI and examples free of live credentials.

Change the source fragments used by the selected profile. Check the rendered
routes and affected protocol with synthetic requests. Distinguish classification
levels from public aliases and provider reasoning values. When changing a patch,
check it against the [pinned upstream revision](Dockerfile). Select a profile
explicitly for probes or deployment and describe the impact on current clients.

## Working together

Follow the [code of conduct](CODE_OF_CONDUCT.md). [Get help](SUPPORT.md) or
[report a vulnerability privately](SECURITY.md#report-a-vulnerability).
I'm [Brandon Tuttle](https://github.com/tuttlebr), the maintainer. I make the
final call on scope, merges and releases. I review changes as time allows.
Explain tradeoffs on the issue or pull request so others can follow the
decision. If I decline a change, you're welcome to bring new evidence or a
smaller proposal.

Fork the repository or use a branch you can push to. Start from `main`,
follow the surrounding style and add a regression test for changed behavior.
Keep the diff focused. Update examples with the code and check
[accessibility](SUPPORT.md#accessibility) where relevant. Submit only work you
have the right to contribute under [Apache 2.0](LICENSE). Identify third-party
sources, versions and licenses, preserve notices and mark your modifications.

## Pull requests

Open a pull request against `main`. Link the issue, explain what a user will
notice and list the checks you ran, their results and any gaps. Call out
new dependencies, configuration and recovery steps. Check `git diff --check`
and review staged files for private data. Use synthetic examples. A source
change never requires access to the maintainer's deployment.
