# SPDX-License-Identifier: Apache-2.0
"""Tests for lights_out_adk.model (docs/adr/0040 §1, §2, §3), written from
the ADR, never from the implementation. Run by `ci/evals.sh` step (c):
`python3 -m unittest discover -s adapters/adk/lights_out_adk/tests -t
adapters/adk`.

The contract under test: the profile's MODEL_PROVIDER and MODEL pick the
model, the chosen provider's key alone is required, the thinking map is
adapters/adk/thinking.env, Gemini's level travels on ADK's planner,
Claude's and OpenAI's as LiteLLM's reasoning_effort with no planner, and
L0 never imports litellm.
"""
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from google.adk.models.google_llm import Gemini
from google.adk.planners.built_in_planner import BuiltInPlanner
from google.genai import types

from lights_out_adk import model, replay

REPO = Path(__file__).resolve().parents[4]
LEVELS = ("low", "medium", "high")
PROVIDERS = ("gemini", "anthropic", "openai")


def _env(**values):
    base = {
        "LIGHTS_OUT_ROOT": str(REPO),
        "AGENT_HARNESS": "gemini-cli",
        "MODEL_PROVIDER": "",
        "MODEL": "",
        "GEMINI_API_KEY": "",
        "ANTHROPIC_API_KEY": "",
        "OPENAI_API_KEY": "",
        "ZAI_API_KEY": "",
        "LOCAL_MODEL_URL": "",
        "LOCAL_MODEL_TOKEN": "",
        "ADK_RECORD": "",
    }
    base.update(values)
    return mock.patch.dict(os.environ, base)


class ThinkingMapTest(unittest.TestCase):
    def test_every_provider_and_level_maps_one_to_one_today(self):
        # docs/adr/0040 §2 and Verified: no level is rewritten on any provider.
        for provider in PROVIDERS:
            for level in LEVELS:
                self.assertEqual(model.thinking_map(provider, level), level, (provider, level))

    def test_a_missing_line_names_the_file_and_the_key(self):
        with self.assertRaises(model.ThinkingMapMissing) as ctx:
            model.thinking_map("anthropic", "xhigh")
        self.assertIn("thinking.env", str(ctx.exception))
        self.assertIn("ANTHROPIC_XHIGH", str(ctx.exception))

    def test_zai_maps_the_three_levels_onto_glms_three(self):
        # docs/adr/0092 §4: GLM-5.3 accepts low|high|max; medium is never sent.
        self.assertEqual([model.thinking_map("zai", level) for level in LEVELS], ["low", "high", "max"])


class ProviderFromEnvTest(unittest.TestCase):
    def test_a_provider_outside_the_three_is_refused(self):
        with _env(MODEL_PROVIDER="vertex", MODEL="x", GEMINI_API_KEY="k"):
            with self.assertRaises(model.BadProvider) as ctx:
                model.provider_from_env()
        self.assertIn("MODEL_PROVIDER", str(ctx.exception))

    def test_an_empty_provider_is_refused(self):
        with _env(MODEL="gemini-3.8-flash", GEMINI_API_KEY="k"):
            with self.assertRaises(model.BadProvider):
                model.provider_from_env()

    def test_an_empty_model_is_refused(self):
        with _env(MODEL_PROVIDER="gemini", GEMINI_API_KEY="k"):
            with self.assertRaises(model.NoModel) as ctx:
                model.provider_from_env()
        self.assertIn("MODEL", str(ctx.exception))

    def test_only_the_chosen_providers_key_is_required(self):
        with _env(MODEL_PROVIDER="anthropic", MODEL="claude-sonnet-5-5", GEMINI_API_KEY="k"):
            with self.assertRaises(model.NoKey) as ctx:
                model.provider_from_env()
        self.assertIn("ANTHROPIC_API_KEY", str(ctx.exception))
        with _env(MODEL_PROVIDER="anthropic", MODEL="claude-sonnet-5-5", ANTHROPIC_API_KEY="k"):
            self.assertEqual(model.provider_from_env(), ("anthropic", "claude-sonnet-5-5", "k"))

    def test_zai_needs_its_own_key(self):
        # docs/adr/0092 §1: ZAI_API_KEY, LiteLLM's name for it.
        with _env(MODEL_PROVIDER="zai", MODEL="glm-5.3", ANTHROPIC_API_KEY="k"):
            with self.assertRaises(model.NoKey) as ctx:
                model.provider_from_env()
        self.assertIn("ZAI_API_KEY", str(ctx.exception))
        with _env(MODEL_PROVIDER="zai", MODEL="glm-5.3", ZAI_API_KEY="k"):
            self.assertEqual(model.provider_from_env(), ("zai", "glm-5.3", "k"))

    def test_the_placeholder_key_is_refused(self):
        with _env(MODEL_PROVIDER="openai", MODEL="gpt-6.1-sol", OPENAI_API_KEY="replace-me"):
            with self.assertRaises(model.NoKey) as ctx:
                model.provider_from_env()
        self.assertIn("OPENAI_API_KEY", str(ctx.exception))


