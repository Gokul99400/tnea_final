"""Evaluation harness for Saathi TNEA RAG retrieval, routing, citations, and abstention.

Measures Recall@5, Recall@10, MRR, nDCG@10, year-filter correctness,
unsupported-answer abstention, citation validity/coverage, and routing accuracy.
"""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import sys
from typing import Dict, List, Optional, Sequence

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from rag.config import RAGConfig, get_config
from rag.query_router import RAG_ROUTES, route_query
from rag.rag_service import RAGService
from rag.retriever import HybridRetriever, RetrievedChunk


@dataclass
class EvalRowResult:
    query_id: str
    category: str
    question: str
    expected_intent: str
    predicted_intent: str
    intent_match: bool
    answerable: bool
    recall_at_5: Optional[float]
    recall_at_10: Optional[float]
    mrr: Optional[float]
    ndcg_at_10: Optional[float]
    year_filter_correct: bool
    abstained: bool
    abstention_correct: Optional[bool]
    citation_valid: bool
    citation_coverage: Optional[float]
    answer_faithfulness: Optional[float]
    top_dense_score: float
    top_rrf_score: float
    retrieved_doc_ids: str


def _is_chunk_relevant(chunk: RetrievedChunk, expected_doc_ids: Sequence[str], expected_pages: Sequence[int]) -> bool:
    doc_id = str(chunk.metadata.get("document_id") or "")
    if doc_id not in expected_doc_ids:
        return False
    if not expected_pages:
        return True
    p_start = int(chunk.metadata.get("page_start") or 0)
    p_end = int(chunk.metadata.get("page_end") or p_start)
    return any(p_start <= ep <= p_end for ep in expected_pages)


def _compute_ndcg(relevances: Sequence[int], ideal_count: int, k: int = 10) -> float:
    dcg = sum(rel / math.log2(idx + 2) for idx, rel in enumerate(relevances[:k]) if rel > 0)
    ideal_rels = [1] * min(ideal_count, k)
    idcg = sum(rel / math.log2(idx + 2) for idx, rel in enumerate(ideal_rels))
    return round(dcg / idcg, 4) if idcg > 0 else 0.0


