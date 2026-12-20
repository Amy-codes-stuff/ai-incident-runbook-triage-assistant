"""CLI ingestion pipeline: data/raw/ -> chunk -> embed -> Chroma + BM25."""

from __future__ import annotations

import argparse
import pickle
from pathlib import Path

from app.chunking import Chunk, DocumentPage, chunk_pages, load_bge_token_counter
from app.config import get_settings
from app.retrieval import tokenize_for_bm25

SUPPORTED_EXTENSIONS = {".pdf", ".md", ".txt"}


def load_documents(raw_dir: Path) -> list[DocumentPage]:
    """Load PDFs via PyMuPDF (1-indexed pages) and .md/.txt via UTF-8."""
    if not raw_dir.exists():
        raise FileNotFoundError(f"Raw data directory not found: {raw_dir}")

    pages: list[DocumentPage] = []
    files = sorted(
        p for p in raw_dir.rglob("*") if p.is_file() and p.suffix.lower() in SUPPORTED_EXTENSIONS
    )
    if not files:
        raise FileNotFoundError(
            f"No supported documents ({', '.join(sorted(SUPPORTED_EXTENSIONS))}) found in {raw_dir}. "
            "Place your AWS troubleshooting PDF/MD/TXT files there first."
        )

    for file_path in files:
        rel_name = file_path.relative_to(raw_dir).as_posix()
        suffix = file_path.suffix.lower()

        if suffix == ".pdf":
            import pymupdf

            with pymupdf.open(file_path) as doc:
                for page_idx, page in enumerate(doc, start=1):
                    text = page.get_text("text").strip()
                    if text:
                        pages.append(DocumentPage(source=rel_name, page=page_idx, text=text))
        else:
            text = file_path.read_text(encoding="utf-8", errors="replace").strip()
            if text:
                pages.append(DocumentPage(source=rel_name, page=1, text=text))

    return pages


def _persist_bm25(chunks: list[Chunk], bm25_path: Path) -> None:
    from rank_bm25 import BM25Okapi

    tokenized_corpus = [tokenize_for_bm25(c.text) for c in chunks]
    bm25 = BM25Okapi(tokenized_corpus)
    payload = {
        "bm25": bm25,
        "chunks": [
            {
                "chunk_id": c.chunk_id,
                "source": c.source,
                "page": c.page,
                "chunk_index": c.chunk_index,
                "text": c.text,
                "token_count": c.token_count,
                "strategy": c.strategy,
            }
            for c in chunks
        ],
    }
    bm25_path.parent.mkdir(parents=True, exist_ok=True)
    with bm25_path.open("wb") as f:
        pickle.dump(payload, f)


def _persist_chroma(
    chunks: list[Chunk],
    *,
    chroma_dir: Path,
    collection_name: str,
    embedding_model: str,
    batch_size: int = 32,
) -> None:
    import chromadb
    from sentence_transformers import SentenceTransformer

    chroma_dir.mkdir(parents=True, exist_ok=True)
    client = chromadb.PersistentClient(path=str(chroma_dir))

    # Recreate collection cleanly so stale chunks from prior runs never linger
    existing = {c.name for c in client.list_collections()}
    if collection_name in existing:
        client.delete_collection(name=collection_name)

    collection = client.create_collection(
        name=collection_name,
        metadata={"hnsw:space": "cosine"},
    )

    model = SentenceTransformer(embedding_model)
    # Passages are NEVER prefixed with the BGE query instruction.
    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        texts = [c.text for c in batch]
        embeddings = model.encode(
            texts,
            normalize_embeddings=True,
            show_progress_bar=False,
        ).tolist()

        collection.add(
            ids=[c.chunk_id for c in batch],
            documents=texts,
            embeddings=embeddings,
            metadatas=[
                {
                    "source": c.source,
                    "page": c.page,
                    "chunk_index": c.chunk_index,
                    "token_count": c.token_count,
                    "strategy": c.strategy,
                }
                for c in batch
            ],
        )


def ingest(
    *,
    strategy: str | None = None,
    max_tokens: int | None = None,
    overlap_tokens: int | None = None,
    collection_name: str | None = None,
) -> list[Chunk]:
    settings = get_settings()
    chosen_strategy = strategy or settings.chunk_strategy
    chosen_max = max_tokens if max_tokens is not None else settings.chunk_max_tokens
    chosen_overlap = overlap_tokens if overlap_tokens is not None else settings.chunk_overlap_tokens
    chosen_collection = collection_name or settings.chroma_collection

    print(f"Loading documents from {settings.raw_data_dir} ...")
    pages = load_documents(settings.raw_data_dir)
    if not pages:
        raise RuntimeError(
            f"Loaded 0 non-empty text pages from {settings.raw_data_dir}. "
            "If your PDFs were created with 'Microsoft: Print To PDF', they contain only images "
            "with no selectable text layer. Re-save them using the browser's built-in 'Save as PDF' "
            "destination (not 'Microsoft Print to PDF'), or save them as .md/.txt files."
        )
    print(f"Loaded {len(pages)} non-empty document pages.")

    print(f"Loading tokenizer for {settings.embedding_model} ...")
    counter = load_bge_token_counter(settings.embedding_model)

    chunks = chunk_pages(
        pages,
        strategy=chosen_strategy,
        max_tokens=chosen_max,
        overlap_tokens=chosen_overlap,
        count_tokens=counter,
    )
    if not chunks:
        raise RuntimeError("No chunks produced from loaded documents.")

    token_counts = [c.token_count for c in chunks]
    print(
        f"Chunked into {len(chunks)} chunks "
        f"(strategy={chosen_strategy}, max={chosen_max}, overlap={chosen_overlap}) | "
        f"tokens min={min(token_counts)}, avg={sum(token_counts) / len(token_counts):.1f}, "
        f"max={max(token_counts)}"
    )

    print(f"Embedding & saving Chroma collection '{chosen_collection}' at {settings.chroma_dir} ...")
    _persist_chroma(
        chunks,
        chroma_dir=settings.chroma_dir,
        collection_name=chosen_collection,
        embedding_model=settings.embedding_model,
    )

    print(f"Building & saving BM25 index at {settings.bm25_path} ...")
    _persist_bm25(chunks, settings.bm25_path)

    print("Ingestion complete.")
    return chunks


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest AWS docs into ChromaDB and BM25.")
    parser.add_argument("--strategy", choices=["fixed", "heading"], default=None)
    parser.add_argument("--max-tokens", type=int, default=None)
    parser.add_argument("--overlap-tokens", type=int, default=None)
    parser.add_argument("--collection", type=str, default=None)
    args = parser.parse_args()

    ingest(
        strategy=args.strategy,
        max_tokens=args.max_tokens,
        overlap_tokens=args.overlap_tokens,
        collection_name=args.collection,
    )


if __name__ == "__main__":
    main()
