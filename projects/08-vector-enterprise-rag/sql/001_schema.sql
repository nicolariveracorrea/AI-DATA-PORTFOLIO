-- Esquema VECTOR: documentos, chunks y embeddings de 384 dimensiones.
-- Extensión pgvector; requiere permisos para CREATE EXTENSION (o provisión previa).
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS rag_documents (
    doc_id       text PRIMARY KEY,
    title        text NOT NULL,
    source_path  text NOT NULL,
    checksum     text NOT NULL,
    ingested_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS rag_chunks (
    chunk_id        text PRIMARY KEY,
    doc_id          text NOT NULL REFERENCES rag_documents(doc_id) ON DELETE CASCADE,
    chunk_index     integer NOT NULL CHECK (chunk_index >= 0),
    section         text NOT NULL DEFAULT '',
    content         text NOT NULL CHECK (content <> ''),
    content_sha256  text NOT NULL,
    embedding       vector(384) NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (doc_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS rag_chunks_doc_id_idx
    ON rag_chunks (doc_id);

-- HNSW: buena latencia y recall sin fase de entrenamiento; consume más memoria
-- que IVFFlat. `vector_cosine_ops` coincide con la similitud coseno usada por la API.
CREATE INDEX IF NOT EXISTS rag_chunks_embedding_hnsw_idx
    ON rag_chunks USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- Alternativa para corpus grandes con memoria acotada (requiere datos para
-- entrenar listas y ANALYZE). No se crea junto al índice HNSW:
-- CREATE INDEX rag_chunks_embedding_ivfflat_idx
--     ON rag_chunks USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100);

COMMENT ON TABLE rag_documents IS 'Documentos fuente indexados (políticas internas ficticias).';
COMMENT ON TABLE rag_chunks IS 'Fragmentos con embedding normalizado de 384 dimensiones.';
COMMENT ON COLUMN rag_chunks.embedding IS 'Vector pgvector; similitud coseno mediante <=>.';
