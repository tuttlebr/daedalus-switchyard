"""Shared routing contract for every discovered provider configuration."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

from scripts.check_capabilities import routing_targets
from scripts.list_api_key_envs import api_key_environment_names
from scripts.render_routes import dumps, load_config

ROOT = Path(__file__).resolve().parents[1]
CATEGORIES = {"low", "high", "max"}


def providers():
    paths = sorted(ROOT.glob("routes_*.toml"))
    if not paths:
        raise AssertionError("No provider route configurations discovered")
    return [(path.name, load_config(path)) for path in paths]


class ProviderRoutesTest(unittest.TestCase):
    def test_blended_keeps_routine_work_local_and_resolves_hosted_credentials(self):
        path = ROOT / "routes_blended.toml"
        blended = load_config(path)
        clients = blended["llm_clients"]
        keys = api_key_environment_names(path)
        self.assertNotIn("api_key_env", clients["local"])
        stage = blended["routes"]["stage"]
        self.assertEqual(stage["type"], "stage_router")
        self.assertNotIn("classifier", stage)
        self.assertNotIn("default_target", stage)
        self.assertEqual(stage["picker"], "efficient_first")
        self.assertEqual(stage["confidence_threshold"], 0.5)
        self.assertEqual(stage["recent_turn_window"], 3)
        self.assertEqual(stage["capable_hold_turns"], 0)
        self.assertEqual((stage["efficient_target"], stage["capable_target"]), ("low", "high"))
        self.assertEqual(routing_targets(stage), {"low", "high"})
        self.assertEqual(clients["local"]["format"], "openai_responses")
        local_tiers = []
        for level in ("low", "high"):
            target = blended["targets"][level]
            self.assertEqual(target["llm_client"], "local")
            effort = target["extra_body"]["chat_template_kwargs"]["reasoning_effort"]
            local_tiers.append((target["model"], effort))
        # Stage can escalate by changing the model or its native effort.
        self.assertIn(local_tiers, [
            [("inkling-codex", "high"), ("thinkingmachines/Inkling-2-Mini", "high")],
            [("inkling-codex", "medium"), ("inkling-codex", "high")],
        ])
        hosted = blended["targets"]["max"]["llm_client"]
        self.assertNotEqual(hosted, "local")
        provider = load_config(ROOT / f"routes_{hosted}.toml")["llm_clients"][hosted]
        for field in ("base_url", "format", "api_key_env"):
            self.assertEqual(clients[hosted][field], provider[field])
        self.assertEqual(keys, [provider["api_key_env"]])

    def test_all_aliases_choices_fallbacks_and_clients_resolve(self):
        for name, config in providers():
            with self.subTest(provider=name):
                targets = config["targets"]
                self.assertEqual(set(targets), CATEGORIES)
                routes = {r["id"]: r for r in config["routes"].values()}
                self.assertEqual(len(routes), len(config["routes"]))
                self.assertEqual(set(routes), {"daedalus"} | {"daedalus/" + t for t in CATEGORIES})
                for level, target in targets.items():
                    self.assertEqual(target["id"], level)
                    self.assertIn(target["llm_client"], config["llm_clients"])
                    self.assertTrue(target["model"])
                    alias = routes["daedalus/" + level]
                    self.assertEqual(alias["type"], "passthrough")
                    self.assertEqual(alias["target"], level)
                    self.assertNotIn("classifier", alias)
                route = routes["daedalus"]
                if name == "routes_blended.toml":
                    self.assertEqual(route["type"], "stage_router")
                    continue
                self.assertEqual(route["type"], "decision_api")
                self.assertEqual(route["default_target"], "high")
                classifier = route["classifier"]
                self.assertEqual(classifier["classify_trigger"], "user_turn")
                if classifier["base_url"] == "https://inference.baseten.co/v1":
                    self.assertEqual(classifier["model"], "decision-models/baseten-bison-latest")
                    self.assertEqual(classifier["baseten"]["response_model"], "decision-models/baseten-bison-31b-latest")
                    self.assertEqual(classifier["max_input_tokens"], 131072)
                    self.assertEqual(classifier["api_key_env"], "BASETEN_API_KEY")
                else:
                    self.assertEqual(classifier["base_url"], "http://decision-api.daedalus.svc.cluster.local:30000/v1")
                    self.assertEqual(classifier["model"], "nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4")
                    self.assertNotIn("baseten", classifier)
                    self.assertEqual(classifier["max_input_tokens"], "auto")
                self.assertIs(classifier["truncate_input"], True)
                self.assertEqual(set(classifier["choices"]), CATEGORIES)
                for level, choice in classifier["choices"].items():
                    self.assertEqual(choice["target"], level)
                    self.assertTrue(0 <= choice["min_probability"] <= 1)

    def test_groundhog_fragment_selects_the_local_model_without_credentials(self):
        classifier = load_config(ROOT / "config/decision/groundhog.toml")["routes"]["stage"]["classifier"]
        self.assertEqual(classifier["base_url"], "http://decision-api.daedalus.svc.cluster.local:30000/v1")
        self.assertEqual(classifier["model"], "baselabs/groundhog-1")
        self.assertIs(classifier["truncate_input"], False)
        self.assertNotIn("baseten", classifier)
        self.assertNotIn("api_key_env", classifier)

    def test_classifier_prose_names_only_available_categories_and_fallback(self):
        import re

        for name, config in providers():
            with self.subTest(provider=name):
                route = config["routes"]["stage"]
                if route["type"] == "stage_router":
                    self.assertNotIn("classifier", route)
                    continue
                classifier = route["classifier"]
                text = classifier["instructions"] + " ".join(c["criteria"] for c in classifier["choices"].values())
                self.assertIsNone(re.search(r"\b(instant|medium|xhigh)\b", text, re.I))
                self.assertIn("= " + route["default_target"], classifier["uncertain_criteria"])
                for target in config["targets"].values():
                    self.assertNotIn(target["model"], text)

    def test_payload_defaults_require_streaming(self):
        # Every shipped target opts into the required-streaming transport policy.
        for name, config in providers():
            for key, target in config["targets"].items():
                with self.subTest(provider=name, target=key):
                    self.assertIs(target.get("extra_body", {}).get("stream"), True)
                    if config["llm_clients"][target["llm_client"]]["format"] == "openai_chat":
                        self.assertNotIn("truncation", target.get("extra_body", {}))

    def test_optional_classifier_credential_is_discovered_for_every_classifier(self):
        spec = importlib.util.spec_from_file_location("key_envs", ROOT / "scripts/list_api_key_envs.py")
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        for name, config in providers():
            if "classifier" not in config["routes"]["stage"]:
                continue
            with self.subTest(provider=name), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "routes.toml"
                classifier = config["routes"]["stage"]["classifier"]
                classifier["api_key_env"] = "DECISION_API_KEY"
                path.write_text(dumps(config))
                self.assertEqual(helper.api_key_environment_names(path), sorted({"DECISION_API_KEY"} | {
                    client["api_key_env"] for client in config["llm_clients"].values() if "api_key_env" in client
                }))
                classifier["api_key_env"] = "invalid-key"
                path.write_text(dumps(config))
                with self.assertRaises(ValueError):
                    helper.api_key_environment_names(path)


if __name__ == "__main__":
    unittest.main()
