"""Adaptadores de embeddings.

- `SentenceTransformerEmbedder`: modelo local multilingüe de 384 dimensiones
  (backend por defecto). No usa OpenAI ni servicios de pago.
- `HashEmbedder`: representación léxica determinista basada en hashing. No
  descarga modelos y se usa en tests, CI y demos completamente offline.

Ambos devuelven vectores L2-normalizados para que la similitud coseno sea
comparable y estable.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import threading
import unicodedata
from collections import Counter
from collections.abc import Sequence
from typing import Protocol

from app.config import Settings

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Palabras funcionales frecuentes del español. No se incluyen sustantivos o
# verbos de contenido porque el hash embedder depende de ellos para recuperar.
_STOPWORDS = {
    "a",
    "al",
    "algo",
    "algunas",
    "algunos",
    "ante",
    "antes",
    "como",
    "con",
    "contra",
    "cual",
    "cuales",
    "cuando",
    "cuanto",
    "cuanta",
    "cuantos",
    "cuantas",
    "de",
    "del",
    "desde",
    "donde",
    "dos",
    "el",
    "ella",
    "ellas",
    "ello",
    "ellos",
    "en",
    "entre",
    "era",
    "es",
    "esa",
    "ese",
    "eso",
    "esta",
    "estan",
    "este",
    "esto",
    "estos",
    "fue",
    "ha",
    "hasta",
    "hay",
    "la",
    "las",
    "le",
    "les",
    "lo",
    "los",
    "mas",
    "me",
    "mi",
    "mis",
    "mucho",
    "muy",
    "no",
    "nos",
    "o",
    "otra",
    "otro",
    "para",
    "pero",
    "poco",
    "por",
    "porque",
    "puede",
    "pueden",
    "puedo",
    "que",
    "quien",
    "se",
    "ser",
    "si",
    "sin",
    "sobre",
    "son",
    "su",
    "sus",
    "tambien",
    "tanto",
    "te",
    "tiene",
    "tengo",
    "debo",
    "debe",
    "deben",
    "necesito",
    "necesita",
    "requiere",
    "forma",
    "todo",
    "todos",
    "tu",
    "un",
    "una",
    "uno",
    "unos",
    "y",
    "ya",
    "yo",
}
_STOPWORDS |= {unicodedata.normalize("NFKD", word) for word in _STOPWORDS}

# Canonicalización léxica ligera para español. No pretende ser un stemmer
# lingüístico completo: mejora plurales y variantes de números/ordinales.
_NUMBER_WORDS = {
    "uno": "num1",
    "primer": "num1",
    "primero": "num1",
    "primera": "num1",
    "dos": "num2",
    "segundo": "num2",
    "segunda": "num2",
    "tres": "num3",
    "tercer": "num3",
    "tercero": "num3",
    "tercera": "num3",
    "cuatro": "num4",
    "cuarto": "num4",
    "cinco": "num5",
    "quinto": "num5",
    "seis": "num6",
    "sexto": "num6",
    "siete": "num7",
    "octavo": "num8",
    "ocho": "num8",
    "nueve": "num9",
    "decimo": "num10",
    "diez": "num10",
    "quince": "num15",
    "veinte": "num20",
    "treinta": "num30",
    "cien": "num100",
}


def _canonical_token(token: str) -> str:
    canonical = _NUMBER_WORDS.get(token, token)
    if canonical.startswith("num"):
        return canonical
    if len(canonical) > 5 and canonical.endswith("es"):
        canonical = canonical[:-2]
    elif len(canonical) > 3 and canonical.endswith("s"):
        canonical = canonical[:-1]
    return canonical


def normalize_text(text: str) -> str:
    """Minúsculas sin acentos, preservando letras y números."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(_TOKEN_RE.findall(plain))


def tokenize(text: str, *, remove_stopwords: bool = True) -> list[str]:
    raw_tokens = _TOKEN_RE.findall(normalize_text(text))
    tokens: list[str] = []
    for raw_token in raw_tokens:
        if remove_stopwords and raw_token in _STOPWORDS:
            continue
        token = _canonical_token(raw_token)
        if remove_stopwords and token in _STOPWORDS:
            continue
        if len(token) >= 2:
            tokens.append(token)
    return tokens


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    """Similitud coseno robusta ante vectores nulos o longitudes distintas."""
    if len(left) != len(right):
        raise ValueError("Los vectores deben tener la misma dimensión")
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0.0 or right_norm == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (left_norm * right_norm)))


class Embedder(Protocol):
    """Interfaz mínima compartida por los adaptadores."""

    backend: str
    model_name: str
    dimension: int

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class EmbeddingError(RuntimeError):
    """Fallo al cargar el modelo o calcular embeddings."""


