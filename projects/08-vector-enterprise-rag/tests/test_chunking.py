from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from app.chunking import (
    DocumentError,
    chunk_text,
    doc_id_for_path,
    read_source,
    slugify,
)

LONG_BODY = " ".join(
    f"La cláusula {index} describe el procedimiento interno con detalle suficiente."
    for index in range(1, 45)
)


def test_chunk_text_respects_size_and_metadata() -> None:
    text = (
        "# Política de prueba\n\n"
        "## Vacaciones\n\n"
        f"{LONG_BODY}\n\n"
        "## Viajes\n\n"
        f"{LONG_BODY}\n"
    )
    chunks = chunk_text(
        text=text,
        doc_id="politica",
        title="Política de prueba",
        source_path="politica.md",
        chunk_size=300,
        chunk_overlap=40,
    )

    assert len(chunks) >= 4
    assert all(len(chunk.content) <= 300 for chunk in chunks)
    assert {chunk.section for chunk in chunks} == {
        "Política de prueba > Vacaciones",
        "Política de prueba > Viajes",
    }
    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    assert all(chunk.chunk_id == f"politica:{index:03d}" for index, chunk in enumerate(chunks))
    assert all(chunk.content.startswith(chunk.section) for chunk in chunks)
    assert all(chunk.content_sha256 == hashlib.sha256(chunk.content.encode()).hexdigest()
               for chunk in chunks)
    assert all(chunk.document == "Política de prueba" for chunk in chunks)


def test_chunk_text_is_deterministic() -> None:
    kwargs = dict(
        text="# T\n\n## A\n\n" + LONG_BODY,
        doc_id="t",
        title="T",
        source_path="t.md",
        chunk_size=250,
        chunk_overlap=30,
    )
    assert chunk_text(**kwargs) == chunk_text(**kwargs)


def test_chunk_text_plain_txt_and_empty() -> None:
    chunks = chunk_text(
        text=LONG_BODY,
        doc_id="nota",
        title="Nota interna",
        source_path="nota.txt",
        chunk_size=300,
        chunk_overlap=30,
    )
    assert chunks
    assert all(chunk.section == "Nota interna" for chunk in chunks)
    assert chunk_text(
        text="   \n\n",
        doc_id="vacio",
        title="Vacío",
        source_path="vacio.md",
        chunk_size=300,
        chunk_overlap=30,
    ) == []


def test_chunk_text_ignores_headings_inside_fences() -> None:
    text = "# Doc\n\n```\n# no es sección\ncontenido\n```\n\n## Real\n\n" + LONG_BODY
    chunks = chunk_text(
        text=text,
        doc_id="doc",
        title="Doc",
        source_path="doc.md",
        chunk_size=400,
        chunk_overlap=20,
    )
    assert all("no es sección" not in chunk.section for chunk in chunks)
    assert any(chunk.section.endswith("Real") for chunk in chunks)


def test_chunk_text_rejects_invalid_parameters() -> None:
    with pytest.raises(ValueError):
        chunk_text(
            text="x",
            doc_id="x",
            title="X",
            source_path="x.md",
            chunk_size=50,
            chunk_overlap=0,
        )
    with pytest.raises(ValueError):
        chunk_text(
            text="x",
            doc_id="x",
            title="X",
            source_path="x.md",
            chunk_size=200,
            chunk_overlap=200,
        )


def test_read_source_frontmatter_and_relative_path(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    path = docs / "Mi Política.md"
    path.write_text(
        "---\ntitle: Política de ejemplo\n---\n\n# Encabezado\n\nContenido.",
        encoding="utf-8",
    )
    source = read_source(path, docs)
    assert source.title == "Política de ejemplo"
    assert source.doc_id == "mi-politica"
    assert source.source_path == "Mi Política.md"
    assert source.checksum == hashlib.sha256(path.read_bytes()).hexdigest()
    assert "Encabezado" in source.text
    assert "title:" not in source.text


def test_read_source_rejects_unsupported_or_escaping_paths(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    txt = docs / "nota.txt"
    txt.write_text("hola", encoding="utf-8")
    assert read_source(txt, docs).source_path == "nota.txt"

    pdf = docs / "archivo.pdf"
    pdf.write_text("no", encoding="utf-8")
    with pytest.raises(DocumentError):
        read_source(pdf, docs)

    outside = tmp_path / "fuera.md"
    outside.write_text("# Fuera", encoding="utf-8")
    with pytest.raises(DocumentError):
        read_source(outside, docs)


def test_slug_and_doc_id() -> None:
    assert slugify("Política de Vacaciones (2026)") == "politica-de-vacaciones-2026"
    assert slugify("***") == "documento"
    assert doc_id_for_path(Path("01 Vacaciones.MD")) == "01-vacaciones"
