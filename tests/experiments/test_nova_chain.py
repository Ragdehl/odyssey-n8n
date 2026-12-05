from __future__ import annotations

import json
from pathlib import Path

from experiments.semantic_reference_lab import nova_chain

ROOT=Path(__file__).resolve().parents[2]

def test_frozen_v5_main_receipts_and_nova_fingerprints():
    rows,cases,hashes=nova_chain.frozen_v5()
    assert len(rows)==len(cases)==45
    assert len(hashes)==11
    assert all(rows[c]["request"]==cases[c]["text"] for c in rows)

def test_nova_projection_uses_only_bindings_and_id_reread(monkeypatch):
    v5={"X":{"semantic_output":json.dumps({"intent":"WRITE","proposition":"fact","occurred_at":None,
        "references":[{"mention":"Ada","description":"person","self_claim":None}]})}}
    cases={"X":{"text":"message"}}
    atlas={"X":{"status":"COMPLETED","references":[{"mention":"Ada","description":"person","outcome":"RESOLVED",
        "id":"p1","mode":"identity","candidate_ids":["p1"]}]}}
    schema=json.loads((ROOT/"tests/fixtures/odyssey-test-note-schema.json").read_text())
    monkeypatch.setattr(nova_chain,"frozen_v5",lambda:(v5,cases,{}))
    monkeypatch.setattr(nova_chain,"resolution_inputs",lambda:atlas)
    monkeypatch.setattr(nova_chain,"_fixture_entities",lambda cid,schema:{"p1":{"id":"p1","name":"Ada Lovelace","type":"person","metadata":{"id":"p1","name":"Ada Lovelace","type":"person"}}})
    result=nova_chain.nova_cases()["X"]
    assert result["bindings"][0]["stable_id"]=="p1"
    assert result["bindings"][0]["type"]=="person"
    assert result["bindings"][0]["display"]=="Ada Lovelace"
    projection=json.loads(result["payload"]["input"])
    assert "facts" not in projection["references"][0]
    assert "backlinks" not in projection["references"][0]
    assert "owner" not in projection["interpretation"]
    assert "explanation" not in projection["interpretation"]

def test_fixture_reader_rereads_by_fixture_id():
    schema=__import__("experiments.semantic_reference_lab.gaia_live",fromlist=["load_frozen_schema"]).load_frozen_schema()
    entities=nova_chain._fixture_entities("N01",schema)
    assert entities
    assert all(row["id"]==key and row["name"] and row["type"] for key,row in entities.items())

def test_required_gaia_output_blocks_nova_when_missing(monkeypatch,tmp_path):
    luna={"intent":"WRITE","proposition":"fact","occurred_at":None,
          "references":[{"mention":"new entity","description":"an entity","self_claim":None}]}
    monkeypatch.setattr(nova_chain,"frozen_v5",lambda:({"X":{"semantic_output":json.dumps(luna)}},{"X":{"text":"message"}},{}))
    monkeypatch.setattr(nova_chain,"resolution_inputs",lambda:{"X":{"status":"COMPLETED","references":[
        {"mention":"new entity","description":"an entity","outcome":"UNRESOLVED","id":None,"mode":"identity","candidate_ids":[]}]}})
    monkeypatch.setattr(nova_chain,"_fixture_entities",lambda cid,schema:{})
    monkeypatch.setattr(nova_chain,"OUT",tmp_path)
    assert nova_chain.nova_cases()["X"]["status"]=="upstream_blocked"

def test_gaia_receipt_keeps_malformed_raw_output(monkeypatch,tmp_path):
    schema=__import__("experiments.semantic_reference_lab.gaia_live",fromlist=["load_frozen_schema"]).load_frozen_schema()
    v5={"X":{"semantic_output":json.dumps({"intent":"WRITE","proposition":"p","occurred_at":None,"references":[]})}}
    cases={"X":{"text":"message"}}
    atlas={"X":{"status":"COMPLETED","references":[{"mention":"new","description":"entity","outcome":"UNRESOLVED","id":None}]}}
    class FakeClient:
        class responses:
            @staticmethod
            def create(**kwargs): return type("Resp",(),{"output_text":"{broken","id":"resp-test","usage":None})()
        def with_options(self,**kwargs): return self
    monkeypatch.setattr(nova_chain,"frozen_v5",lambda:(v5,cases,{}))
    monkeypatch.setattr(nova_chain,"resolution_inputs",lambda:atlas)
    monkeypatch.setattr(nova_chain.gaia_live,"load_frozen_schema",lambda:schema)
    monkeypatch.setattr(nova_chain,"_guarded_client",lambda:FakeClient())
    out=tmp_path/"gaia.jsonl"
    nova_chain.live_gaia(["X"],out)
    row=json.loads(out.read_text())
    assert row["outcome"]=="invalid_output" and row["raw_json"]=="{broken"
    assert row["effective_prompt"] and row["structured_output_schema"]

