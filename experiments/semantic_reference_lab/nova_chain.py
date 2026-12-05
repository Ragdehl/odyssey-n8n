"""Offline preparation and guarded live stages for the frozen V5→Atlas→Gaia→Nova chain."""
from __future__ import annotations

import argparse, hashlib, json, os, time, tempfile
from pathlib import Path
from typing import Any

from experiments.semantic_reference_lab import live_resolution as lr, diagnostic_variants as dv
from experiments.semantic_reference_lab import gaia, gaia_live, nova
from experiments.semantic_reference_lab.first_luna_live import _guarded_client, _json_hash

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/experiments/results/nova-v1-chain-20261128"
V5_DIR = ROOT / "docs/experiments/results/luna-v5-log-20261128/batches"
V5_CHECKSUMS = ROOT / "docs/experiments/results/luna-v5-log-20261128/checksums.sha256"
INPUTS = ROOT / "docs/experiments/results/first-luna-original45-input-20261127.json"
V5_PROMPT_SHA = "7ee77c6606093ad43ffd9a8c3c946ada72722b7e8dd4217843bb9f0af2e58963"
V5_EFFECTIVE_SHA = "470da7f9c17e359a1de9c1097c5f758aeb3643b65e8ea691ae3f79a19e552cc0"
V5_SCHEMA_SHA = "6809d5ac6930c6e86ab672e339e804575fd247724ebce330c502c221a9170066"
NOVA_SHA = "fec239002747bdfe2a67a875f2a1f6b92b68a2d174213bf62bd962ce56880419"
NOVA_PROMPT_SHA = "403ff5103d22d54e798705cb860b28107222d0cac2e0298a271d6f398a5afe5f"
ACTOR = lr.ACTOR_ID

def sha(raw: bytes) -> str: return hashlib.sha256(raw).hexdigest()
def jhash(value: Any) -> str: return _json_hash(value)

def frozen_v5() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, str]]:
    expected = {}
    for line in V5_CHECKSUMS.read_text().splitlines():
        h, name = line.split(None, 1); expected[Path(name.strip().removeprefix("*")).name] = h
    batches: dict[str, dict[str, Any]] = {}; hashes = {}
    for path in sorted(V5_DIR.glob("batch-*.jsonl")):
        digest=sha(path.read_bytes()); hashes[str(path.relative_to(ROOT))]=digest
        if expected.get(path.name) != digest: raise ValueError(f"V5 checksum mismatch: {path.name}")
        for line in path.read_text().splitlines():
            row=json.loads(line)
            if row.get("phase") != "full" or row.get("outcome") != "json_response": continue
            case_id=row.get("case_id")
            if case_id in batches: raise ValueError(f"duplicate V5 main output: {case_id}")
            batches[case_id]=row
    cases={r["case_id"]:r for r in json.loads(INPUTS.read_text())}
    if len(batches)!=45 or set(batches)!=set(cases): raise ValueError("expected exact 45 V5 main outputs and source messages")
    for row in batches.values():
        if row.get("prompt_file_sha256") != V5_PROMPT_SHA or row.get("prompt_sha256") != V5_EFFECTIVE_SHA or row.get("schema_sha256") != V5_SCHEMA_SHA:
            raise ValueError("V5 prompt/schema fingerprint mismatch")
        if row.get("request") != cases[row["case_id"]]["text"]: raise ValueError(f"message drift: {row['case_id']}")
    if sha((ROOT/"experiments/semantic_reference_lab/nova.py").read_bytes()) != NOVA_SHA or sha(nova.PROMPT_PATH.read_bytes()) != NOVA_PROMPT_SHA:
        raise ValueError("frozen Nova source/prompt fingerprint mismatch")
    return batches,cases,hashes

