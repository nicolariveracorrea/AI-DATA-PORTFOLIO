"""Servicio de consulta: recuperación top-k, umbral, respuesta y citas."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Sequence

from app.answering import REFUSAL_TEXT, Answerer, AnswerResult
from app.config import Settings
from app.embeddings import Embedder
from app.schemas import Citation, QueryResponse
from app.store import SearchHit, VectorStore

logger = logging.getLogger(__name__)
_CITATION_MARKER = re.compile(r"\[(\d+)\]")


class QueryService:
    def __init__(
        self,
        store: VectorStore,
        embedder: Embedder,
        answerer: Answerer,
        settings: Settings,
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.answerer = answerer
        self.settings = settings

    def retrieve(self, question: str, top_k: int | None = None) -> list[SearchHit]:
        requested = self.settings.default_top_k if top_k is None else top_k
        effective_top_k = max(1, min(requested, self.settings.max_top_k))
        embedding = self.embedder.embed_query(question)
        hits = self.store.search(embedding, effective_top_k)
        return hits[:effective_top_k]

    @staticmethod
    def _excerpt(hit: SearchHit, limit: int = 320) -> str:
        content = hit.chunk.content.strip()
        section = hit.chunk.section.strip()
        if section and content.startswith(section):
            content = content[len(section) :].lstrip("\n ")
        content = " ".join(content.split())
        if len(content) > limit:
            content = content[:limit].rsplit(" ", 1)[0].rstrip() + "…"
        return content

    @classmethod
    def _citation_excerpt(
        cls,
        hit: SearchHit,
        evidence: Sequence[str],
        limit: int = 420,
    ) -> str:
        """Muestra la oración exacta citada; si no hay, un fragmento del chunk."""
        if evidence:
            content = " ".join(" ".join(sentence.split()) for sentence in evidence)
            content = content.strip()
        else:
            content = cls._excerpt(hit, limit=limit)
        if len(content) > limit:
            content = content[:limit].rsplit(" ", 1)[0].rstrip() + "…"
        return content

    @staticmethod
    def _remap_citations(text: str, used_indices: Sequence[int]) -> str:
        """Renumera [n] para que coincida con el array `citations` devuelto."""
        mapping = {original: position + 1 for position, original in enumerate(used_indices)}

        def replace(match: re.Match[str]) -> str:
            original = int(match.group(1)) - 1
            replacement = mapping.get(original)
            return f"[{replacement}]" if replacement else match.group(0)

        return _CITATION_MARKER.sub(replace, text)

    def _response(
        self,
        *,
        answer: str,
        citations: list[Citation],
        grounded: bool,
        refusal_reason: str | None,
        top_k: int,
        started: float,
    ) -> QueryResponse:
        return QueryResponse(
            answer=answer,
            citations=citations,
            grounded=grounded,
            enough_context=grounded,
            refusal_reason=refusal_reason,
            embedding_backend=self.embedder.backend,
            answer_backend=self.answerer.name,
            top_k=top_k,
            latency_ms=round((time.perf_counter() - started) * 1000, 2),
        )

    def query(self, question: str, top_k: int | None = None) -> QueryResponse:
        started = time.perf_counter()
        requested = self.settings.default_top_k if top_k is None else top_k
        effective_top_k = max(1, min(requested, self.settings.max_top_k))
        hits = self.retrieve(question, effective_top_k)
        relevant = [hit for hit in hits if hit.score >= self.settings.min_similarity]

        logger.info(
            "query top_k=%s retrieved=%s relevant=%s max_score=%.3f",
            effective_top_k,
            len(hits),
            len(relevant),
            max((hit.score for hit in hits), default=0.0),
        )

        if not relevant:
            return self._response(
                answer=REFUSAL_TEXT,
                citations=[],
                grounded=False,
                refusal_reason="sin_contexto_relevante",
                top_k=effective_top_k,
                started=started,
            )

        result: AnswerResult = self.answerer.answer(
            question,
            relevant,
            max_context_chars=self.settings.max_context_chars,
        )
        if not result.grounded or not result.used_indices:
            return self._response(
                answer=REFUSAL_TEXT,
                citations=[],
                grounded=False,
                refusal_reason=result.refusal_reason or "sin_evidencia_textual",
                top_k=effective_top_k,
                started=started,
            )

        used_indices = tuple(
            sorted(
                {
                    index
                    for index in result.used_indices
                    if 0 <= index < len(relevant)
                }
            )
        )
        if not used_indices:
            return self._response(
                answer=REFUSAL_TEXT,
                citations=[],
                grounded=False,
                refusal_reason="cita_invalida",
                top_k=effective_top_k,
                started=started,
            )

        evidence_by_index: dict[int, list[str]] = {}
        for index, sentence in result.evidence:
            evidence_by_index.setdefault(index, []).append(sentence)

        citations = [
            Citation(
                document=relevant[index].chunk.document,
                doc_id=relevant[index].chunk.doc_id,
                chunk_id=relevant[index].chunk.chunk_id,
                chunk_index=relevant[index].chunk.chunk_index,
                section=relevant[index].chunk.section,
                source_path=relevant[index].chunk.source_path,
                score=round(relevant[index].score, 4),
                excerpt=self._citation_excerpt(
                    relevant[index], evidence_by_index.get(index, [])
                ),
            )
            for index in used_indices
        ]
        answer = self._remap_citations(result.text, used_indices)
        return self._response(
            answer=answer,
            citations=citations,
            grounded=True,
            refusal_reason=None,
            top_k=effective_top_k,
            started=started,
        )
