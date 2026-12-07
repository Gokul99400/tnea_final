"""Safe startup and health diagnostics for Saathi."""

from __future__ import annotations

from contextlib import contextmanager
import importlib.util
import json
import os
import sys
from pathlib import Path
import threading
from typing import Dict, Iterator

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from config.settings import (
    COLLEGE_MASTER_PATH,
    DEFAULT_CLEANED_DATA_FILE,
    DEFAULT_RAW_DATA_FILE,
    PROJECT_ROOT,
)
from rag.config import get_config


BASE_DIR = PROJECT_ROOT
_IN_PROCESS_RAG_LOCK = threading.Lock()


@contextmanager
def _cross_process_rag_lock(lock_path: Path) -> Iterator[None]:
    """Serialize persistent index initialization across threads and processes."""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _IN_PROCESS_RAG_LOCK:
        handle = open(lock_path, "a+", encoding="utf-8")
        try:
            try:
                import fcntl  # POSIX / Linux containers

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            except ImportError:
                try:
                    import msvcrt  # Windows

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                except Exception:
                    pass
            yield
        finally:
            try:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except ImportError:
                try:
                    import msvcrt

                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                except Exception:
                    pass
            except Exception:
                pass
            handle.close()


def ensure_persistent_indexes(config=None, pipeline=None) -> Dict[str, object]:
    """Initialize empty Chroma/BM25 indexes without rebuilding populated stores."""
    cfg = config or get_config()
    if not cfg.rag_enabled:
        return {
            "rag_ready": False,
            "action": "DISABLED",
            "vector_count": 0,
            "lexical_count": 0,
        }

    cfg.persist_directory.mkdir(parents=True, exist_ok=True)
    cfg.lexical_db_path.parent.mkdir(parents=True, exist_ok=True)
    cfg.ingestion_state_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = cfg.ingestion_state_path.parent / ".rag_init.lock"

    with _cross_process_rag_lock(lock_path):
        from rag.lexical_retriever import LexicalRetriever
        from rag.vector_store import ChromaVectorStore

        vector_store = ChromaVectorStore(cfg)
        lexical_store = LexicalRetriever(cfg)
        try:
            vector_count = vector_store.count()
            lexical_count = lexical_store.count()
        finally:
            lexical_store.close()

        manifest = cfg.knowledge_base_dir / "source_manifest.csv"
        init_marker = cfg.ingestion_state_path.with_suffix(".complete")
        marker_text = ""
        if init_marker.exists():
            try:
                marker_text = init_marker.read_text(encoding="utf-8").strip()
            except Exception:
                marker_text = ""

        if (
            lexical_count > 0
            and (
                (vector_count > 0 and (bool(marker_text) or not manifest.exists()))
                or marker_text == "lexical_only"
            )
        ):
            return {
                "rag_ready": True,
                "action": "REUSED",
                "vector_count": vector_count,
                "lexical_count": lexical_count,
            }

        if vector_count > 0 and lexical_count > 0 and cfg.ingestion_state_path.exists():
            try:
                from rag.ingestion import load_manifest

                state_data = json.loads(cfg.ingestion_state_path.read_text(encoding="utf-8"))
                manifest_ids = {r.document_id for r in load_manifest(manifest)}
                if manifest_ids and manifest_ids.issubset(set(state_data.keys())):
                    init_marker.write_text("ok", encoding="utf-8")
                    return {
                        "rag_ready": True,
                        "action": "REUSED",
                        "vector_count": vector_count,
                        "lexical_count": lexical_count,
                    }
            except Exception:
                pass

        if not manifest.exists():
            return {
                "rag_ready": False,
                "action": "MISSING_MANIFEST",
                "vector_count": vector_count,
                "lexical_count": lexical_count,
            }

        try:
            if pipeline is None:
                from rag.ingestion import IngestionPipeline

                pipeline = IngestionPipeline(cfg)
            # If both stores already have chunks (e.g. interrupted startup), resume
            # incrementally without duplicating; if either store is empty, force rebuild both.
            force_rebuild = (vector_count == 0 or lexical_count == 0)
            if init_marker.exists():
                init_marker.unlink(missing_ok=True)
            results = pipeline.ingest_manifest(manifest_path=manifest, force=force_rebuild)
            vector_store = ChromaVectorStore(cfg)
            lexical_store = LexicalRetriever(cfg)
            try:
                final_vector_count = vector_store.count()
                final_lexical_count = lexical_store.count()
            finally:
                lexical_store.close()
            if final_vector_count > 0 and final_lexical_count > 0:
                init_marker.write_text("ok", encoding="utf-8")
                return {
                    "rag_ready": True,
                    "action": "INITIALIZED",
                    "vector_count": final_vector_count,
                    "lexical_count": final_lexical_count,
                    "ingestion_actions": {r.action for r in results},
                }
            if final_lexical_count > 0:
                init_marker.write_text("lexical_only", encoding="utf-8")
                return {
                    "rag_ready": True,
                    "action": "INITIALIZED_LEXICAL",
                    "vector_count": final_vector_count,
                    "lexical_count": final_lexical_count,
                    "ingestion_actions": {r.action for r in results},
                }
            return {
                "rag_ready": False,
                "action": "INITIALIZATION_EMPTY",
                "vector_count": final_vector_count,
                "lexical_count": final_lexical_count,
                "ingestion_actions": {r.action for r in results},
            }
        except Exception as exc:
            return {
                "rag_ready": False,
                "action": "INITIALIZATION_FAILED",
                "vector_count": vector_count,
                "lexical_count": lexical_count,
                "error_type": type(exc).__name__,
            }


