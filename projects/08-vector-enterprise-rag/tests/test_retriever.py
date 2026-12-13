from __future__ import annotations

from dataclasses import replace

import pytest

from app.answering import (
    AnswererError,
    AnswerResult,
    ExtractiveAnswerer,
    HttpLLMAnswerer,
    build_answerer,
)
from app.config import Settings
from app.retriever import QueryService
from app.store import SearchHit


class FakeStore:
    def __init__(self, hits: list[SearchHit]) -> None:
        self.hits = hits
        self.last_top_k: int | None = None

    def search(self, query_embedding, top_k: int) -> list[SearchHit]:
        self.last_top_k = top_k
        return self.hits[:top_k]


def service(settings: Settings, hits: list[SearchHit], answerer=None) -> tuple[QueryService, FakeStore]:
    store = FakeStore(hits)
    return (
        QueryService(store, settings_embedder(settings), answerer or ExtractiveAnswerer(), settings),
        store,
    )


def settings_embedder(settings: Settings):
    from app.embeddings import HashEmbedder

    return HashEmbedder()


def hit(chunk_factory, *, doc_id: str, content: str, section: str, score: float) -> SearchHit:
    return SearchHit(
        chunk=chunk_factory(
            doc_id=doc_id,
            document=f"Documento {doc_id}",
            content=content,
            section=section,
            source_path=f"{doc_id}.md",
        ),
        score=score,
    )


def test_query_answers_with_citations(settings, chunk_factory) -> None:
    hits = [
        hit(
            chunk_factory,
            doc_id="vacaciones",
            section="Vacaciones anuales",
            content=(
                "Vacaciones anuales\n\nA partir del tercer año corresponden 20 días "
                "hábiles de vacaciones por año."
            ),
            score=0.82,
        )
    ]
    query_service, _ = service(settings, hits)
    response = query_service.query(
        "¿Cuántos días de vacaciones corresponden después de tres años?"
    )
    assert response.grounded is True
    assert response.enough_context is True
    assert response.refusal_reason is None
    assert "20 días" in response.answer
    assert "[1]" in response.answer
    assert len(response.citations) == 1
    assert response.citations[0].doc_id == "vacaciones"
    assert response.citations[0].section == "Vacaciones anuales"
    assert response.citations[0].chunk_id == "vacaciones:000"
    assert "20 días" in response.citations[0].excerpt
    assert not response.citations[0].excerpt.startswith("Vacaciones anuales")
    assert response.embedding_backend == "hash"
    assert response.answer_backend == "extractive"


def test_query_refuses_without_relevant_context(settings) -> None:
    query_service, _ = service(settings, [])
    response = query_service.query("¿Cuál es la política de estacionamiento?")
    assert response.grounded is False
    assert response.enough_context is False
    assert response.citations == []
    assert response.refusal_reason == "sin_contexto_relevante"
    assert "No encuentro" in response.answer


def test_low_similarity_is_filtered(settings, chunk_factory) -> None:
    hits = [
        hit(
            chunk_factory,
            doc_id="doc",
            section="General",
            content="Texto sobre vacaciones.",
            score=settings.min_similarity - 0.01,
        )
    ]
    query_service, _ = service(settings, hits)
    response = query_service.query("¿Cuántos días de vacaciones?")
    assert response.grounded is False
    assert response.refusal_reason == "sin_contexto_relevante"


def test_vector_match_without_textual_evidence_refuses(settings, chunk_factory) -> None:
    hits = [
        hit(
            chunk_factory,
            doc_id="ruido",
            section="Estacionamiento",
            content="El estacionamiento cuenta con 40 plazas para automóviles.",
            score=0.95,
        )
    ]
    query_service, _ = service(settings, hits)
    response = query_service.query("¿Cuántos días de vacaciones por año?")
    assert response.grounded is False
    assert response.refusal_reason == "sin_evidencia_textual"
    assert response.citations == []


def test_citations_are_renumbered_and_only_used_sources_returned(settings, chunk_factory) -> None:
    hits = [
        hit(
            chunk_factory,
            doc_id="ruido",
            section="Cafetería",
            content="La cafetería abre a las ocho de la mañana.",
            score=0.8,
        ),
        hit(
            chunk_factory,
            doc_id="vacaciones",
            section="Vacaciones",
            content="Vacaciones\n\nLas vacaciones otorgan 15 días hábiles al primer año.",
            score=0.7,
        ),
    ]
    query_service, _ = service(settings, hits)
    response = query_service.query("¿Cuántos días de vacaciones hay en el primer año?")
    assert response.grounded is True
    assert len(response.citations) == 1
    assert response.citations[0].doc_id == "vacaciones"
    assert "[1]" in response.answer
    assert "[2]" not in response.answer


