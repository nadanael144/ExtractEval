import json
import tempfile
import unittest
from pathlib import Path

from extracteval.runner import (
    AnthropicProvider, FixtureMissError, ProviderError, ReplayProvider, SimulatedProvider,
    load_sources, run_extraction,
)
from extracteval.runner.parsing import parse_response
from extracteval.runner.prompt import PROMPT_VERSION, build_prompt, prompt_hash
from extracteval.runner.providers import FAULT_KINDS
from extracteval.runner.run import save_fixtures, summarize_run, write_run
from extracteval.cli import main

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "data/gold/invoices_source.jsonl"
FIXTURES = ROOT / "data/fixtures/simulated_v1.jsonl"


def gold_by_id():
    return {json.loads(l)["record_id"]: json.loads(l)["gold"] for l in SOURCES.read_text().splitlines()}


class PromptTests(unittest.TestCase):
    def test_prompt_embeds_document_and_hash_is_stable(self):
        prompt = build_prompt("Invoice No: INV-100001")
        self.assertIn("<document>\nInvoice No: INV-100001\n</document>", prompt)
        self.assertEqual(prompt_hash(prompt), prompt_hash(build_prompt("Invoice No: INV-100001")))
        self.assertNotEqual(prompt_hash(prompt), prompt_hash(build_prompt("other")))


class ParsingTests(unittest.TestCase):
    def test_plain_json(self):
        p = parse_response('{"a": 1}')
        self.assertEqual((p.data, p.issue, p.quirks), ({"a": 1}, None, []))

    def test_markdown_fence_is_parsed_and_reported(self):
        p = parse_response('```json\n{"a": 1}\n```')
        self.assertEqual(p.data, {"a": 1})
        self.assertEqual(p.quirks, ["markdown_fence"])

    def test_surrounding_prose_is_parsed_and_reported(self):
        p = parse_response('Here you go:\n{"a": 1}\nAnything else?')
        self.assertEqual(p.data, {"a": 1})
        self.assertEqual(p.quirks, ["surrounding_prose"])

    def test_failures_become_parse_errors_not_exceptions(self):
        for text in ('{"a": 1, "b"', "no json here", ""):
            with self.subTest(text=text):
                p = parse_response(text)
                self.assertIsNone(p.data)
                self.assertEqual(p.issue.code, "PARSE_ERROR")


class SimulatedProviderTests(unittest.TestCase):
    def setUp(self):
        self.items = load_sources(SOURCES)

    def test_deterministic_and_seed_changes_plan(self):
        prompt = build_prompt(self.items[0].source_text)
        self.assertEqual(SimulatedProvider(7).complete(prompt), SimulatedProvider(7).complete(prompt))
        faults = lambda seed: [self._fault(SimulatedProvider(seed), i) for i in self.items]
        self.assertNotEqual(faults(7), faults(8))

    def _fault(self, provider, item):
        provider.complete(build_prompt(item.source_text))
        return provider.last_meta["injected_fault"]

    def test_every_fault_kind_appears_once_in_the_dataset(self):
        provider = SimulatedProvider(7)
        faults = [self._fault(provider, i) for i in self.items]
        for kind in FAULT_KINDS:
            self.assertEqual(faults.count(kind), 1, kind)

    def test_fault_free_responses_match_gold_for_both_layouts(self):
        gold, provider = gold_by_id(), SimulatedProvider(7)
        for item in self.items:
            text = provider.complete(build_prompt(item.source_text))
            if provider.last_meta["injected_fault"] == "none":
                self.assertEqual(json.loads(text), gold[item.record_id], item.record_id)
        templates = {json.loads(l)["template"] for l in SOURCES.read_text().splitlines()}
        self.assertEqual(templates, {"A", "B"})

    def test_unreadable_document_yields_unparseable_text(self):
        provider = SimulatedProvider(7)
        text = provider.complete(build_prompt("garbage"))
        self.assertIsNone(parse_response(text).data)
        self.assertEqual(provider.last_meta["injected_fault"], "unreadable_document")