def evaluate(
    dataset_path: Path,
    config: Optional[RAGConfig] = None,
    use_llm: bool = False,
    results_csv_path: Optional[Path] = None,
    report_md_path: Optional[Path] = None,
) -> Dict[str, object]:
    cfg = config or get_config()
    service = RAGService(cfg)
    if not use_llm:
        # Force deterministic offline extractive generation for reproducible retrieval/citation evaluation
        service.generator._client = None
        # Also bypass env key lookup when use_llm=False
        service.generator._get_client = lambda: None  # type: ignore[method-assign]

    entries = [
        json.loads(line)
        for line in dataset_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    row_results: List[EvalRowResult] = []
    for entry in entries:
        qid = entry["query_id"]
        question = entry["question"]
        expected_intent = entry["intent"]
        category = entry["category"]
        expected_docs = entry.get("expected_doc_ids") or []
        expected_pages = entry.get("expected_pages") or []
        expected_facts = entry.get("expected_facts") or []
        exp_year = entry.get("admission_year")
        answerable = bool(entry.get("answerable"))

        pq = route_query(question)
        intent_match = pq.route == expected_intent

        # Structured-only queries must NOT enter semantic retrieval
        if expected_intent in {"STRUCTURED_COLLEGE_QUERY", "CUTOFF_QUERY"}:
            row_results.append(
                EvalRowResult(
                    query_id=qid,
                    category=category,
                    question=question,
                    expected_intent=expected_intent,
                    predicted_intent=pq.route,
                    intent_match=intent_match,
                    answerable=answerable,
                    recall_at_5=None,
                    recall_at_10=None,
                    mrr=None,
                    ndcg_at_10=None,
                    year_filter_correct=True,
                    abstained=False,
                    abstention_correct=None,
                    citation_valid=True,
                    citation_coverage=None,
                    answer_faithfulness=None,
                    top_dense_score=0.0,
                    top_rrf_score=0.0,
                    retrieved_doc_ids="STRUCTURED_ROUTE",
                )
            )
            continue

        # Run retrieval at top_k=10 for Recall@5 / Recall@10 / MRR / nDCG@10
        ret_10 = service.retriever.retrieve(
            query=pq.resolved_query,
            top_k=10,
            final_top_k=10,
            admission_year=pq.admission_year,
            compare_years=pq.compare_years,
        )
        chunks_10 = ret_10.chunks

        # Run full RAG answer
        rag_resp = service.answer_knowledge_query(question, processed_query=pq)

        # Year filter check
        year_ok = True
        if exp_year is not None and answerable and chunks_10:
            used_yrs = {int(c.metadata.get("admission_year") or 0) for c in chunks_10[:5]}
            year_ok = int(exp_year) in used_yrs and all(y == int(exp_year) for y in used_yrs)
        elif exp_year is not None and not answerable:
            year_ok = rag_resp.abstained

        # Citation validity: every [n] in answer corresponds to retrieved chunks
        valid_ids = {c.citation_id for c in rag_resp.citations}
        import re
        cited_nums = [int(m.group(1)) for m in re.finditer(r"\[(\d+)\]", rag_resp.answer_text)]
        citation_valid = all(cid in valid_ids for cid in cited_nums)

        if answerable and expected_docs:
            rels = [1 if _is_chunk_relevant(c, expected_docs, expected_pages) else 0 for c in chunks_10]
            r5 = 1.0 if any(rels[:5]) else 0.0
            r10 = 1.0 if any(rels[:10]) else 0.0
            first_rel = next((idx + 1 for idx, val in enumerate(rels[:10]) if val == 1), None)
            mrr = round(1.0 / first_rel, 4) if first_rel else 0.0
            ndcg = _compute_ndcg(rels, ideal_count=max(1, sum(rels)), k=10)
            cit_cov = 1.0 if (not rag_resp.abstained and len(rag_resp.citations) > 0) else 0.0

            combined_ctx = " ".join(c.text for c in (rag_resp.retrieved_chunks or chunks_10[:5])).lower()
            fact_hits = sum(1 for f in expected_facts if f.lower() in combined_ctx)
            faith = round(fact_hits / max(len(expected_facts), 1), 4) if not rag_resp.abstained else 0.0
            abst_correct: Optional[bool] = not rag_resp.abstained
        else:
            r5 = None
            r10 = None
            mrr = None
            ndcg = None
            cit_cov = None
            faith = 1.0 if rag_resp.abstained else 0.0
            abst_correct = rag_resp.abstained

        row_results.append(
            EvalRowResult(
                query_id=qid,
                category=category,
                question=question,
                expected_intent=expected_intent,
                predicted_intent=pq.route,
                intent_match=intent_match,
                answerable=answerable,
                recall_at_5=r5,
                recall_at_10=r10,
                mrr=mrr,
                ndcg_at_10=ndcg,
                year_filter_correct=year_ok,
                abstained=rag_resp.abstained,
                abstention_correct=abst_correct,
                citation_valid=citation_valid,
                citation_coverage=cit_cov,
                answer_faithfulness=faith,
                top_dense_score=float(chunks_10[0].dense_score or 0.0) if chunks_10 else 0.0,
                top_rrf_score=float(chunks_10[0].rrf_score or 0.0) if chunks_10 else 0.0,
                retrieved_doc_ids=";".join(
                    f"{c.metadata.get('document_id')}#p{c.metadata.get('page_start')}" for c in chunks_10[:5]
                ),
            )
        )

    supported = [r for r in row_results if r.recall_at_5 is not None]
    unsupported = [r for r in row_results if not r.answerable]
    year_rows = [r for r in row_results if r.category in {"year_specific", "outdated"}]

    def _avg(vals: List[float]) -> float:
        return round(sum(vals) / len(vals), 4) if vals else 0.0

    summary = {
        "total_queries": len(row_results),
        "supported_rag_queries": len(supported),
        "unsupported_or_oos_queries": len(unsupported),
        "routing_accuracy": _avg([1.0 if r.intent_match else 0.0 for r in row_results]),
        "recall_at_5": _avg([float(r.recall_at_5) for r in supported if r.recall_at_5 is not None]),
        "recall_at_10": _avg([float(r.recall_at_10) for r in supported if r.recall_at_10 is not None]),
        "mrr": _avg([float(r.mrr) for r in supported if r.mrr is not None]),
        "ndcg_at_10": _avg([float(r.ndcg_at_10) for r in supported if r.ndcg_at_10 is not None]),
        "citation_validity": _avg([1.0 if r.citation_valid else 0.0 for r in row_results]),
        "citation_coverage": _avg([float(r.citation_coverage) for r in supported if r.citation_coverage is not None]),
        "unsupported_abstention_rate": _avg([1.0 if r.abstained else 0.0 for r in unsupported]),
        "supported_answer_rate": _avg([0.0 if r.abstained else 1.0 for r in supported]),
        "year_filter_accuracy": _avg([1.0 if r.year_filter_correct else 0.0 for r in year_rows]),
        "evidence_fact_coverage": _avg([float(r.answer_faithfulness) for r in supported if r.answer_faithfulness is not None]),
        "rerank_enabled": cfg.rerank_enabled,
        "min_relevance_threshold": cfg.min_relevance_threshold,
        "min_rrf_threshold": cfg.min_rrf_threshold,
    }

    if results_csv_path is not None:
        results_csv_path.parent.mkdir(parents=True, exist_ok=True)
        with open(results_csv_path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(asdict(row_results[0]).keys()))
            writer.writeheader()
            for r in row_results:
                writer.writerow(asdict(r))

    if report_md_path is not None:
        failures = [r for r in row_results if (r.recall_at_5 == 0.0) or (not r.answerable and not r.abstained) or (not r.year_filter_correct)]
        lines = [
            "# Saathi TNEA RAG Evaluation Report",
            "",
            f"- **Dataset size:** {summary['total_queries']} queries ({summary['supported_rag_queries']} supported RAG/hybrid, {summary['unsupported_or_oos_queries']} unsupported/OOS/ambiguous)",
            f"- **Embedding model:** `{cfg.embedding_model}`",
            f"- **Chunk config:** size={cfg.chunk_size}, overlap={cfg.chunk_overlap}",
            f"- **Reranking enabled:** `{cfg.rerank_enabled}`",
            f"- **Calibrated thresholds:** `min_relevance_threshold={cfg.min_relevance_threshold}`, `min_rrf_threshold={cfg.min_rrf_threshold}`",
            "",
            "## Retrieval & Routing Metrics",
            "",
            "| Metric | Measured Score | Target |",
            "|:---|---:|---:|",
            f"| Routing accuracy | {summary['routing_accuracy']:.4f} | — |",
            f"| Recall@5 (supported) | {summary['recall_at_5']:.4f} | >= 0.8500 |",
            f"| Recall@10 (supported) | {summary['recall_at_10']:.4f} | — |",
            f"| Mean Reciprocal Rank (MRR) | {summary['mrr']:.4f} | — |",
            f"| nDCG@10 | {summary['ndcg_at_10']:.4f} | — |",
            f"| Year-filter correctness | {summary['year_filter_accuracy']:.4f} | 1.0000 |",
            "",
            "## Grounding, Citation & Abstention Metrics",
            "",
            "| Metric | Measured Score | Target |",
            "|:---|---:|---:|",
            f"| Citation validity | {summary['citation_validity']:.4f} | 1.0000 |",
            f"| Citation coverage (supported) | {summary['citation_coverage']:.4f} | — |",
            f"| Unsupported abstention rate | {summary['unsupported_abstention_rate']:.4f} | 1.0000 |",
            f"| Supported answer rate | {summary['supported_answer_rate']:.4f} | — |",
            f"| Expected evidence fact coverage | {summary['evidence_fact_coverage']:.4f} | — |",
            "",
        ]
        if failures:
            lines.append("## Items Needing Review")
            lines.append("")
            for fl in failures[:20]:
                lines.append(
                    f"- `{fl.query_id}` ({fl.category}): {fl.question} | r5={fl.recall_at_5} | "
                    f"abstained={fl.abstained} | year_ok={fl.year_filter_correct} | "
                    f"top_dense={fl.top_dense_score} | got={fl.retrieved_doc_ids}"
                )
        else:
            lines.append("## Items Needing Review\n\nNone — all quality gates passed.")
        report_md_path.parent.mkdir(parents=True, exist_ok=True)
        report_md_path.write_text("\n".join(lines), encoding="utf-8")

    return {"summary": summary, "rows": row_results}


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Saathi TNEA RAG pipeline")
    parser.add_argument(
        "--dataset",
        default=str(BASE_DIR / "rag/evaluation/rag_golden_dataset.jsonl"),
    )
    parser.add_argument(
        "--csv",
        default=str(BASE_DIR / "docs/reports/artifacts/rag_evaluation_results.csv"),
    )
    parser.add_argument(
        "--report",
        default=str(BASE_DIR / "docs/reports/rag_evaluation_report.md"),
    )
    parser.add_argument("--rerank", action="store_true", help="Enable CrossEncoder reranking for benchmark")
    parser.add_argument("--use-llm", action="store_true", help="Enable live OpenRouter calls during eval")
    args = parser.parse_args()

    cfg = get_config()
    if args.rerank:
        cfg.rerank_enabled = True

    out = evaluate(
        Path(args.dataset),
        config=cfg,
        use_llm=args.use_llm,
        results_csv_path=Path(args.csv),
        report_md_path=Path(args.report),
    )
    print(json.dumps(out["summary"], indent=2))


if __name__ == "__main__":
    main()