def test_top_k_is_capped(settings, chunk_factory) -> None:
    capped = replace(settings, default_top_k=2, max_top_k=2)
    hits = [
        hit(
            chunk_factory,
            doc_id=f"doc-{index}",
            section="General",
            content="Las vacaciones otorgan días hábiles.",
            score=0.9,
        )
        for index in range(5)
    ]
    query_service, store = service(capped, hits)
    query_service.query("¿Cuántos días de vacaciones?", top_k=99)
    assert store.last_top_k == 2


def test_invalid_answerer_indices_refuse(settings, chunk_factory) -> None:
    class BadAnswerer:
        name = "bad"

        def answer(self, question, hits, *, max_context_chars=4500):
            return AnswerResult(text="Texto [1]", used_indices=(99,), grounded=True)

    hits = [
        hit(
            chunk_factory,
            doc_id="doc",
            section="General",
            content="Las vacaciones otorgan días.",
            score=0.9,
        )
    ]
    query_service, _ = service(settings, hits, BadAnswerer())
    response = query_service.query("¿Cuántos días de vacaciones?")
    assert response.grounded is False
    assert response.refusal_reason == "cita_invalida"


def test_http_llm_answerer_citation_and_refusal_parsing(settings, chunk_factory) -> None:
    hits = [
        hit(
            chunk_factory,
            doc_id="doc",
            section="Política",
            content="Las vacaciones son de 20 días.",
            score=0.9,
        ),
        hit(
            chunk_factory,
            doc_id="otro",
            section="Otra",
            content="Otra información.",
            score=0.8,
        ),
    ]

    class StubAnswerer(HttpLLMAnswerer):
        def __init__(self, response_text: str) -> None:
            super().__init__(
                backend="ollama",
                model="fake",
                base_url="http://localhost:11434",
            )
            self.response_text = response_text
            self.messages: list[dict[str, str]] | None = None

        def _complete(self, messages):
            self.messages = messages
            return self.response_text

    grounded = StubAnswerer("Las vacaciones son de 20 días [2].")
    result = grounded.answer("¿Cuántos días de vacaciones?", hits)
    assert result.grounded is True
    assert result.used_indices == (1,)
    assert grounded.messages is not None
    assert "¿Cuántos días de vacaciones?" in grounded.messages[-1]["content"]
    assert "<fragmento>" in grounded.messages[-1]["content"]

    no_citation = StubAnswerer("Las vacaciones son de 20 días.")
    refused = no_citation.answer("¿Cuántos días?", hits)
    assert refused.grounded is False
    assert refused.refusal_reason == "respuesta_sin_citas"

    no_info = StubAnswerer("NO_INFO")
    assert no_info.answer("¿Vacaciones?", hits).refusal_reason == "llm_sin_informacion"

    invalid = StubAnswerer("Respuesta [7]")
    assert invalid.answer("¿Vacaciones?", hits).refusal_reason == "cita_invalida"


def test_http_llm_answerer_without_hits_does_not_call_model(settings, chunk_factory) -> None:
    class ExplodingAnswerer(HttpLLMAnswerer):
        def _complete(self, messages):
            raise AssertionError("No debe llamarse sin contexto")

    answerer = ExplodingAnswerer(
        backend="ollama", model="fake", base_url="http://localhost:11434"
    )
    result = answerer.answer("¿Vacaciones?", [])
    assert result.grounded is False
    assert result.refusal_reason == "sin_contexto_relevante"


def test_http_llm_openai_requires_key(settings, chunk_factory) -> None:
    hits = [
        hit(
            chunk_factory,
            doc_id="doc",
            section="General",
            content="Contenido.",
            score=0.9,
        )
    ]
    answerer = HttpLLMAnswerer(
        backend="openai",
        model="gpt-test",
        base_url="https://api.openai.com/v1",
        api_key=None,
    )
    with pytest.raises(AnswererError):
        answerer.answer("¿Pregunta?", hits)


def test_build_answerer_options(settings) -> None:
    assert build_answerer(settings).name == "extractive"
    assert build_answerer(replace(settings, answer_backend="ollama")).name == "ollama"
    assert build_answerer(replace(settings, answer_backend="openai")).name == "openai"
    with pytest.raises(ValueError):
        build_answerer(replace(settings, answer_backend="otro"))
