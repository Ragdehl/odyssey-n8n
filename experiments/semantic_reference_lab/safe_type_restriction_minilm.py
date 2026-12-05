"""Re-run the frozen synthetic retrieval fixture with bounded inbound backlinks."""
from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import tempfile
import time
from pathlib import Path
from typing import Any

from benchmarks import run_phase11b1c_retrieval_stress as benchmark
from odyssey_core.notes import Note, parse_note, serialize_note
from odyssey_core.relationship_evidence import RelationshipEvidenceProjector, project_incoming_retrieval_evidence
from odyssey_core.schema_types import ordinary_type_ids
from odyssey_core.semantic import DEFAULT_EMBEDDING_MODEL, _normalized_vector, build_semantic_retrieval_text
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]
QUERIES = ROOT / "benchmarks/phase11b1c_retrieval_queries.json"


class LocalMiniLM:
    """Same pinned FastEmbed model with a smaller inference batch to bound RAM."""

    model_name = DEFAULT_EMBEDDING_MODEL

    def __init__(self, cache_dir: Path):
        from fastembed import TextEmbedding, __version__
        self.model_version = f"fastembed-{__version__}"
        self.model = TextEmbedding(model_name=self.model_name, cache_dir=str(cache_dir),
                                   local_files_only=True, batch_size=32, threads=1)

    def embed_documents(self, texts):
        return list(self.model.embed(list(texts)))

    def embed_queries(self, texts):
        return list(self.model.query_embed(list(texts)))