class SelectModelTest(unittest.TestCase):
    def test_replay_returns_replay_llm_and_no_planner_whatever_the_provider_says(self):
        with _env(AGENT_HARNESS="replay", MODEL_PROVIDER="anthropic", MODEL="claude-sonnet-5-5"):
            got = model.select_model("ops-triage", "low")
            self.assertIsInstance(got, replay.ReplayLlm)
            self.assertIsNone(model.planner_for("low"))

    def test_l0_never_imports_litellm(self):
        # docs/adr/0040 §3: building the three agents at replay loads no
        # litellm. A subprocess, so another test's import cannot pollute it.
        code = (
            "import sys, agents.ops_triage, agents.product, agents.release; "
            "sys.exit(1 if 'litellm' in sys.modules else 0)"
        )
        env = dict(os.environ, PYTHONPATH=str(REPO / "adapters" / "adk"), LIGHTS_OUT_ROOT=str(REPO),
                   AGENT_HARNESS="replay", MODEL_PROVIDER="", MODEL="")
        proc = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_gemini_is_adks_own_model_with_the_planner(self):
        with _env(MODEL_PROVIDER="gemini", MODEL="gemini-3.8-flash", GEMINI_API_KEY="k"):
            got = model.select_model("ops-triage", "high")
            self.assertIsInstance(got, Gemini)
            self.assertEqual(got.model, "gemini-3.8-flash")
            planner = model.planner_for("high")
            self.assertIsInstance(planner, BuiltInPlanner)
            self.assertEqual(planner.thinking_config.thinking_level, types.ThinkingLevel.HIGH)

    def test_recording_wraps_the_real_model_and_knows_the_provider(self):
        with _env(MODEL_PROVIDER="gemini", MODEL="gemini-3.8-flash", GEMINI_API_KEY="k", ADK_RECORD="1"):
            got = model.select_model("ops-triage", "low")
            self.assertIsInstance(got, replay.RecordingLlm)
            self.assertEqual(got.provider, "gemini")
            self.assertEqual(got.model, "gemini-3.8-flash")
            self.assertIsInstance(got.inner, Gemini)

    def test_anthropic_and_openai_go_through_litellm_with_one_reasoning_setting(self):
        try:
            from google.adk.models.lite_llm import LiteLlm
        except ImportError:
            self.skipTest("litellm is not installed here; the workbench has it")
        cases = {
            "anthropic": ("claude-sonnet-5-5", "ANTHROPIC_API_KEY"),
            "openai": ("gpt-6.1-sol", "OPENAI_API_KEY"),
        }
        for provider, (model_id, key_var) in cases.items():
            for level in LEVELS:
                with _env(MODEL_PROVIDER=provider, MODEL=model_id, **{key_var: "k"}):
                    got = model.select_model("ops-triage", level)
                    self.assertIsInstance(got, LiteLlm)
                    self.assertEqual(got.model, f"{provider}/{model_id}")
                    args = getattr(got, "_additional_args")
                    self.assertEqual(args.get("reasoning_effort"), model.thinking_map(provider, level))
                    self.assertEqual(args.get("api_key"), "k")
                    # Exactly one reasoning setting travels: no planner beside it.
                    self.assertIsNone(model.planner_for(level))
                with _env(MODEL_PROVIDER=provider, MODEL=model_id, ADK_RECORD="1", **{key_var: "k"}):
                    got = model.select_model("ops-triage", "low")
                    self.assertIsInstance(got, replay.RecordingLlm)
                    self.assertEqual(got.provider, provider)
                    self.assertIsInstance(got.inner, LiteLlm)


    def test_zai_goes_through_litellm_with_the_effort_in_extra_body(self):
        # docs/adr/0092 §3: litellm 1.106.6's zai provider refuses the
        # reasoning_effort keyword, so it travels in extra_body; no planner.
        try:
            from google.adk.models.lite_llm import LiteLlm
        except ImportError:
            self.skipTest("litellm is not installed here; the workbench has it")
        for level in LEVELS:
            with _env(MODEL_PROVIDER="zai", MODEL="glm-5.3", ZAI_API_KEY="k"):
                got = model.select_model("ops-triage", level)
                self.assertIsInstance(got, LiteLlm)
                self.assertEqual(got.model, "zai/glm-5.3")
                args = getattr(got, "_additional_args")
                self.assertNotIn("reasoning_effort", args)
                self.assertEqual(args.get("extra_body"), {"reasoning_effort": model.thinking_map("zai", level)})
                self.assertEqual(args.get("api_key"), "k")
                self.assertIsNone(model.planner_for(level))


