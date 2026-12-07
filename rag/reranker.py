"""Optional CrossEncoder reranking for Saathi TNEA RAG."""

from __future__ import annotations

import logging
from typing import Callable, List, Optional, Sequence, Tuple

from rag.config import RAGConfig, get_config


logger = logging.getLogger(__name__)


class CrossEncoderReranker:
    """Optional SentenceTransformers CrossEncoder reranker (off by default)."""

    def __init__(
        self,
        config: Optional[RAGConfig] = None,
        score_fn: Optional[Callable[[List[Tuple[str, str]]], List[float]]] = None,
    ) -> None:
        self.config = config or get_config()
        self.enabled = self.config.rerank_enabled
        self.model_name = self.config.rerank_model
        self._custom_score_fn = score_fn
        self._model = None
        self.load_error: Optional[str] = None

    def _ensure_model(self):
        if self._custom_score_fn is not None:
            return None
        if self._model is not None:
            return self._model
        try:
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(self.model_name)
            self.load_error = None
            return self._model
        except Exception as exc:
            self.load_error = str(exc)
            logger.warning("CrossEncoder reranker unavailable (%s): %s", self.model_name, exc)
            return None

    def score_pairs(self, query: str, passages: Sequence[str]) -> Optional[List[float]]:
        if not self.enabled or not passages:
            return None
        pairs = [(query, p) for p in passages]
        if self._custom_score_fn is not None:
            return [float(s) for s in self._custom_score_fn(pairs)]
        model = self._ensure_model()
        if model is None:
            return None
        try:
            scores = model.predict(pairs, show_progress_bar=False)
            return [float(s) for s in scores]
        except Exception as exc:
            self.load_error = str(exc)
            logger.warning("CrossEncoder prediction failed: %s", exc)
            return None
