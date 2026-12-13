"""Carga y chunking de documentos con LangChain.

Se preservan títulos y secciones para que cada fragmento tenga metadatos
citables (documento, sección, índice de chunk). Los identificadores son
estables para que reingestar un archivo actualice sus filas en vez de duplicar.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from langchain_text_splitters import RecursiveCharacterTextSplitter

SUPPORTED_SUFFIXES = {".md", ".markdown", ".txt"}
MAX_DOCUMENT_BYTES = 2_000_000
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")


class DocumentError(ValueError):
    """Error de lectura o validación de un documento fuente."""


@dataclass(frozen=True)
class SourceDocument:
    doc_id: str
    title: str
    source_path: str
    checksum: str
    text: str


@dataclass(frozen=True)
class DocumentChunk:
    chunk_id: str
    doc_id: str
    document: str
    source_path: str
    chunk_index: int
    section: str
    content: str
    content_sha256: str


def slugify(value: str) -> str:
    normalized = unicodedata.normalize("NFKD", value.lower())
    plain = "".join(char for char in normalized if not unicodedata.combining(char))
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")
    return slug or "documento"


def doc_id_for_path(path: Path) -> str:
    """ID estable y legible derivado del nombre del archivo."""
    return slugify(path.stem)


def _parse_frontmatter(text: str) -> tuple[str, str | None]:
    """Extrae un `title:` simple de frontmatter YAML sin dependencia de PyYAML."""
    if not text.startswith("---\n"):
        return text, None
    end = text.find("\n---", 4)
    if end == -1:
        return text, None
    block = text[4:end]
    title: str | None = None
    for line in block.splitlines():
        key, separator, value = line.partition(":")
        if separator and key.strip().lower() == "title":
            candidate = value.strip().strip("\"'")
            if candidate:
                title = candidate
    body = text[end + 4 :].lstrip("\n")
    return body, title


def _first_h1(text: str) -> str | None:
    in_fence = False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = HEADING_RE.match(line)
        if match and len(match.group(1)) == 1:
            return match.group(2).strip()
    return None


def _split_sections(text: str, fallback_title: str) -> list[tuple[str, str]]:
    """Divide por encabezados markdown conservando una ruta de sección."""
    lines = text.splitlines()
    sections: list[tuple[str, str]] = []
    stack: list[str] = []
    current_section = fallback_title
    buffer: list[str] = []
    in_fence = False

    for line in lines:
        if FENCE_RE.match(line):
            in_fence = not in_fence
        match = None if in_fence else HEADING_RE.match(line)
        if match:
            body = "\n".join(buffer).strip()
            if body:
                sections.append((current_section, body))
            buffer = []
            level = len(match.group(1))
            heading = match.group(2).strip()
            stack = stack[: max(0, level - 1)]
            stack.append(heading)
            current_section = " > ".join(part for part in stack if part)
        else:
            buffer.append(line)

    body = "\n".join(buffer).strip()
    if body:
        sections.append((current_section, body))
    if not sections and text.strip():
        sections.append((fallback_title, text.strip()))
    return sections


def _new_splitter(chunk_size: int, chunk_overlap: int) -> RecursiveCharacterTextSplitter:
    return RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        length_function=len,
        separators=["\n\n", "\n", ". ", "? ", "! ", "; ", ", ", " ", ""],
        keep_separator=True,
    )


def chunk_text(
    *,
    text: str,
    doc_id: str,
    title: str,
    source_path: str,
    chunk_size: int = 700,
    chunk_overlap: int = 100,
) -> list[DocumentChunk]:
    """Genera chunks LangChain con metadatos y tamaño acotado."""
    if chunk_size < 100:
        raise ValueError("chunk_size debe ser >= 100")
    if not 0 <= chunk_overlap < chunk_size:
        raise ValueError("chunk_overlap debe ser menor que chunk_size")

    chunks: list[DocumentChunk] = []
    seen_hashes: set[str] = set()

    for section, body in _split_sections(text, title):
        max_prefix_len = min(len(section), chunk_size // 3)
        prefix = (section[:max_prefix_len].rstrip() + "\n\n") if section else ""
        effective_size = max(60, chunk_size - len(prefix))
        effective_overlap = min(chunk_overlap, effective_size - 1)
        splitter = _new_splitter(effective_size, effective_overlap)
        split_docs = splitter.create_documents(
            [body], metadatas=[{"section": section, "source": source_path}]
        )
        for split_doc in split_docs:
            part = split_doc.page_content.strip()
            if not part:
                continue
            content = f"{prefix}{part}".strip()
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            if content_hash in seen_hashes:
                continue
            seen_hashes.add(content_hash)
            index = len(chunks)
            chunks.append(
                DocumentChunk(
                    chunk_id=f"{doc_id}:{index:03d}",
                    doc_id=doc_id,
                    document=title,
                    source_path=source_path,
                    chunk_index=index,
                    section=section,
                    content=content,
                    content_sha256=content_hash,
                )
            )
    return chunks


def read_source(path: Path, docs_root: Path) -> SourceDocument:
    """Lee un .md/.txt y calcula checksum para ingesta incremental."""
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise DocumentError(f"Extensión no soportada: {path.suffix}")
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise DocumentError(f"No se pudo leer {path.name}: {exc}") from exc
    if size > MAX_DOCUMENT_BYTES:
        raise DocumentError(
            f"{path.name} supera el límite de {MAX_DOCUMENT_BYTES} bytes"
        )
    try:
        raw = path.read_bytes()
        decoded = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise DocumentError(f"No se pudo decodificar {path.name} como UTF-8: {exc}") from exc

    decoded = decoded.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    text, frontmatter_title = _parse_frontmatter(decoded)
    title = frontmatter_title or _first_h1(text) or path.stem.replace("-", " ").title()
    try:
        relative = path.resolve().relative_to(docs_root.resolve()).as_posix()
    except ValueError as exc:
        raise DocumentError(f"{path} está fuera del directorio de documentos") from exc

    return SourceDocument(
        doc_id=doc_id_for_path(path),
        title=title.strip(),
        source_path=relative,
        checksum=hashlib.sha256(raw).hexdigest(),
        text=text,
    )