class RecordReplayTests(unittest.TestCase):
    def test_record_then_replay_gives_identical_outputs(self):
        items = load_sources(SOURCES)
        sim = SimulatedProvider(7)
        recorded = run_extraction(sim, items)
        with tempfile.TemporaryDirectory() as tmp:
            fx = Path(tmp) / "fx.jsonl"
            self.assertEqual(save_fixtures(fx, recorded, sim), 20)
            replay = ReplayProvider(fx)
            replayed = run_extraction(replay, items)
        self.assertEqual([r.to_output_dict() for r in recorded], [r.to_output_dict() for r in replayed])

    def test_run_outputs_never_contain_the_answer_key(self):
        results = run_extraction(SimulatedProvider(7), load_sources(SOURCES))
        for r in results:
            self.assertNotIn("injected_fault", json.dumps(r.to_output_dict()))
            self.assertNotIn("meta", r.to_output_dict())

    def test_changed_prompt_makes_fixtures_stale_loudly(self):
        items = load_sources(SOURCES)[:3]
        results = run_extraction(ReplayProvider(FIXTURES), items,
                                 prompt_builder=lambda doc: build_prompt(doc) + "\nBe brief.")
        self.assertTrue(all(r.error and "no fixture" in r.error for r in results))
        with self.assertRaises(FixtureMissError):
            ReplayProvider(FIXTURES).complete("never recorded")

    def test_provider_errors_are_recorded_per_item_not_fatal(self):
        class Flaky:
            name, model = "flaky", "flaky-1"
            def __init__(self): self.calls = 0
            def complete(self, prompt):
                self.calls += 1
                if self.calls == 2:
                    raise ProviderError("boom")
                return '{"ok": true}'
        items = load_sources(SOURCES)[:3]
        results = run_extraction(Flaky(), items)
        self.assertEqual([r.error for r in results], [None, "boom", None])
        self.assertEqual(summarize_run(results, Flaky(), "s")["provider_errors"], 1)

    def test_unexpected_exceptions_propagate(self):
        class Buggy:
            name, model = "buggy", "b"
            def complete(self, prompt): raise KeyError("bug")
        with self.assertRaises(KeyError):
            run_extraction(Buggy(), load_sources(SOURCES)[:1])


class CommittedFixtureTests(unittest.TestCase):
    def test_committed_fixtures_replay_with_zero_errors(self):
        results = run_extraction(ReplayProvider(FIXTURES), load_sources(SOURCES))
        self.assertEqual(sum(r.error is not None for r in results), 0)

    def test_committed_fixtures_match_a_fresh_recording(self):
        sim = SimulatedProvider(7)
        results = run_extraction(sim, load_sources(SOURCES))
        with tempfile.TemporaryDirectory() as tmp:
            fx = Path(tmp) / "fx.jsonl"
            save_fixtures(fx, results, sim)
            self.assertEqual(fx.read_bytes(), FIXTURES.read_bytes())

    def test_fixtures_are_labelled_with_provider_and_prompt_version(self):
        for line in FIXTURES.read_text().splitlines():
            entry = json.loads(line)
            self.assertEqual((entry["provider"], entry["prompt_version"]), ("simulated", PROMPT_VERSION))


class AnthropicProviderTests(unittest.TestCase):
    def test_request_shape_and_text_extraction(self):
        seen = {}
        def fake_post(url, headers, body):
            seen.update(url=url, headers=headers, body=json.loads(body))
            return 200, json.dumps({"content": [{"type": "text", "text": '{"a":'}, {"type": "text", "text": " 1}"}]})
        provider = AnthropicProvider("model-x", api_key="k", http_post=fake_post)
        self.assertEqual(provider.complete("hello"), '{"a": 1}')
        self.assertEqual(seen["url"], "https://api.anthropic.com/v1/messages")
        self.assertEqual(seen["headers"]["x-api-key"], "k")
        self.assertEqual(seen["body"]["model"], "model-x")
        self.assertEqual(seen["body"]["messages"], [{"role": "user", "content": "hello"}])

    def test_http_error_and_empty_content_raise_provider_error(self):
        for status, payload in ((429, "rate limited"), (200, json.dumps({"content": []}))):
            with self.subTest(status=status):
                p = AnthropicProvider("m", api_key="k", http_post=lambda *a, s=status, b=payload: (s, b))
                with self.assertRaises(ProviderError):
                    p.complete("x")

    def test_missing_api_key_is_a_clear_error(self):
        import os
        old = os.environ.pop("ANTHROPIC_API_KEY", None)
        try:
            with self.assertRaises(ProviderError):
                AnthropicProvider("m")
        finally:
            if old is not None:
                os.environ["ANTHROPIC_API_KEY"] = old


class CliTests(unittest.TestCase):
    def test_run_command_writes_inspectable_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = main(["run", "--provider", "replay", "--fixtures", str(FIXTURES),
                         "--sources", str(SOURCES), "--out", tmp])
            names = {p.name for p in Path(tmp).iterdir()}
            manifest = json.loads((Path(tmp) / "run_manifest.json").read_text())
        self.assertEqual(code, 0)
        self.assertEqual(names, {"responses.jsonl", "run_manifest.json", "run_report.md"})
        self.assertEqual((manifest["total"], manifest["parsed_ok"], manifest["provider_errors"]), (20, 19, 0))

    def test_replay_without_fixtures_and_live_without_model_exit_nonzero(self):
        self.assertEqual(main(["run", "--provider", "replay"]), 2)
        self.assertEqual(main(["run", "--provider", "anthropic"]), 2)


if __name__ == "__main__":
    unittest.main()
