from __future__ import annotations

import math

import pytest

from app.config import Settings
from app.embeddings import (
    EmbeddingError,
    HashEmbedder,
    build_embedder,
    cosine_similarity,
    normalize_text,
    tokenize,
)


def test_hash_embedder_is_deterministic_and_normalized() -> None:
    embedder = HashEmbedder(dimension=384)
    first = embedder.embed_query("Política de vacaciones y permisos")
    second = embedder.embed_query("política de vacaciones y permisos")
    assert first == second
    assert len(first) == 384
    assert math.isclose(math.sqrt(sum(value * value for value in first)), 1.0, rel_tol=1e-9)
    assert embedder.embed_documents(["uno", "dos"]) == [
        embedder.embed_query("uno"),
        embedder.embed_query("dos"),
    ]


def test_hash_embedder_empty_and_dimension_validation() -> None:
    embedder = HashEmbedder(dimension=16)
    assert embedder.embed_query("") == [0.0] * 16
    assert embedder.embed_query("de la el") == [0.0] * 16
    with pytest.raises(ValueError):
        HashEmbedder(dimension=0)


def test_hash_embedder_ranks_lexical_match() -> None:
    embedder = HashEmbedder()
    query = embedder.embed_query("¿Cuántos días de vacaciones corresponden?")
    relevant = embedder.embed_query("La política de vacaciones otorga 20 días hábiles.")
    unrelated = embedder.embed_query("El hotel tiene un límite de 120 dólares por noche.")
    assert cosine_similarity(query, relevant) > cosine_similarity(query, unrelated)


def test_text_normalization_and_tokens() -> None:
    assert normalize_text("¿Política de VACACIONES?") == "politica de vacaciones"
    assert tokenize("¿Cuántos días de vacaciones?") == ["dia", "vacacion"]
    assert tokenize("tres años hábiles") == ["num3", "ano", "habil"]
    assert tokenize("") == []


def test_cosine_handles_zero_and_dimension_mismatch() -> None:
    assert cosine_similarity([0.0, 0.0], [1.0, 2.0]) == 0.0
    assert math.isclose(cosine_similarity([1.0, 0.0], [1.0, 0.0]), 1.0)
    with pytest.raises(ValueError):
        cosine_similarity([1.0], [1.0, 2.0])


def test_build_embedder_hash_and_unknown(settings: Settings) -> None:
    embedder = build_embedder(settings)
    assert isinstance(embedder, HashEmbedder)
    assert embedder.backend == "hash"
    with pytest.raises(ValueError):
        build_embedder(Settings(embedding_backend="otro"))
    # La carga del modelo remoto es perezosa; no se descarga nada en tests.
    local = build_embedder(Settings(embedding_backend="sentence-transformers"))
    assert local.dimension == 384
    assert local.backend == "sentence-transformers"


def test_embedding_error_is_runtime_error() -> None:
    assert issubclass(EmbeddingError, RuntimeError)
