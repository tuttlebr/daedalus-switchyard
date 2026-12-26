# syntax=docker/dockerfile:1.7

ARG RUST_VERSION=1.96.1
FROM rust:${RUST_VERSION}-bookworm AS builder

ARG SWITCHYARD_REPOSITORY=https://github.com/NVIDIA-NeMo/Switchyard.git
ARG SWITCHYARD_COMMIT=336196f6fbfc97ddc71c1700f6092e564e9f23c2

WORKDIR /opt/switchyard
RUN git init . \
    && git remote add origin "${SWITCHYARD_REPOSITORY}" \
    && git fetch --depth 1 origin "${SWITCHYARD_COMMIT}" \
    && test "$(git rev-parse FETCH_HEAD)" = "${SWITCHYARD_COMMIT}" \
    && git checkout --detach FETCH_HEAD

COPY patches/target-model-aliases.patch patches/fireworks-chat-reasoning.patch patches/composite-capable-fallback.patch patches/decision-api-classifier.patch /tmp/
RUN git apply --check /tmp/target-model-aliases.patch \
    && git apply /tmp/target-model-aliases.patch \
    && git apply --check /tmp/fireworks-chat-reasoning.patch \
    && git apply /tmp/fireworks-chat-reasoning.patch \
    && git apply --check /tmp/composite-capable-fallback.patch \
    && git apply /tmp/composite-capable-fallback.patch \
    && git apply --check /tmp/decision-api-classifier.patch \
    && git apply /tmp/decision-api-classifier.patch \
    && cargo build --locked --release -p switchyard-server

COPY patches/structural-credential-redaction.patch /tmp/
RUN git apply --check /tmp/structural-credential-redaction.patch \
    && git apply /tmp/structural-credential-redaction.patch \
    && cargo test --locked --release -p switchyard-runner provider_key_redactor --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/fireworks-tool-schema.patch /tmp/
RUN git apply --check /tmp/fireworks-tool-schema.patch \
    && git apply /tmp/fireworks-tool-schema.patch \
    && cargo test --locked --release -p switchyard-llm-client fireworks_ --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/decision-api-sglang-metadata.patch /tmp/
RUN git apply --check /tmp/decision-api-sglang-metadata.patch \
    && git apply /tmp/decision-api-sglang-metadata.patch \
    && cargo test --locked --release -p switchyard-runner decision_api --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/decision-api-model-discovery.patch /tmp/
RUN git apply --check /tmp/decision-api-model-discovery.patch \
    && git apply /tmp/decision-api-model-discovery.patch \
    && cargo test --locked --release -p switchyard-runner decision_api --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/decision-api-standalone.patch /tmp/
RUN git apply --check /tmp/decision-api-standalone.patch \
    && git apply /tmp/decision-api-standalone.patch \
    && cargo test --locked --release -p switchyard-runner decision_api --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/decision-api-input-budget.patch /tmp/
RUN git apply --check /tmp/decision-api-input-budget.patch \
    && git apply /tmp/decision-api-input-budget.patch \
    && cargo test --locked --release -p switchyard-runner decision_api --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/responses-native-snapshots.patch /tmp/
RUN git apply --check /tmp/responses-native-snapshots.patch \
    && git apply /tmp/responses-native-snapshots.patch \
    && cargo test --locked --release -p switchyard-translation -p switchyard-protocol -p switchyard-libsy --lib --tests \
    && cargo build --locked --release -p switchyard-server

COPY patches/required-streaming.patch /tmp/
RUN git apply --check /tmp/required-streaming.patch \
    && git apply /tmp/required-streaming.patch \
    && cargo build --locked --release -p switchyard-server

COPY patches/stream-terminal-events.patch /tmp/
RUN git apply --check /tmp/stream-terminal-events.patch \
    && git apply /tmp/stream-terminal-events.patch \
    && cargo test --locked --release -p switchyard-translation --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/task-scoped-decisions.patch /tmp/
RUN git apply --check /tmp/task-scoped-decisions.patch \
    && git apply /tmp/task-scoped-decisions.patch \
    && cargo test --locked --release -p switchyard-runner decision_api --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/reasoning-history.patch /tmp/
RUN git apply --check /tmp/reasoning-history.patch \
    && git apply /tmp/reasoning-history.patch \
    && cargo test --locked --release -p switchyard-llm-client --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/decision-api-baseten.patch /tmp/
RUN git apply --check /tmp/decision-api-baseten.patch \
    && git apply /tmp/decision-api-baseten.patch \
    && cargo test --locked --release -p switchyard-runner decision_api --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/serving-context-window.patch /tmp/
RUN git apply --check /tmp/serving-context-window.patch \
    && git apply /tmp/serving-context-window.patch \
    && cargo build --locked --release -p switchyard-server

COPY patches/hybrid-key-exchange.patch /tmp/
RUN git apply --check /tmp/hybrid-key-exchange.patch \
    && git apply /tmp/hybrid-key-exchange.patch \
    && cargo test --locked --release -p switchyard-server provider_clients_offer_a_hybrid_key_share_first --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/fireworks-responses-tool-schema.patch /tmp/
RUN git apply --check /tmp/fireworks-responses-tool-schema.patch \
    && git apply /tmp/fireworks-responses-tool-schema.patch \
    && cargo test --locked --release -p switchyard-llm-client fireworks_ --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/decision-api-nemotron.patch /tmp/
RUN git apply --check /tmp/decision-api-nemotron.patch \
    && git apply /tmp/decision-api-nemotron.patch \
    && cargo test --locked --release -p switchyard-runner decision_api --lib \
    && cargo build --locked --release -p switchyard-server

COPY patches/model-not-found-fallback.patch /tmp/
RUN git apply --check /tmp/model-not-found-fallback.patch \
    && git apply /tmp/model-not-found-fallback.patch \
    && cargo test --locked --release -p switchyard-llm-client --lib fallback \
    && cargo build --locked --release -p switchyard-server

FROM debian:bookworm-slim

ARG SWITCHYARD_COMMIT=336196f6fbfc97ddc71c1700f6092e564e9f23c2

LABEL org.opencontainers.image.title="NVIDIA-NeMo Switchyard server" \
      org.opencontainers.image.description="Helm-deployable Switchyard v0.3.0 routing proxy" \
      org.opencontainers.image.source="https://github.com/NVIDIA-NeMo/Switchyard" \
      org.opencontainers.image.version="0.3.0" \
      org.opencontainers.image.revision="${SWITCHYARD_COMMIT}" \
      me.daedalus.switchyard.patches="target-model-aliases-v2,fireworks-chat-reasoning-v1,composite-capable-fallback-v1,decision-api-classifier-v2,structural-credential-redaction-v1,fireworks-tool-schema-v3,decision-api-sglang-metadata-v1,decision-api-model-discovery-v1,decision-api-standalone-v1,decision-api-input-budget-v1,responses-native-snapshots-v1,required-streaming-v1,stream-terminal-events-v1,task-scoped-decisions-v1,reasoning-history-v1,decision-api-baseten-v1,serving-context-window-v1,hybrid-key-exchange-v1,fireworks-responses-tool-schema-v1,decision-api-nemotron-v1,model-not-found-fallback-v1" \
      org.opencontainers.image.licenses="Apache-2.0"

RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/switchyard/target/release/switchyard-server /usr/local/bin/switchyard-server

ENV HOME=/tmp

USER 1000:1000
EXPOSE 4000
STOPSIGNAL SIGTERM

ENTRYPOINT ["switchyard-server"]
