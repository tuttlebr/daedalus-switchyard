"""Required streaming and mid-stream failure framing for every provider file.

Callers reach each target through Chat or Responses, whatever the provider's
own wire format. The gateway must answer in the mode the caller asked for and
report an upstream connection lost mid-stream as a terminal transport error.

SWITCHYARD_TEST_BINARY=/path/to/switchyard-server \
  python3 -m unittest discover -s tests -p test_stream_contract.py -v
"""

import json
import os
import re
import socket
import subprocess
import tempfile
import threading
import time
import tomllib
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from scripts.list_api_key_envs import api_key_environment_names
from scripts.render_routes import compose_source, dumps

ROOT = Path(__file__).resolve().parents[1]
BINARY = os.environ.get("SWITCHYARD_TEST_BINARY")
USAGE = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}


def sse(events, named=False):
    return "".join(
        (f'event: {event["type"]}\n' if named else "") + f"data: {json.dumps(event)}\n\n"
        for event in events
    )


def chat_reply(body):
    message = {"role": "assistant", "content": "OK"}
    envelope = {"id": "chatcmpl-fixture", "created": 1, "model": body["model"]}
    if not body.get("stream"):
        return "application/json", json.dumps({
            **envelope, "object": "chat.completion", "usage": USAGE,
            "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
        })
    envelope["object"] = "chat.completion.chunk"
    return "text/event-stream", sse([
        {**envelope, "choices": [{"index": 0, "delta": message, "finish_reason": None}]},
        {**envelope, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
         "usage": USAGE},
    ]) + "data: [DONE]\n\n"