def check_startup() -> Dict[str, object]:
    cfg = get_config()
    critical: Dict[str, bool] = {}
    optional: Dict[str, bool] = {}
    details: Dict[str, str] = {}

    data_candidates = [
        Path(cfg.knowledge_base_dir) / "data.txt",
        DEFAULT_CLEANED_DATA_FILE,
        DEFAULT_RAW_DATA_FILE,
        BASE_DIR / "data.txt",
        BASE_DIR / "data_cleaned.txt",
    ]
    data_file = next((p for p in data_candidates if p.exists()), None)
    critical["structured_data"] = data_file is not None
    details["structured_data"] = (
        str(data_file.relative_to(BASE_DIR))
        if data_file and data_file.is_relative_to(BASE_DIR)
        else "missing"
    )

    college_master = COLLEGE_MASTER_PATH if COLLEGE_MASTER_PATH.exists() else (BASE_DIR / "college_master.csv")
    critical["college_master"] = college_master.exists()
    details["college_master"] = "available" if college_master.exists() else "missing"

    critical["rag_manifest"] = (cfg.knowledge_base_dir / "source_manifest.csv").exists()
    details["rag_manifest"] = "available" if critical["rag_manifest"] else "missing"

    optional["vector_store"] = cfg.persist_directory.exists()
    details["vector_store"] = "available" if optional["vector_store"] else "missing_or_not_initialized"
    optional["lexical_index"] = cfg.lexical_db_path.exists()
    details["lexical_index"] = "available" if optional["lexical_index"] else "missing_or_not_initialized"

    optional["embedding_package"] = importlib.util.find_spec("sentence_transformers") is not None
    optional["chroma_package"] = importlib.util.find_spec("chromadb") is not None
    optional["llm_configured"] = bool(os.getenv("OPENROUTER_API_KEY", "").strip())

    all_critical = all(critical.values())
    rag_available = bool(
        cfg.rag_enabled
        and optional["vector_store"]
        and optional["lexical_index"]
        and optional["embedding_package"]
        and optional["chroma_package"]
        and critical["rag_manifest"]
    )
    return {
        "status": "ready" if all_critical else "degraded",
        "core_ready": all_critical,
        "recommendation_ready": critical["structured_data"] and critical["college_master"],
        "rag_ready": rag_available,
        "llm_ready": optional["llm_configured"],
        "critical": critical,
        "optional": optional,
        "details": details,
    }


if __name__ == "__main__":
    print(json.dumps(check_startup(), indent=2))