class AtlasReasoner(lr.CapturingReasoner):
    """Same local resolver boundary, with the approved C-log diagnostic payload."""
    def __init__(self, client):
        self.client=client
        self.calls=[]
    def resolve(self, request):
        from odyssey_core.contextual import _response_output_text, _usage_metadata
        call={"request":{"reference":request.reference,"context":request.context,"entity_type":request.entity_type,
                         "candidates":[{"id":c.id,"evidence":c.evidence} for c in request.candidates]}}
        call["description"]=request.context
        req,payload=dv.atlas_payload(call)
        start=time.monotonic()
        captured={"reference":request.reference,"context":request.context,"entity_type":request.entity_type,
            "effective_system":payload["input"][0]["content"],"effective_input":payload["input"][-1]["content"],
            "effective_system_sha256":sha(payload["input"][0]["content"].encode()),
            "effective_input_sha256":sha(payload["input"][-1]["content"].encode()),
            "candidates":[{"id":c.id,"evidence":c.evidence} for c in request.candidates],
            "raw_json":None,"raw_decision":None,"error_type":None,"error":None}
        self.calls.append(captured)
        try:
            response=self.client.responses.create(**payload)
            body=response.model_dump(mode="json"); raw_text=_response_output_text(body); captured["raw_json"]=raw_text
            raw=json.loads(raw_text)
            decision,explanation,validated=dv.strip_atlas_explanation(raw,frozenset(c.id for c in request.candidates))
            captured.update(raw_decision=decision,explanation=explanation,validated=str(validated),
                usage=_usage_metadata(body),response_id=getattr(response,"id",None),duration_seconds=time.monotonic()-start)
            return decision,captured["usage"]
        except Exception as e:
            captured.update(error_type=type(e).__name__,error=str(e),duration_seconds=time.monotonic()-start)
            raise

def resolution(case_ids: list[str], output: Path, fixture_root: Path|None=None) -> None:
    v5,cases,checksums=frozen_v5(); orig,manifest=lr.read_original_retrieval()
    schema=gaia_live.load_frozen_schema()
    from odyssey_core.semantic import FastEmbedTextEmbedder
    client=_guarded_client().with_options(max_retries=0)
    cache=Path(os.environ["FASTEMBED_CACHE_PATH"]); embedder=FastEmbedTextEmbedder(cache_dir=cache,local_files_only=True)
    if output.exists(): raise FileExistsError(output)
    if sum(len(json.loads(v5[cid]["semantic_output"]).get("references", [])) for cid in case_ids) > 5:
        raise ValueError("resolution batch may include at most five references (guard call cap)")
    if fixture_root is not None: lr.H_SOURCE=fixture_root
    # Adapt only the frozen interpretation object; fixture creation and identity resolution stay shared.
    mapped={case_id:{"parsed_json":json.loads(v5[case_id]["semantic_output"]),"response_id":v5[case_id].get("response_id")} for case_id in case_ids}
    with output.open("x",encoding="utf-8") as handle:
        for case_id in case_ids:
            reasoner=AtlasReasoner(client)
            try:
                row=lr.run_case(case_id,embedder=embedder,reasoner=reasoner,v4_rows=mapped,cases=cases,
                    original_retrieval=orig,original_retrieval_manifest_sha256=manifest,schema=schema)
                row.update(status="COMPLETED",stage="atlas-c-log-v5",v5_checksum_manifest=checksums)
            except Exception as e:
                row={"case_id":case_id,"status":"ERROR","stage":"atlas-c-log-v5","error_type":type(e).__name__,
                     "error":str(e),"contextual_calls":reasoner.calls,"frozen_sha256":lr.FROZEN_SHA256,
                     "v5_response_id":mapped[case_id].get("response_id"),"v5_checksum_manifest":checksums,
                     "stop_batch":("synthetic_provider_budget_guard_rejected" in str(e) or getattr(e,"status_code",None) in (401,403,429) or type(e).__module__.startswith("openai"))}
            handle.write(json.dumps(row,ensure_ascii=False,default=str)+"\n"); handle.flush()
            if row.get("stop_batch"): return

def resolution_inputs() -> dict[str,dict[str,Any]]:
    rows={}
    for path in sorted(OUT.glob("atlas-*.jsonl")):
        for line in path.read_text().splitlines():
            row=json.loads(line)
            if row.get("case_id") in rows: raise ValueError("duplicate Atlas case")
            rows[row["case_id"]]=row
    return rows

