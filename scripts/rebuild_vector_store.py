"""Rebuild or initialize ChromaDB and BM25 lexical indexes from the source manifest."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from rag.config import get_config  # noqa: E402
from rag.ingestion import IngestionPipeline  # noqa: E402
from scripts.startup_check import ensure_persistent_indexes  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize or rebuild Saathi RAG vector & lexical stores.")
    parser.add_argument("--force", action="store_true", help="Force full reindex of all manifest documents.")
    args = parser.parse_args()

    cfg = get_config()
    if args.force:
        manifest = cfg.knowledge_base_dir / "source_manifest.csv"
        pipeline = IngestionPipeline(cfg)
        results = pipeline.ingest_manifest(manifest_path=manifest, force=True)
        print(json.dumps([{"document_id": r.document_id, "action": r.action, "chunks": r.chunks_count} for r in results], indent=2))
    else:
        status = ensure_persistent_indexes(config=cfg)
        status_serializable = {
            k: (sorted(v) if isinstance(v, set) else v)
            for k, v in status.items()
        }
        print(json.dumps(status_serializable, indent=2))


if __name__ == "__main__":
    main()
