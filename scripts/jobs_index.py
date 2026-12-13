"""Build a native LightRAG workspace from the published jobs.pydemia.ai export."""

import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import tempfile

from lightrag import LightRAG
from lightrag.utils import compute_mdhash_id, normalize_entity_name, sanitize_text_for_encoding

from jobs_codex import DEFAULT_CODEX_MODEL, codex_complete
from jobs_embedding import MODEL, REVISION, make_embedding
from jobs_source import DEFAULT_INPUT, SITE_URL, load_jobs


def collect_rows(jobs):
    chunks, entities, edges = [], {}, []
    docs, statuses, entity_refs, edge_refs = {}, {}, {}, {}
    timestamp = datetime.now(timezone.utc).isoformat()
    for job in jobs:
        meta = {key: sanitize_text_for_encoding(value) if isinstance(value, str) else value
                for key, value in job.metadata.items()}
        doc_id = f"doc-{job.id}"
        title = re.sub(r'[<>:"/\\|?*\[\]\x00-\x1f]', " ", meta["title"])
        file_path = f"{title[:100].strip()} ({job.id}).txt"
        text = sanitize_text_for_encoding(job.text)
        chunk_id = compute_mdhash_id(text, prefix="chunk-")
        provenance = {"file_path": file_path, "source_id": doc_id}
        chunks.append({**provenance, "content": job.text})
        job_name = normalize_entity_name(f'{meta["title"]} (공고 {job.id})')
        entities[job_name] = {**provenance, "entity_name": job_name, "entity_type": "채용 공고",
                              "description": " · ".join(filter(None, [
                                  meta["title"], meta["company"], meta["position_detail"],
                                  meta["experience"], meta["employment_type"], meta["listed_on"],
                              ]))}
        names = [job_name]
        pairs = []
        for kind, value, rel in (("회사", meta["company"], "채용"),
                                 ("직무", meta["position_detail"] or meta["position"], "모집 직무")):
            if not value:
                continue
            name = normalize_entity_name(f"{kind} · {value}")
            entities.setdefault(name, {**provenance, "entity_name": name,
                                       "entity_type": kind, "description": f"{kind} {value}"})
            edges.append({**provenance, "src_id": job_name, "tgt_id": name, "keywords": rel,
                          "description": f'{meta["title"]} 공고의 {kind}는 {value}입니다.'})
            names.append(name)
            pairs.append(sorted([job_name, name]))
        entity_refs[doc_id] = {"entity_names": sorted(names), "count": len(names)}
        edge_refs[doc_id] = {"relation_pairs": sorted(pairs), "count": len(pairs)}
        docs[doc_id] = {"content": text, "file_path": file_path}
        statuses[doc_id] = {
            "file_path": file_path, "status": "processed", "content_length": len(text),
            "content_summary": meta["title"], "chunks_count": 1, "chunks_list": [chunk_id],
            "created_at": timestamp, "updated_at": timestamp, "metadata": meta,
            "content_hash": compute_mdhash_id(text), "track_id": "jobs-pydemia-import",
        }
    kg = {"chunks": chunks, "entities": list(entities.values()), "relationships": edges}
    return kg, docs, statuses, entity_refs, edge_refs


async def build(source, working_dir, batch_size):
    with source.open("rb") as stream:
        fingerprint = hashlib.file_digest(stream, "sha256").hexdigest()
    manifest = working_dir / "jobs-source.json"
    if manifest.is_file():
        previous = json.loads(manifest.read_text("utf-8"))
        if previous["sha256"] == fingerprint:
            print(json.dumps(previous, ensure_ascii=False, indent=2))
            return
    if working_dir.exists():
        raise ValueError(f"Choose a new working directory for this snapshot: {working_dir}")
    jobs = load_jobs(source)
    working_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".jobs-build-", dir=working_dir.parent) as temp:
        staging = Path(temp) / "index"
        rag = LightRAG(working_dir=str(staging), workspace="jobs", embedding_func=make_embedding(),
                       llm_model_name=DEFAULT_CODEX_MODEL, llm_model_func=codex_complete,
                       addon_params={"language": "Korean"}, embedding_batch_num=32,
                       embedding_func_max_async=1, default_embedding_timeout=600,
                       admin_write_max_hold_seconds=3600)
        await rag.initialize_storages()
        try:
            for start in range(0, len(jobs), batch_size):
                group = jobs[start:start + batch_size]
                kg, docs, statuses, entity_refs, edge_refs = collect_rows(group)
                await rag.ainsert_custom_kg(kg)
                # Custom KG accepts structured evidence directly. Register document
                # records and their ownership using the same stores as native uploads.
                await asyncio.gather(rag.full_docs.upsert(docs), rag.full_entities.upsert(entity_refs),
                                     rag.full_relations.upsert(edge_refs))
                await asyncio.gather(*(s.index_done_callback() for s in
                                       (rag.full_docs, rag.full_entities, rag.full_relations)))
                await rag.doc_status.upsert(statuses)
                await rag.doc_status.index_done_callback()
                print(f"Registered {start + len(group):,} / {len(jobs):,} postings", flush=True)
            counts = await rag.doc_status.get_status_counts()
            if counts.get("processed", 0) != len(jobs):
                raise RuntimeError(f"Document count mismatch: {counts}")
            graph = rag.chunk_entity_relation_graph
            result = {"source": SITE_URL, "sha256": fingerprint, "workspace": "jobs",
                      "documents": len(jobs), "nodes": len(await graph.get_all_nodes()),
                      "edges": len(await graph.get_all_edges()), "embedding": MODEL,
                      "embedding_revision": REVISION, "llm": DEFAULT_CODEX_MODEL}
        finally:
            await rag.finalize_storages()
        (staging / manifest.name).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", "utf-8")
        staging.rename(working_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--working-dir", required=True, type=Path)
    parser.add_argument("--batch-size", default=512, type=int)
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    asyncio.run(build(args.input.resolve(), args.working_dir.resolve(), args.batch_size))