def _local(url="http://localhost:11434", **values):
    base = {"AGENT_HARNESS": "claude-code", "MODEL_PROVIDER": "local", "MODEL": "some-model:30b", "LOCAL_MODEL_URL": url}
    base.update(values)
    return _env(**base)


class LocalServerTest(unittest.TestCase):
    """docs/adr/0158 §1, §2: a server of the user's own, reached as an
    OpenAI-compatible one at <root>/v1."""

    def setUp(self):
        try:
            from google.adk.models.lite_llm import LiteLlm
        except ImportError:
            self.skipTest("litellm is not installed here; the workbench has it")
        self.lite_llm = LiteLlm

    def test_loopback_becomes_the_host_as_a_container_names_it(self):
        cases = {
            "http://localhost:11434": "http://host.containers.internal:11434/v1",
            "http://127.0.0.1:11434": "http://host.containers.internal:11434/v1",
            "http://[::1]:11434": "http://host.containers.internal:11434/v1",
            "http://192.168.7.2:8080/": "http://192.168.7.2:8080/v1",
        }
        for url, base in cases.items():
            with self.subTest(url=url), _local(url):
                got = model.select_model("ops-triage", "low")
                self.assertIsInstance(got, self.lite_llm)
                self.assertEqual(getattr(got, "_additional_args").get("api_base"), base)

    def test_openai_prefix_the_effort_and_the_word_local_for_a_key(self):
        for level in LEVELS:
            with _local():
                got = model.select_model("ops-triage", level)
                self.assertEqual(got.model, "openai/some-model:30b")
                args = getattr(got, "_additional_args")
                self.assertEqual((args.get("api_key"), args.get("reasoning_effort")), ("local", level))
                self.assertNotIn("extra_body", args)
                self.assertIsNone(model.planner_for(level))
                self.assertEqual(model.thinking_map("local", level), level)

    def test_a_token_is_the_key(self):
        with _local(LOCAL_MODEL_TOKEN="t0ken"):
            got = model.select_model("ops-triage", "low")
            self.assertEqual(getattr(got, "_additional_args").get("api_key"), "t0ken")

    def _refusal(self, names):
        for ask in (model.provider_from_env, lambda: model.select_model("ops-triage", "low")):
            with self.assertRaises(RuntimeError) as ctx:
                ask()
            said = str(ctx.exception)
            self.assertIn(names, said)
            self.assertNotIn("\n", said)

    def test_no_address_is_one_line_naming_the_variable(self):
        with _local(""):
            self._refusal("LOCAL_MODEL_URL")

    def test_a_path_user_info_or_https_is_refused_in_one_line(self):
        for url in ("http://localhost:11434/v1", "http://me:pw@localhost:11434", "https://localhost:11434",
                    "localhost:11434"):
            with self.subTest(url=url), _local(url):
                self._refusal("LOCAL_MODEL_URL")

    def test_model_stays_mandatory(self):
        with _local(MODEL=""):
            self._refusal("MODEL is empty")

    def test_litellm_sends_the_effort_as_is_for_an_id_it_does_not_know(self):
        # docs/adr/0158 §2, §Verified: litellm 1.106.6, against a local listener.
        import http.server
        import json
        import threading

        import litellm

        got = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                sent = json.loads(self.rfile.read(int(self.headers["content-length"])))
                got.append((self.path, self.headers["authorization"], sent))
                body = json.dumps({"id": "x", "object": "chat.completion", "created": 1, "model": "some-model:30b",
                                   "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                                                "finish_reason": "stop"}],
                                   "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with _local():
                chosen = model.select_model("ops-triage", "high")
            args = dict(getattr(chosen, "_additional_args"), api_base=f"http://127.0.0.1:{server.server_port}/v1")
            litellm.completion(model=chosen.model, messages=[{"role": "user", "content": "hi"}], **args)
        finally:
            server.shutdown()
            server.server_close()
        path, authorization, body = got[-1]
        self.assertEqual((path, authorization), ("/v1/chat/completions", "Bearer local"))
        self.assertEqual((body["model"], body.get("reasoning_effort")), ("some-model:30b", "high"))


class LiteLlmTransformationTest(unittest.TestCase):
    """docs/adr/0040 §2: the value each vendor receives for each level,
    built offline from litellm's own request transformation."""

    def setUp(self):
        try:
            import litellm  # noqa: F401
        except ImportError:
            self.skipTest("litellm is not installed here; the workbench has it")

    def test_anthropic_receives_adaptive_thinking_and_the_effort(self):
        from litellm.llms.anthropic.chat.transformation import AnthropicConfig

        for level in LEVELS:
            got = AnthropicConfig().map_openai_params(
                non_default_params={"reasoning_effort": model.thinking_map("anthropic", level)},
                optional_params={}, model="claude-sonnet-5-5", drop_params=False,
            )
            self.assertEqual(
                got,
                {"thinking": {"type": "adaptive", "display": "summarized"}, "output_config": {"effort": level}},
                level,
            )

    def test_openai_receives_the_effort_unchanged(self):
        import litellm

        config = litellm.utils.ProviderConfigManager.get_provider_chat_config(
            model="gpt-6.1-sol", provider=litellm.LlmProviders.OPENAI
        )
        for level in LEVELS:
            got = config.map_openai_params(
                non_default_params={"reasoning_effort": model.thinking_map("openai", level)},
                optional_params={}, model="gpt-6.1-sol", drop_params=False,
            )
            self.assertEqual(got, {"reasoning_effort": level}, level)

    def test_zai_receives_a_top_level_reasoning_effort(self):
        # docs/adr/0092, Verified: the request litellm 1.106.6 sends for
        # zai/glm-5.3 with extra_body, against a local listener; the keyword
        # reasoning_effort is refused.
        import http.server
        import json
        import threading

        import litellm

        got = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got.append((self.path, json.loads(self.rfile.read(int(self.headers["content-length"])))))
                body = json.dumps({"id": "x", "object": "chat.completion", "created": 1, "model": "glm-5.3",
                                   "choices": [{"index": 0, "message": {"role": "assistant", "content": "ok"},
                                                "finish_reason": "stop"}],
                                   "usage": {"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 105,
                                             "prompt_tokens_details": {"cached_tokens": 80}}}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        messages = [{"role": "user", "content": "hi"}]
        try:
            with self.assertRaises(litellm.UnsupportedParamsError):
                litellm.completion(model="zai/glm-5.3", messages=messages, api_key="k", api_base=base,
                                   reasoning_effort="high")
            for level in LEVELS:
                effort = model.thinking_map("zai", level)
                litellm.completion(model="zai/glm-5.3", messages=messages, api_key="k", api_base=base,
                                   extra_body={"reasoning_effort": effort})
                path, body = got[-1]
                self.assertTrue(path.endswith("/chat/completions"), path)
                self.assertEqual((body["model"], body["reasoning_effort"]), ("glm-5.3", effort), level)
                self.assertNotIn("thinking", body)
        finally:
            server.shutdown()


if __name__ == "__main__":
    unittest.main()