def enrich_atlas_receipt_metadata() -> int:
    """Rebuild and verify Atlas payload metadata offline; never sends requests."""
    changed=0
    for path in sorted(OUT.glob("atlas-*.jsonl")):
        output=[]
        for line in path.read_text().splitlines():
            row=json.loads(line)
            for call in row.get("contextual_calls",[]):
                request={"reference":call["reference"],"context":call["context"],"entity_type":call["entity_type"],
                         "candidates":call["candidates"]}
                _,payload=dv.atlas_payload({"request":request,"description":call["context"]})
                if (payload["input"][0]["content"]!=call.get("effective_system")
                    or payload["input"][-1]["content"]!=call.get("effective_input")):
                    raise ValueError(f"Atlas replay payload drift: {row['case_id']}/{call['reference']}")
                schema=payload["text"]["format"]["schema"]
                call.update(model=payload["model"],reasoning_effort=payload["reasoning"]["effort"],
                    max_output_tokens=payload["max_output_tokens"],store=payload["store"],
                    effective_prompt=payload["input"][0]["content"],structured_output_schema=schema,
                    schema_sha256=jhash(schema),payload_sha256=jhash(payload))
            output.append(json.dumps(row,ensure_ascii=False,default=str))
        path.write_text("\n".join(output)+"\n",encoding="utf-8"); changed+=1
    return changed

def live_gaia(case_ids: list[str], output: Path) -> None:
    v5,cases,_=frozen_v5(); atlas=resolution_inputs()
    schema=gaia_live.load_frozen_schema()
    client=_guarded_client().with_options(max_retries=0)
    if output.exists(): raise FileExistsError(output)
    with output.open("x",encoding="utf-8") as handle:
      for cid in case_ids:
        a=atlas.get(cid); luna=json.loads(v5[cid]["semantic_output"])
        if not a or a.get("status")!="COMPLETED":
            row={"case_id":cid,"request":cases[cid]["text"],"stage":"gaia-v2-log-v5","outcome":"upstream_blocked","reason":"Atlas resolution unavailable","owner":None}
            handle.write(json.dumps(row,ensure_ascii=False)+"\n"); handle.flush(); continue
        refs=[]
        for ref in a["references"]:
            refs.append({"mention":ref["mention"],"description":ref["description"],"outcome":ref["outcome"],
                "id":ref.get("id"),"type":ref.get("type"),"candidate_ids":ref.get("candidate_ids",[]),"resolution_source":ref.get("resolution_source")})
        row={"case_id":cid,"request":cases[cid]["text"],"stage":"gaia-v2-log-v5","owner":None,"outcome":"skipped"}
        payload=None; stop_batch=False
        if gaia.should_invoke(luna["intent"],refs):
            payload=gaia.build_request({k:luna.get(k) for k in ("intent","proposition","occurred_at")},refs,schema,variant="v2-log")
            row.update(effective_input=json.loads(payload["input"]),effective_prompt=payload["instructions"],
                structured_output_schema=payload["text"]["format"]["schema"],prompt_sha256=sha(payload["instructions"].encode()),
                schema_sha256=jhash(payload["text"]["format"]["schema"]),input_sha256=jhash(json.loads(payload["input"])),raw_json=None)
            t=time.monotonic()
            try:
                resp=client.responses.create(**payload); raw=resp.output_text
                row.update(raw_json=raw,response_id=resp.id,
                    usage=getattr(resp,"usage",None).model_dump(mode="json") if hasattr(getattr(resp,"usage",None),"model_dump") else getattr(resp,"usage",None))
                try: parsed=json.loads(raw)
                except (TypeError,ValueError) as parse_error:
                    row.update(outcome="invalid_output",parse_error_type=type(parse_error).__name__,parse_error=str(parse_error))
                else:
                    row["parsed_json"]=parsed
                    try:
                        decisions=gaia.validate_decisions(parsed,refs,schema,variant="v2-log")
                        row.update(outcome="validated",decisions=decisions)
                    except Exception as validation_error:
                        row.update(outcome="invalid_output",validation_error_type=type(validation_error).__name__,validation_error=str(validation_error))
                row["duration_seconds"]=time.monotonic()-t
            except Exception as e:
                row.update(outcome="provider_error",error_type=type(e).__name__,error=str(e),duration_seconds=time.monotonic()-t)
                status=getattr(e,"status_code",None)
                stop_batch=("synthetic_provider_budget_guard_rejected" in str(e) or status in (401,403,429) or (isinstance(status,int) and status>=500) or type(e).__module__.startswith("openai"))
        row["references"]=refs
        handle.write(json.dumps(row,ensure_ascii=False,default=str)+"\n"); handle.flush()
        if stop_batch: return