class HashEmbedder:
    """Embedder léxico determinista, sin modelo externo.

    Combina unigramas y bigramas con hashing estable (blake2b) y firma aleatoria
    para reducir colisiones. No entiende sinónimos, por lo que se documenta como
    backend de tests/offline y no como sustituto del modelo semántico.
    """

    backend = "hash"
    model_name = "blake2b-lexical"

    def __init__(self, dimension: int = 384) -> None:
        if dimension <= 0:
            raise ValueError("dimension debe ser positiva")
        self.dimension = dimension

    @staticmethod
    def _bucket(feature: str) -> tuple[int, float]:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        index = int.from_bytes(digest[:4], "big")
        sign = 1.0 if digest[4] & 1 else -1.0
        return index, sign

    def _vector(self, text: str) -> list[float]:
        tokens = tokenize(text)
        if not tokens:
            return [0.0] * self.dimension

        features: Counter[str] = Counter(f"u:{token}" for token in tokens)
        for token in tokens:
            # Prefijo morfológico: aproxima flexiones frecuentes del español
            # (solicitar/solicitud, trabajar/trabajo, remota/remoto).
            if len(token) >= 5:
                features[f"s:{token[:6]}"] += 1
        for left, right in zip(tokens, tokens[1:], strict=False):
            features[f"b:{left}_{right}"] += 1

        vector = [0.0] * self.dimension
        for feature, count in features.items():
            index, sign = self._bucket(feature)
            if feature.startswith("u:"):
                base_weight = 1.0
            elif feature.startswith("s:"):
                base_weight = 0.35
            else:
                base_weight = 0.5
            weight = base_weight * (1.0 + math.log1p(count))
            vector[index % self.dimension] += sign * weight

        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            return vector
        return [value / norm for value in vector]

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vector(text)


class SentenceTransformerEmbedder:
    """Modelo local de sentence-transformers, cargado de forma perezosa."""

    backend = "sentence-transformers"

    def __init__(
        self,
        model_name: str,
        *,
        dimension: int = 384,
        batch_size: int = 32,
    ) -> None:
        self.model_name = model_name
        self.dimension = dimension
        self.batch_size = batch_size
        self._model: object | None = None
        self._load_lock = threading.Lock()

    def _load(self) -> object:
        if self._model is not None:
            return self._model
        with self._load_lock:
            if self._model is not None:
                return self._model
            try:
                from sentence_transformers import SentenceTransformer
            except ModuleNotFoundError as exc:  # pragma: no cover - depende del entorno
                raise EmbeddingError(
                    "sentence-transformers no está instalado. Instala "
                    "requirements-embeddings.txt o usa EMBEDDING_BACKEND=hash."
                ) from exc

            try:
                logger.info("Cargando modelo de embeddings local: %s", self.model_name)
                model = SentenceTransformer(self.model_name)
                dimension_getter = getattr(model, "get_embedding_dimension", None)
                if dimension_getter is None:  # compatibilidad con versiones antiguas
                    dimension_getter = model.get_sentence_embedding_dimension
                model_dimension = int(dimension_getter())
                if model_dimension != self.dimension:
                    raise EmbeddingError(
                        f"El modelo {self.model_name} devuelve {model_dimension} "
                        f"dimensiones; el esquema espera {self.dimension}."
                    )
            except EmbeddingError:
                raise
            except Exception as exc:  # pragma: no cover - requiere descarga real
                raise EmbeddingError(
                    f"No se pudo cargar el modelo de embeddings {self.model_name!r}: {exc}"
                ) from exc

            self._model = model
            return model

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._load()
        try:  # pragma: no cover - requiere torch y modelo descargado
            vectors = model.encode(  # type: ignore[attr-defined]
                list(texts),
                batch_size=self.batch_size,
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
            return [[float(value) for value in row] for row in vectors]
        except Exception as exc:  # pragma: no cover - depende del modelo
            raise EmbeddingError(f"Fallo al calcular embeddings: {exc}") from exc

    def embed_query(self, text: str) -> list[float]:
        vectors = self.embed_documents([text])
        if not vectors:
            raise EmbeddingError("No se pudo calcular el embedding de la consulta")
        return vectors[0]


def build_embedder(settings: Settings) -> Embedder:
    """Fábrica de embeddings según configuración."""
    backend = settings.embedding_backend.lower()
    if backend == "hash":
        return HashEmbedder(dimension=settings.embedding_dimension)
    if backend in {"sentence-transformers", "sentence_transformers", "st", "local"}:
        return SentenceTransformerEmbedder(
            settings.embedding_model,
            dimension=settings.embedding_dimension,
            batch_size=settings.embedding_batch_size,
        )
    raise ValueError(
        f"EMBEDDING_BACKEND desconocido: {settings.embedding_backend!r}. "
        "Opciones: sentence-transformers, hash."
    )