def responses_reply(body):
    item = {"id": "msg_fixture", "type": "message", "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": "OK", "annotations": []}]}
    response = {"id": f"resp_{uuid4().hex}", "object": "response", "created_at": 1,
                "status": "completed", "model": body["model"], "output": [item],
                "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}}
    if not body.get("stream"):
        return "application/json", json.dumps(response)
    events = [
        {"type": "response.created",
         "response": {**response, "status": "in_progress", "output": []}},
        {"type": "response.output_item.added", "output_index": 0,
         "item": {**item, "status": "in_progress", "content": []}},
        {"type": "response.output_text.delta", "item_id": "msg_fixture",
         "output_index": 0, "content_index": 0, "delta": "OK"},
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": response},
    ]
    for sequence, event in enumerate(events):
        event["sequence_number"] = sequence
    return "text/event-stream", sse(events, named=True)


@unittest.skipUnless(BINARY, "set SWITCHYARD_TEST_BINARY to the built binary")
class StreamContractTest(unittest.TestCase):
    @contextmanager
    def gateway(self, path, *, chat_provider=False):
        state = {"captured": [], "abort": False, "failures": {}}
        config = tomllib.loads(compose_source(path))
        classifier = config["routes"]["stage"].get("classifier", {})
        choices = list(classifier.get("choices", {}))

        class Upstream(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path.endswith("/systemone"):
                    choice = state.get("choice", "low")
                    scores = state.get("scores") or {
                        name: float(name == choice) for name in (*choices, "uncertain")
                    }
                    content_type, raw = "application/json", json.dumps({
                        "model": classifier.get("baseten", {}).get("response_model", body["model"]),
                        "answers": {"effort": {
                            "type": "choice", "choice": choice, "confidence": scores[choice],
                            "probabilities": scores,
                        }},
                        "usage": {"input_tokens": 1, "output_tokens": int("baseten" in classifier)},
                    })
                else:
                    state["captured"].append((self.path, body))
                    if status := state["failures"].get(body["model"]):
                        self.send_error(status)
                        return
                    reply = chat_reply if self.path.endswith("/chat/completions") else responses_reply
                    if "chat_frames" in state:
                        content_type = "text/event-stream"
                        raw = sse(state["chat_frames"]) + "data: [DONE]\n\n"
                    else:
                        content_type, raw = reply(body)
                    if state["abort"]:
                        # One complete event, then drop the connection without
                        # the terminating chunk.
                        first = raw.split("\n\n")[0].encode() + b"\n\n"
                        self.send_response(200)
                        self.send_header("Content-Type", "text/event-stream")
                        self.send_header("Transfer-Encoding", "chunked")
                        self.end_headers()
                        self.wfile.write(b"%x\r\n%s\r\n" % (len(first), first))
                        self.wfile.flush()
                        time.sleep(0.05)
                        self.connection.shutdown(socket.SHUT_RDWR)
                        self.close_connection = True
                        return
                raw = raw.encode()
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        thread = threading.Thread(target=upstream.serve_forever, daemon=True)
        thread.start()
        process = None
        try:
            base = f"http://127.0.0.1:{upstream.server_port}/v1"
            source = compose_source(path)
            if chat_provider:
                source = source.replace('format = "openai_responses"', 'format = "openai_chat"')
            environment = {"PATH": os.environ.get("PATH", "")}
            environment.update(dict.fromkeys(api_key_environment_names(path), "synthetic-key"))
            for client in config["llm_clients"].values():
                if client["base_url"] == "https://api.openai.com/v1":
                    # The synthetic provider runs on loopback instead of the native host.
                    source = source.replace("[llm_clients.openai]", "[llm_clients.openai]\nrequires_reasoning_replay = true")
                source = source.replace(client["base_url"], base)
            if classifier:
                source = source.replace(classifier["base_url"], base)
            # Affinity placeholders and judge discovery are not under test.
            source = re.sub(r"(?m)^extra_headers = .*\n", "", source)
            source = source.replace('model = "auto"', 'model = "fixture-judge"')
            source = source.replace('max_input_tokens = "auto"', "max_input_tokens = 16384")
            source = source.replace("truncate_input = true", "truncate_input = false")
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            with tempfile.TemporaryDirectory() as directory:
                routes = Path(directory) / "routes.toml"
                routes.write_text(source)
                with open(Path(directory) / "gateway.log", "w+") as log:
                    process = subprocess.Popen(
                        [BINARY, "--config", str(routes), "--host", "127.0.0.1",
                         "--port", str(port)], env=environment,
                        stdout=log, stderr=subprocess.STDOUT,
                    )
                    url = f"http://127.0.0.1:{port}"
                    opener = build_opener(ProxyHandler({}))
                    for _ in range(200):
                        try:
                            opener.open(url + "/health", timeout=0.2).close()
                            break
                        except OSError:
                            if process.poll() is not None:
                                log.seek(0)
                                self.fail(log.read())
                            time.sleep(0.05)
                    else:
                        self.fail("Gateway did not become ready")

                    def call(model, inbound, stream, *, headers=None, **fields):
                        payload = {"model": model}
                        if stream is not None:
                            payload["stream"] = stream
                        if inbound == "chat":
                            payload["messages"] = [{"role": "user", "content": "Reply OK."}]
                            endpoint = "/v1/chat/completions"
                        else:
                            payload["input"] = [{"role": "user", "content": "Reply OK."}]
                            endpoint = "/v1/responses"
                        payload.update(fields)
                        state["captured"].clear()
                        request = Request(
                            url + endpoint, data=json.dumps(payload).encode(),
                            headers={"Content-Type": "application/json", **(headers or {})},
                        )
                        with opener.open(request, timeout=10) as response:
                            state["target"] = response.headers.get("x-model-router-selected-model")
                            return (response.headers.get("Content-Type", ""),
                                    response.read().decode())

                    yield call, state, config
        finally:
            if process is not None:
                process.terminate()
                process.wait(timeout=8)
            upstream.shutdown()
            upstream.server_close()
            thread.join(timeout=5)

    def test_blended_escalates_after_repeated_timeouts_and_releases_the_session(self):
        with self.gateway(ROOT / "routes_blended.toml") as (call, state, config):
            headers = {"x-switchyard-session-id": "one-conversation"}

            def check(history, expected, model="daedalus"):
                _, raw = call(model, "responses", True, headers=headers, input=history)
                self.assertIn("response.completed", raw)
                self.assertEqual(state["target"], expected)
                [(endpoint, body)] = state["captured"]
                target = config["targets"][expected]
                self.assertEqual(body["model"], target["model"])
                client = config["llm_clients"][target["llm_client"]]
                self.assertEqual(endpoint, {
                    "openai_chat": "/v1/chat/completions",
                    "openai_responses": "/v1/responses",
                }[client["format"]])
                self.assertIs(body["stream"], True)
                # A hosted target may intentionally leave effort to the provider.
                for field in ("chat_template_kwargs", "reasoning_effort", "reasoning", "provider"):
                    if field in target["extra_body"]:
                        self.assertEqual(body[field], target["extra_body"][field])
                    else:
                        self.assertNotIn(field, body)

            fresh = [{"role": "user", "content": "Check the two results."}]
            for timeout in (False, True):
                history = fresh.copy()
                check(history, "low")
                for i in range(2):
                    history.extend([
                        {"type": "function_call", "name": "llm_sandbox_tool", "call_id": str(i),
                         "arguments": json.dumps({"operation": "execute", "argv": ["printf", str(i)]})},
                        {"type": "function_call_output", "call_id": str(i),
                         "output": ("Exit code: 124\nTimed out: True\nTruncated: False"
                                    if timeout else "Exit code: 0\nWithin time limit: True\nTruncated: False")},
                    ])
                    check(history, "high" if timeout and i == 1 else "low")
            check(fresh, "low")
            # A continuation from an older Decision deployment can carry max.
            headers.update({"x-switchyard-task-id": "legacy", "x-switchyard-previous-target": "max"})
            check(fresh, "low")
            check(history, "high")
            for level in ("low", "high", "max"):
                check(history, level, "daedalus/" + level)

    def test_blended_background_chat_retries_only_the_pinned_low_target(self):
        with self.gateway(ROOT / "routes_blended.toml") as (call, state, config):
            target = config["targets"]["low"]
            # Hindsight requests text transport and validates the JSON itself.
            fields = {
                "response_format": {"type": "text"},
                "reasoning_effort": "low",
                "stream_options": {"include_usage": True},
            }
            state["failures"][target["model"]] = 503
            with self.assertRaises(HTTPError) as error:
                call("daedalus/low", "chat", True, **fields)
            self.assertGreaterEqual(error.exception.code, 500)
            self.assertEqual(len(state["captured"]), 3)
            for path, sent in state["captured"]:
                self.assertEqual(path, "/v1/responses")
                self.assertEqual(sent["model"], target["model"])
                self.assertEqual(sent["chat_template_kwargs"], target["extra_body"]["chat_template_kwargs"])
                self.assertEqual(sent["text"]["format"], fields["response_format"])
                self.assertEqual(sent["reasoning"]["effort"], fields["reasoning_effort"])
                self.assertIs(sent["stream"], True)
            state["failures"].clear()
            _, reply = call("daedalus/low", "chat", True, **fields)
            self.assertEqual(state["target"], "low")
            self.assertEqual(len(state["captured"]), 1)
            self.assertIn("OK", reply)
            self.assertIn("[DONE]", reply)

    def test_provider_defaults_reach_the_selected_model(self):
        models = {
            "local": ("inkling-codex", "thinkingmachines/Inkling-2-Mini", "thinkingmachines/Inkling-2-Mini"),
            "fireworks": ("accounts/fireworks/models/inkling-2-mini",
                          "accounts/fireworks/models/inkling-2-small",
                          "accounts/fireworks/models/muse-spark-open"),
            "openrouter": ("meta/muse-glimmer-1.5:nitro",
                           "mistralai/mistral-5-nano:nitro",
                           "mistralai/mistral-5-flash:nitro"),
        }
        for provider, targets in models.items():
            with self.gateway(ROOT / f"routes_{provider}.toml") as (call, state, _):
                for level, model in zip(("low", "high", "max"), targets):
                    with self.subTest(provider=provider, level=level):
                        call(f"daedalus/{level}", "responses", True)
                        self.assertEqual(state["target"], level)
                        [(endpoint, body)] = state["captured"]
                        self.assertEqual(body["model"], model)
                        if provider == "local":
                            self.assertEqual(endpoint, "/v1/chat/completions")
                            effort = "max" if level == "max" else "high"
                            self.assertEqual(body["chat_template_kwargs"]["reasoning_effort"], effort)
                        elif provider == "fireworks":
                            self.assertEqual(endpoint, "/v1/responses")
                            self.assertEqual(body["reasoning"]["effort"], "high")
                            self.assertEqual(body["reasoning_history"], "interleaved")
                            self.assertNotIn("service_tier", body)
                        else:
                            self.assertEqual(endpoint, "/v1/responses")
                            owner = "deepinfra/fp4" if level == "low" else "mistral/eu"
                            self.assertEqual(body["provider"], {"only": [owner], "allow_fallbacks": False})
                            reasoning = {"effort": "medium"} if level == "low" else {"enabled": True}
                            self.assertEqual(body["reasoning"], reasoning)

    def test_shared_policy_accepts_a_winning_max_at_half_and_falls_back_below(self):
        with self.gateway(ROOT / "routes_local.toml") as (call, state, _):
            state["choice"] = "max"
            for score, expected in ((0.546, "max"), (0.50, "max"), (0.49, "high")):
                with self.subTest(score=score):
                    state["scores"] = {
                        "max": score, "high": 0.9 - score, "low": 0.08,
                        "uncertain": 0.02,
                    }
                    call("daedalus", "responses", True)
                    self.assertEqual(state["target"], expected)

    def test_every_route_requires_streaming_for_true_false_and_omitted(self):
        exercised = 0
        for path in sorted(ROOT.glob("routes_*.toml")):
            with self.gateway(path) as (call, state, config):
                for route in config["routes"].values():
                    for inbound in ("chat", "responses"):
                        # The configured policy overrides even explicit false.
                        for stream in (False, None, True):
                            with self.subTest(provider=path.name, route=route["id"],
                                              inbound=inbound, stream=stream):
                                content_type, raw = call(route["id"], inbound, stream)
                                _endpoint, sent = state["captured"][-1]
                                self.assertIs(sent.get("stream"), True)
                                self.assertTrue(content_type.startswith("text/event-stream"))
                                self.assertIn("data: ", raw)
                                self.assertIn("OK", raw)
                                exercised += 1
        self.assertGreater(exercised, 0, "No provider routes discovered")

    def test_history_replay_depends_on_destination_and_tool_calls(self):
        user = {"role": "user", "content": "Keep the visible words <think>example</think>."}
        followup = {"role": "user", "content": "Read the marker."}
        args = '{"reasoning":"tool argument"}'
        receipt = '{"reasoning_content":"tool result"}'
        trace = {"type": "reasoning", "id": "rs_fixture", "summary": [],
                 "encrypted_content": "private-ciphertext"}
        histories = {
            "responses": {"input": [
                user,
                {"type": "reasoning", "summary": [{"type": "summary_text", "text": "old-trace"}]},
                {"role": "assistant", "content": "Visible answer."},
                followup, trace,
                {"type": "function_call", "name": "lookup", "arguments": args, "call_id": "call_fixture"},
                {"type": "function_call_output", "output": receipt, "call_id": "call_fixture"},
            ]},
            "chat": {"messages": [
                user, {"role": "assistant", "content": "Visible answer.", "reasoning_content": "old-trace"},
                followup,
                {"role": "assistant", "content": None, "reasoning": "tool-trace",
                 "tool_calls": [{"type": "function", "id": "call_fixture",
                                 "function": {"name": "lookup", "arguments": args}}]},
                {"role": "tool", "tool_call_id": "call_fixture", "content": receipt},
            ]},
        }
        for source, target in (("local", "low"), ("together", "high"), ("fireworks", "low"),
                               ("fireworks", "high"), ("openai", "low")):
            with self.gateway(ROOT / f"routes_{source}.toml") as (call, state, config):
                expected = config["targets"][target]["extra_body"]
                for inbound, fields in histories.items():
                    with self.subTest(source=source, target=target, inbound=inbound):
                        _, response = call(f"daedalus/{target}", inbound, True, **fields)
                        self.assertIn("OK", response)
                        [(endpoint, body)] = state["captured"]
                        sent = json.dumps(body)
                        self.assertNotIn("old-trace", sent)
                        self.assertIn(user["content"], sent)
                        self.assertIn("Visible answer.", sent)
                        if source in ("local", "together"):
                            self.assertEqual(endpoint, "/v1/chat/completions")
                            if source == "local":
                                self.assertEqual(body["chat_template_kwargs"], expected["chat_template_kwargs"])
                            else:
                                self.assertEqual(body["reasoning_effort"], expected["reasoning_effort"])
                                self.assertNotIn("reasoning", body)
                            assistant, result = body["messages"][-2:]
                            self.assertEqual(assistant["tool_calls"][0]["id"], "call_fixture")
                            self.assertEqual(json.loads(assistant["tool_calls"][0]["function"]["arguments"]), json.loads(args))
                            self.assertEqual((result["tool_call_id"], result["content"]), ("call_fixture", receipt))
                        else:
                            self.assertEqual(endpoint, "/v1/responses")
                            self.assertEqual(body["reasoning"], expected["reasoning"])
                            function, result = body["input"][-2:]
                            self.assertEqual((function["call_id"], json.loads(function["arguments"])), ("call_fixture", json.loads(args)))
                            self.assertEqual((result["call_id"], result["output"]), ("call_fixture", receipt))
                        if source == "fireworks":
                            self.assertEqual(body["reasoning_history"], expected["reasoning_history"])
                        if source == "openai":
                            if inbound == "responses":
                                self.assertIn(trace, body["input"])
                            else:
                                self.assertIn("tool-trace", sent)
                        else:
                            self.assertNotIn("private-ciphertext", sent)
                            self.assertNotIn("tool-trace", sent)

    def test_together_chat_preserves_explicit_effort_from_both_apis(self):
        with self.gateway(ROOT / "routes_together.toml") as (call, state, config):
            target = config["targets"]["max"]
            override = "low" if target["extra_body"]["reasoning_effort"] != "low" else "high"
            for inbound, fields in (("chat", {"reasoning_effort": override}),
                                    ("responses", {"reasoning": {"effort": override}})):
                with self.subTest(inbound=inbound):
                    _, raw = call("daedalus/max", inbound, False, **fields)
                    self.assertIn("OK", raw)
                    [(endpoint, body)] = state["captured"]
                    self.assertEqual(endpoint, "/v1/chat/completions")
                    self.assertEqual(body["model"], target["model"])
                    self.assertEqual(body["reasoning_effort"], override)
                    self.assertNotIn("reasoning", body)
                    self.assertIs(body["stream"], True)

    def test_fireworks_responses_types_function_schemas_after_routing(self):
        presence = {"not": {"type": "null"}, "minLength": 1, "pattern": r"\S",
                    "minItems": 1, "minProperties": 1}
        # Match the Agent's single-query or batch-query tool contract.
        parameters = {
            "type": "object",
            "properties": {
                "key": {"type": "string"},
                "keys": {"anyOf": [{"type": "array", "items": {"type": "string"}},
                                   {"type": "null"}]},
            },
            "oneOf": [
                {"required": ["key"], "properties": {"key": presence, "keys": False}},
                {"required": ["keys"], "properties": {"keys": presence, "key": False}},
            ],
            "additionalProperties": False,
        }
        definition = {"name": "lookup", "parameters": parameters, "strict": False}
        expected = json.loads(json.dumps(parameters))
        non_null = ["string", "number", "boolean", "object", "array"]
        for branch, key in zip(expected["oneOf"], ("key", "keys")):
            branch["properties"][key]["type"] = non_null
        for provider in ("fireworks", "openai"):
            with self.gateway(ROOT / f"routes_{provider}.toml") as (call, state, config):
                state["choice"] = "high"
                for model in ("daedalus", "daedalus/high"):
                    for inbound in ("responses", "chat"):
                        with self.subTest(provider=provider, model=model, inbound=inbound):
                            tool = {"type": "function"}
                            if inbound == "responses":
                                tool.update(definition)
                            else:
                                tool["function"] = definition
                            _, raw = call(model, inbound, True, tools=[tool], tool_choice="auto")
                            self.assertIn("response.completed" if inbound == "responses" else "[DONE]", raw)
                            [(endpoint, body)] = state["captured"]
                            self.assertEqual(endpoint, "/v1/responses")
                            self.assertEqual(body["model"], config["targets"]["high"]["model"])
                            self.assertEqual(body["reasoning"], config["targets"]["high"]["extra_body"]["reasoning"])
                            [sent] = body["tools"]
                            self.assertEqual(sent["name"], "lookup")
                            self.assertEqual(sent["parameters"],
                                             expected if provider == "fireworks" else parameters)

    def test_blended_local_model_missing_before_stream(self):
        with self.gateway(ROOT / "routes_blended.toml") as (call, state, config):
            low, high = (config["targets"][key]["model"] for key in ("low", "high"))
            state["failures"] = {low: 404}
            for inbound in ("chat", "responses"):
                with self.subTest(inbound=inbound):
                    _, raw = call("daedalus", inbound, True)
                    self.assertIn("[DONE]" if inbound == "chat" else "response.completed", raw)
                    self.assertIn("OK", raw)
                    self.assertEqual(state["target"], "high")
                    self.assertEqual([b["model"] for _, b in state["captured"]], [low, high])
                    first, second = [b for _, b in state["captured"]]
                    self.assertEqual(first["input"], second["input"])
                    self.assertNotIn("chat_template_kwargs", second)
                    self.assertEqual(second["provider"], config["targets"]["high"]["extra_body"]["provider"])

            # An alias is a hard pin. Missing provider state must also stay local.
            for route, fields in (
                ("daedalus/low", {}),
                ("daedalus", {"previous_response_id": "resp_missing"}),
                ("daedalus", {"conversation": "conv_missing"}),
            ):
                with self.subTest(route=route, fields=fields):
                    with self.assertRaises(HTTPError) as error:
                        call(route, "responses", True, **fields)
                    self.assertEqual(error.exception.code, 404)
                    self.assertEqual([b["model"] for _, b in state["captured"]], [low])

            for status in (400, 401):
                state["failures"] = {low: status}
                with self.assertRaises(HTTPError) as error:
                    call("daedalus", "responses", True)
                self.assertEqual(error.exception.code, status)
                self.assertEqual([b["model"] for _, b in state["captured"]], [low])

            state["failures"] = {low: 404, high: 503}
            with self.assertRaises(HTTPError) as error:
                call("daedalus", "responses", True)
            self.assertEqual(error.exception.code, 503)
            self.assertEqual([b["model"] for _, b in state["captured"]], [low, high, high, high])

            state["failures"].clear()
            _, raw = call("daedalus", "responses", True)
            self.assertIn("response.completed", raw)
            self.assertEqual([b["model"] for _, b in state["captured"]], [low])

    def test_not_found_without_opt_in_is_terminal(self):
        config = tomllib.loads(compose_source(ROOT / "routes_blended.toml"))
        del config["llm_clients"]["local"]["fallback_on_not_found"]
        with tempfile.TemporaryDirectory() as directory:
            routes = Path(directory) / "routes.toml"
            routes.write_text(dumps(config))
            with self.gateway(routes) as (call, state, _):
                low = config["targets"]["low"]["model"]
                state["failures"][low] = 404
                with self.assertRaises(HTTPError) as error:
                    call("daedalus", "responses", True)
                self.assertEqual(error.exception.code, 404)
                self.assertEqual([b["model"] for _, b in state["captured"]], [low])

    def test_fallback_applies_its_own_replay_policy(self):
        config = tomllib.loads(compose_source(ROOT / "routes_blended.toml"))
        # The blended profile's provider inventory is operator-configurable.
        config["llm_clients"]["optional"] = {
            "format": "openai_responses", "base_url": "http://optional-provider.invalid/v1",
            "max_retries": 0,
        }
        config["llm_clients"]["strict"] = {
            "format": "openai_responses", "base_url": "http://strict-provider.invalid/v1",
            "requires_reasoning_replay": True,
        }
        config["targets"]["low"].update(model="optional-provider", llm_client="optional")
        config["targets"]["high"].update(model="strict-provider", llm_client="strict")
        reasoning = {"type": "reasoning", "id": "rs_call", "summary": [], "encrypted_content": "opaque"}
        with tempfile.TemporaryDirectory() as directory:
            routes = Path(directory) / "routes.toml"
            routes.write_text(dumps(config))
            with self.gateway(routes) as (call, state, _):
                state["failures"]["optional-provider"] = 503
                _, raw = call("daedalus", "responses", True, input=[
                    {"role": "user", "content": "Read the marker."}, reasoning,
                    {"type": "function_call", "name": "lookup", "call_id": "one", "arguments": "{}"},
                    {"type": "function_call_output", "call_id": "one", "output": "marker"},
                ])
                self.assertIn("response.completed", raw)
                first, fallback = [body for _, body in state["captured"]]
                self.assertEqual((first["model"], fallback["model"]), ("optional-provider", "strict-provider"))
                self.assertNotIn(reasoning, first["input"])
                self.assertEqual(fallback["input"][1], reasoning)
                self.assertEqual(first["input"][-2:], fallback["input"][-2:])

    def test_chat_tool_deltas_need_a_finish_for_their_own_choice(self):
        def frame(index, delta, finish=None):
            return {"id": "chatcmpl-fixture", "object": "chat.completion.chunk",
                    "model": "fixture", "choices": [
                        {"index": index, "delta": delta, "finish_reason": finish}]}

        function = {"name": "lookup", "arguments": "{}"}
        call_delta = frame(0, {"tool_calls": [{"index": 0, "id": "call_1", "function": function}]})
        usage = {"id": "chatcmpl-fixture", "model": "fixture", "choices": [], "usage": USAGE}
        cases = [
            ("provisional", [call_delta, usage], "error"),
            ("other choice finished", [call_delta, frame(1, {}, "stop")], "error"),
            ("legacy provisional", [frame(0, {"function_call": function})], "error"),
            ("valid tool", [call_delta, frame(0, {}, "tool_calls"), usage], "tool_calls"),
            ("compatible stop", [call_delta, frame(0, {}, "stop"), usage], "stop"),
            ("text and sentinel", [frame(0, {"content": "partial text"})], "stop"),
            ("length", [call_delta, frame(0, {}, "length"), usage], "length"),
            ("filter", [call_delta, frame(0, {}, "content_filter"), usage], "content_filter"),
        ]
        with self.gateway(ROOT / "routes_openai.toml", chat_provider=True) as (call, state, _):
            for case, frames, expected in cases:
                state["chat_frames"] = frames
                for api in ("chat", "responses"):
                    with self.subTest(case=case, api=api):
                        _, raw = call("daedalus/low", api, True)
                        self.assertEqual(len(state["captured"]), 1)
                        self.assertEqual(state["captured"][0][0], "/v1/chat/completions")
                        events = [json.loads(line[6:]) for line in raw.splitlines()
                                  if line.startswith("data: {")]
                        if expected == "error":
                            self.assertIn("terminal event", events[-1]["error"]["message"])
                            self.assertNotIn("data: [DONE]", raw)
                            self.assertNotIn("response.completed", raw)
                        elif api == "chat":
                            self.assertIn("data: [DONE]", raw)
                            finishes = [c["finish_reason"] for e in events for c in e["choices"]
                                        if c.get("finish_reason")]
                            self.assertEqual(finishes, [expected])
                        elif expected in ("content_filter", "length"):
                            self.assertEqual(events[-1]["type"], "response.incomplete")
                            response = events[-1]["response"]
                            reason = "max_output_tokens" if expected == "length" else expected
                            self.assertEqual(response["incomplete_details"]["reason"], reason)
                            self.assertEqual(response["output"][0]["status"], "incomplete")
                        else:
                            self.assertEqual(events[-1]["type"], "response.completed")

    def test_midstream_upstream_abort_is_a_terminal_transport_error(self):
        # Consumers retry on this exact envelope; other gateway failures keep
        # their own messages and must not be mistaken for a lost connection.
        for path in sorted(ROOT.glob("routes_*.toml")):
            with self.gateway(path) as (call, state, _config):
                state["abort"] = True
                for inbound in ("chat", "responses"):
                    with self.subTest(provider=path.name, inbound=inbound):
                        content_type, raw = call("daedalus", inbound, True)
                        self.assertTrue(content_type.startswith("text/event-stream"))
                        self.assertEqual(len(state["captured"]), 1)
                        frames = [frame for frame in raw.split("\n\n") if frame.strip()]
                        data = [line[6:] for line in frames[-1].splitlines()
                                if line.startswith("data: ")]
                        error = json.loads(data[-1])["error"]
                        self.assertEqual(error["type"], "SwitchyardError")
                        self.assertTrue(
                            error["message"].startswith("upstream transport error: "),
                            error["message"],
                        )
                        self.assertNotIn("[DONE]", raw)
                        self.assertNotIn("response.completed", raw)


if __name__ == "__main__":
    unittest.main()