def _fixture_entities(case_id: str, schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    from odyssey_core.notes import parse_note
    with tempfile.TemporaryDirectory(prefix=f"nova-chain-{case_id}-") as tmp:
        vault=Path(tmp)/"vault"; vault.mkdir()
        lr._baseline(case_id,vault,schema)
        entities={}
        from odyssey_core.storage import VaultRepository
        repo=VaultRepository(vault)
        for path in repo.list_markdown_paths():
            note=parse_note(repo.read_text(path)); meta=note.metadata
            entities[str(meta["id"]) ]={"id":str(meta["id"]),"name":meta.get("name"),"type":meta.get("type"),"metadata":dict(meta)}
        return entities

def nova_cases() -> dict[str,dict[str,Any]]:
    """Build exact Nova projections from frozen upstream receipts and fixture IDs."""
    v5,cases,_=frozen_v5(); atlas=resolution_inputs(); gaia_rows={}
    for path in sorted(OUT.glob("gaia-*.jsonl")):
        for line in path.read_text().splitlines():
            row=json.loads(line)
            if row["case_id"] in gaia_rows: raise ValueError("duplicate Gaia case")
            gaia_rows[row["case_id"]]=row
    schema=gaia_live.load_frozen_schema()
    result={}
    for cid in cases:
        luna=json.loads(v5[cid]["semantic_output"]); a=atlas.get(cid)
        if not a or a.get("status")!="COMPLETED":
            result[cid]={"case_id":cid,"status":"upstream_blocked","reason":"Atlas resolution unavailable"}; continue
        refs=a["references"]; entities=_fixture_entities(cid,schema); ga=gaia_rows.get(cid)
        gate=gaia.should_invoke(luna["intent"],refs)
        if gate and (not ga or ga.get("outcome")!="validated"):
            result[cid]={"case_id":cid,"status":"upstream_blocked","reason":"Gaia required by WRITE+UNRESOLVED gate but no validated V2-log result exists"}; continue
        if not gate and ga and ga.get("outcome") not in {"skipped","upstream_blocked"}:
            result[cid]={"case_id":cid,"status":"upstream_blocked","reason":"unexpected Gaia output despite closed dispatch gate"}; continue
        ga=ga or {}
        decisions={d["reference_index"]:d for d in (ga.get("decisions") or [])}
        bindings=[]; props=[]
        for i,ref in enumerate(refs):
            local=f"r{i}"; stable=ref.get("id"); kind="resolved"; typ=None; display=None
            if ref.get("mode")=="self": kind="self"
            elif ref.get("outcome")=="AMBIGUOUS": kind="ambiguous"; stable=None
            elif ref.get("outcome")=="UNRESOLVED":
                d=decisions.get(i)
                if d and d.get("decision")=="create":
                    kind="proposed"; typ=d.get("note_type"); display=d.get("name")
                else: kind="unresolved"; stable=None
            entity=entities.get(stable) if stable else None
            if entity:
                # Identity facts are re-read by the already supplied ID; no second search occurs.
                typ=entity["type"]; display=entity["name"]
                type_def=next((t for t in schema["types"] if t.get("id")==typ),{})
                for field in type_def.get("properties",[]):
                    key=field.get("id")
                    if key in entity["metadata"]:
                        props.append({"ref":local,"field":key,"value":entity["metadata"][key],"value_type":field.get("value_type"),
                                      "description":field.get("description"),"constraints":field.get("constraints",{})})
            bindings.append({"ref":local,"stable_id":stable if kind in {"resolved","self"} else None,"kind":kind,
                "type":typ if kind in {"resolved","self"} else None,"proposed_type":typ if kind=="proposed" else None,
                "mention":ref["mention"],"display":display,"outcome":ref["outcome"]})
        relevant={b.get("type") or b.get("proposed_type") for b in bindings};
        unique_read_identity=(luna["intent"]=="READ" and len([b for b in bindings if b.get("stable_id")])==1
                              and not any(b.get("kind") in {"ambiguous","unresolved"} for b in bindings))
        if luna["intent"]=="READ" and not unique_read_identity: relevant={t["id"] for t in schema["types"]}
        projected={"schema_version":schema.get("schema_version"),
            "metadata_fields":[f for f in schema.get("metadata_fields",[]) if f.get("filterable")],
            "types":[t for t in schema["types"] if t.get("id") in relevant or t.get("managed_by")]}
        # NoteSchema types are the declared read catalog; no app operations are inferred from managed_by.
        read_catalog=([{"id":t.get("id"),"name":t.get("name"),"description":t.get("description"),"managed_by":t.get("managed_by")} for t in projected["types"]]
                      if luna["intent"]=="READ" and not unique_read_identity else [])
        caps=[]
        payload=nova.build_request(cases[cid]["text"],luna=luna,bindings=bindings,note_properties=props,schema=projected,app_capabilities=caps,read_catalog=read_catalog)
        result[cid]={"case_id":cid,"message":cases[cid]["text"],"luna":luna,"bindings":bindings,"note_properties":props,
                     "schema":projected,"app_capabilities":caps,"read_catalog":read_catalog,"payload":payload,"fixture_entities":entities}
    return result

def live_nova(case_ids: list[str], output: Path) -> None:
    prepared=nova_cases(); client=_guarded_client().with_options(max_retries=0)
    if output.exists(): raise FileExistsError(output)
    with output.open("x",encoding="utf-8") as handle:
        for cid in case_ids:
            item=prepared[cid]
            if item.get("status")=="upstream_blocked":
                handle.write(json.dumps(item)+"\n"); handle.flush(); continue
            pld=item["payload"]; t=time.monotonic()
            row={"case_id":cid,"stage":"nova-v1","message":item["message"],"bindings":item["bindings"],
                 "note_properties":item["note_properties"],"input":json.loads(pld["input"]),"input_sha256":sha(pld["input"].encode()),
                 "prompt_sha256":sha(pld["instructions"].encode()),"schema_sha256":jhash(pld["text"]["format"]["schema"]),
                 "effective_prompt":pld["instructions"],"structured_output_schema":pld["text"]["format"]["schema"],
                 "model":pld["model"],"reasoning":pld["reasoning"],"max_output_tokens":pld["max_output_tokens"],"store":pld["store"]}
            try:
                response=client.responses.create(**pld); raw=response.output_text
                row.update(outcome="provider_response",raw_json=raw,response_id=response.id,
                           usage=response.usage.model_dump(mode="json") if hasattr(response.usage,"model_dump") else response.usage)
                try:
                    parsed=json.loads(raw); row["parsed_json"]=parsed
                    lowered=nova.lower(parsed,item["bindings"],item["schema"],item["luna"])
                    from dataclasses import asdict
                    row.update(outcome="lowered",lowered=asdict(lowered))
                except Exception as e: row.update(outcome="shape_or_parser_error",error_type=type(e).__name__,error=str(e))
            except Exception as e:
                row.update(outcome="provider_error",error_type=type(e).__name__,error=str(e))
                row["stop_batch"]=("synthetic_provider_budget_guard_rejected" in str(e) or getattr(e,"status_code",None) in (401,403,429) or type(e).__module__.startswith("openai"))
            row["duration_seconds"]=time.monotonic()-t
            handle.write(json.dumps(row,ensure_ascii=False,default=str)+"\n"); handle.flush()
            if row.get("stop_batch"): return

def main():
    p=argparse.ArgumentParser(); sub=p.add_subparsers(dest="stage",required=True)
    r=sub.add_parser("resolution"); r.add_argument("--cases",required=True); r.add_argument("--output",type=Path,required=True); r.add_argument("--fixture-root",type=Path)
    g=sub.add_parser("gaia"); g.add_argument("--cases",required=True); g.add_argument("--output",type=Path,required=True)
    n=sub.add_parser("nova"); n.add_argument("--cases",required=True); n.add_argument("--output",type=Path,required=True)
    a=p.parse_args(); ids=a.cases.split(",")
    if not ids or len(ids)>5 or len(set(ids))!=len(ids): p.error("supply 1-5 unique case IDs per process")
    if a.stage=="resolution": resolution(ids,a.output,a.fixture_root)
    elif a.stage=="gaia": live_gaia(ids,a.output)
    else: live_nova(ids,a.output)
if __name__=="__main__": main()
