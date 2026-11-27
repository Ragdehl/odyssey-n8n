import importlib.util
import json
from pathlib import Path


MODULE_PATH = Path(__file__).parents[2] / "experiments/semantic_reference_lab/first_luna_live.py"
SPEC = importlib.util.spec_from_file_location("first_luna_live", MODULE_PATH)
live = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(live)


class FakeResponse:
    id = "resp_fake"
    usage = {"input_tokens": 12, "output_tokens": 8}
    output_text = '{"intent":"READ","proposition":"A full claim","references":[],"owner":null,"occurred_at":null}'


class FakeResponses:
    def __init__(self):
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return FakeResponse()


class FakeClient:
    def __init__(self):
        self.responses = FakeResponses()


def test_prompt_is_frozen_brief_and_has_no_case_fixture_examples():
    prompt = live.PROMPT_PATH.read_text(encoding="utf-8")
    assert len(prompt) < 5000
    assert "N02" not in prompt and "N21" not in prompt and "N23" not in prompt
    assert "Nébula" not in prompt and "Albi" not in prompt and "patinete" not in prompt
    for requirement in ("polarity", "READ vs WRITE", "selection_context", "self_claim", "canonical IDs"):
        assert requirement in prompt


def test_schema_is_small_generic_strict_json_with_arbitrary_references():
    schema = live.response_schema()
    assert set(schema["properties"]) == {"intent", "proposition", "references", "owner", "occurred_at"}
    assert schema["additionalProperties"] is False
    assert schema["properties"]["references"]["items"]["additionalProperties"] is False
    assert schema["properties"]["references"]["items"]["properties"]["type_hint"] == {"type": ["string", "null"]}
    assert "enum" not in json.dumps(schema)


def test_fake_client_receives_fixed_model_prompt_schema_and_returns_raw_json():
    client = FakeClient()
    row = live.interpret("Une phrase synthétique.", client=client, request_id="f-1")
    call = client.responses.calls[0]
    assert call["model"] == "gpt-5.6-luna"
    assert call["reasoning"] == {"effort": "low"}
    assert call["store"] is False and call["max_output_tokens"] <= 4096
    assert call["instructions"] == live.PROMPT_PATH.read_text(encoding="utf-8")
    assert "2026-11-14T12:00:00+01:00" in call["input"]
    assert call["text"]["format"]["strict"] is True
    assert row["raw_json"] == FakeResponse.output_text
    assert row["parsed_json"]["intent"] == "READ"
    assert row["outcome"] == "json_response"
    assert row["usage"] == FakeResponse.usage
    assert len(row["prompt_sha256"]) == len(row["schema_sha256"]) == 64


def test_invalid_provider_json_is_retained_without_semantic_case_validator():
    client = FakeClient()
    client.responses.create = lambda **kwargs: type("R", (), {"output_text": "not json", "usage": None, "id": "r"})()
    row = live.interpret("synthetic", client=client)
    assert row["outcome"] == "invalid_json"
    assert row["raw_json"] == "not json"


def test_cases_loader_accepts_synthetic_json_and_csv(tmp_path):
    json_file = tmp_path / "cases.json"
    json_file.write_text('[{"case_id":"x","text":"synthetic"}]', encoding="utf-8")
    assert live.load_cases(json_file) == [{"case_id": "x", "text": "synthetic"}]
    csv_file = tmp_path / "cases.csv"
    csv_file.write_text("case_id,text\ny,another synthetic\n", encoding="utf-8")
    assert live.load_cases(csv_file) == [{"case_id": "y", "text": "another synthetic"}]