def run(schema_path: Path, cache_dir: Path, baseline_path: Path) -> dict[str, Any]:
    queries = benchmark.load_json(QUERIES)["queries"]
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    schema = benchmark.load_json(schema_path)
    specs = benchmark.generated_specs()
    contextual = [q for q in queries if benchmark.exact_unique_ids(specs, q) != {q["expected_id"]}]
    synthetic_backlinks: list[dict[str, str]] = []
    with tempfile.TemporaryDirectory(prefix="odyssey-safe-type-minilm-backlinks-") as temporary_name:
        temporary = Path(temporary_name)
        vault = temporary / "vault"
        benchmark.create_vault(vault)
        repository = VaultRepository(vault)
        paths_by_id: dict[str, str] = {}
        for path in repository.list_markdown_paths():
            note = parse_note(repository.read_text(path))
            paths_by_id[str(note.metadata["id"])] = path
        sources = [spec.id for spec in specs if spec.id.startswith("stress-")]
        for query, source_id in zip(contextual, sources[:len(contextual)], strict=True):
            source_path = paths_by_id[source_id]
            target_path = paths_by_id[query["expected_id"]].removesuffix(".md")
            fact = f'Synthetic related-note reference: the mention “{query["reference"]}” is discussed in [[{target_path}]].'
            raw = repository.read_text(source_path)
            note = parse_note(raw)
            repository.replace_text(source_path, serialize_note(Note(note.metadata, note.content + "\n\n" + fact)))
            synthetic_backlinks.append({"query_id": query["id"], "source_id": source_id,
                                        "target_id": query["expected_id"], "target_path": target_path,
                                        "fact": fact, "fact_sha256": hashlib.sha256(fact.encode()).hexdigest()})

        print("synthetic_vault_ready", flush=True)
        started = time.perf_counter()
        embedder = LocalMiniLM(cache_dir)
        model_load_seconds = time.perf_counter() - started
        projector = RelationshipEvidenceProjector.from_current_markdown(repository, schema)
        canonical_types = ordinary_type_ids(schema)
        projected: list[dict[str, Any]] = []
        evidence_by_target: dict[str, list[str]] = {}
        for path in repository.list_markdown_paths():
            note = parse_note(repository.read_text(path))
            note_id = str(note.metadata["id"])
            if note.metadata.get("deleted") is True or note.metadata.get("type") not in canonical_types:
                continue
            projected.append({"id": note_id, "path": path, "type": note.metadata["type"],
                              "name": note.metadata["name"],
                              "text": build_semantic_retrieval_text(note, path)})
            relation = projector.project_entity_evidence_candidates(note_id)
            snippets = project_incoming_retrieval_evidence(relation) if relation is not None else ()
            if snippets:
                evidence_by_target[note_id] = [snippet.retrieval_text for snippet in snippets]

        # Stream modest document batches to limit peak memory. Text projection, incoming evidence,
        # cosine scoring, type scope, and tie-breaking match the current semantic index.
        started = time.perf_counter()
        direct_vectors: list[tuple[float, ...]] = []
        for offset in range(0, len(projected), 32):
            direct_vectors.extend(_normalized_vector(v) for v in
                                  embedder.embed_documents([x["text"] for x in projected[offset:offset+32]]))
        incoming_vectors = {target: [_normalized_vector(v) for v in embedder.embed_documents(texts)]
                            for target, texts in evidence_by_target.items()}
        indexing_seconds = time.perf_counter() - started
        print("local_vectors_ready", len(projected), sum(len(v) for v in incoming_vectors.values()), flush=True)
        id_to_index = {row["id"]: i for i, row in enumerate(projected)}
        direct_rows: list[dict[str, Any]] = []
        rows: list[dict[str, Any]] = []
        latencies: list[float] = []
        for query in queries:
            started = time.perf_counter()
            query_text = f"Reference: {query['reference'].strip()}\nContext: {query['context'].strip()}"
            qv = _normalized_vector(embedder.embed_queries([query_text])[0])
            direct_candidates = []
            augmented_candidates = []
            for index, note in enumerate(projected):
                if note["type"] != query["type"]:
                    continue
                direct_score = sum(a*b for a,b in zip(qv, direct_vectors[index], strict=True))
                incoming_score = max((sum(a*b for a,b in zip(qv,v,strict=True))
                                      for v in incoming_vectors.get(note["id"], ())), default=direct_score)
                direct_candidates.append((direct_score,note))
                augmented_candidates.append((max(direct_score,incoming_score),note))
            sort_key = lambda item: (-item[0], item[1]["name"].casefold(), item[1]["path"], item[1]["id"])
            direct_candidates.sort(key=sort_key)
            augmented_candidates.sort(key=sort_key)
            latencies.append(time.perf_counter() - started)
            direct_ranking = [note["id"] for _,note in direct_candidates[:100]]
            ranking = [note["id"] for _,note in augmented_candidates[:100]]
            direct_rows.append({**query,"ranking":direct_ranking,
                "expected_rank":direct_ranking.index(query["expected_id"])+1 if query["expected_id"] in direct_ranking else None})
            rows.append({**query, "ranking": ranking,
                         "expected_rank": ranking.index(query["expected_id"])+1 if query["expected_id"] in ranking else None})
        contextual_rows = [r for r in rows if r["id"] in {q["id"] for q in contextual}]
        direct_contextual = [r for r in direct_rows if r["id"] in {q["id"] for q in contextual}]
        evidence_counts: dict[str, dict[str, Any]] = {}
        for item in synthetic_backlinks:
            records = evidence_by_target.get(item["target_id"], [])
            evidence_counts[item["target_id"]] = {"incoming_fact_count": len(records),
                "incoming_text_chars": sum(len(text) for text in records),
                "synthetic_fixture_facts": sum("Synthetic related-note reference:" in text for text in records)}
        baseline_rows = {r["id"]:r for r in baseline["dense"]["rows"]}
        exact_rankings = sum(direct_rows[i]["ranking"] == baseline_rows[direct_rows[i]["id"]]["ranking"]
                             for i in range(len(direct_rows)))
        return {
            "experiment": "safe-type-restriction-minilm-with-synthetic-backlinks-v1",
            "corpus": {"notes": len(projected), "queries": len(queries), "contextual_only": len(contextual)},
            "model": {"name": embedder.model_name, "version": embedder.model_version,
                      "cache_dir": str(cache_dir), "local_files_only": True,
                      "batch_size": 32, "threads": 1, "embedding_dimensions": 384},
            "method": "same semantic projection, one-hop incoming-evidence projection, max(direct,incoming) cosine, type scope, and deterministic tie-break as current index; one synthetic inbound linked fact per contextual-only target; vectors streamed in batches of 32",
            "performance": {"indexing_seconds": indexing_seconds,
                            "model_load_seconds": model_load_seconds,
                            "query_ms_median": statistics.median(latencies)*1000,
                            "query_ms_mean": statistics.mean(latencies)*1000,
                            "max_rss_mib": __import__('resource').getrusage(__import__('resource').RUSAGE_SELF).ru_maxrss/1024},
            "recall": {"all": benchmark.metrics(rows), "contextual_only": benchmark.metrics(contextual_rows),
                       "direct_reproduction": benchmark.metrics(direct_rows),
                       "direct_contextual_only": benchmark.metrics(direct_contextual)},
            "baseline_no_backlinks": {"all": baseline["dense"]["metrics"],
                                      "contextual_only": baseline["dense"]["contextual_only_metrics"]},
            "baseline_same_k_ranks": {"all_queries_exactly_same_direct_ranking_top100": exact_rankings,
                                       "query_count": len(queries), "ranking_length": 100},
            "incoming_evidence_by_target": evidence_counts,
            "synthetic_backlinks": synthetic_backlinks,
            "direct_rankings": direct_rows,
            "rankings": rows,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--schema", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.schema, args.cache_dir, args.baseline)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({"notes": result["corpus"]["notes"], "queries": result["corpus"]["queries"],
                      "recall_all": {k: v for k,v in result["recall"]["all"]["overall"].items()},
                      "recall_contextual": {k: v for k,v in result["recall"]["contextual_only"]["overall"].items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
