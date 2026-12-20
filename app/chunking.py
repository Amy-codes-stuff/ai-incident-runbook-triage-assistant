"""Plain-Python chunking strategies with strict BGE token limits."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Callable

from app.config import MAX_SAFE_CHUNK_TOKENS

TokenCountFn = Callable[[str], int]

_HEADING_RE = re.compile(
    r"^(?:#{1,6}\s+.+|[A-Z][A-Z0-9\s\-:/()]{4,80})$"
)


@dataclass(frozen=True)
class DocumentPage:
    source: str
    page: int  # 1-indexed for PDFs, 1 for plain text/markdown
    text: str


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    source: str
    page: int
    chunk_index: int
    text: str
    token_count: int
    strategy: str


def conservative_token_count(text: str) -> int:
    """Offline fallback estimator that deliberately over-counts slightly."""
    if not text or not text.strip():
        return 0
    words = len(text.split())
    char_est = len(text) / 3.5
    return int(math.ceil(max(words * 1.4, char_est)))


def load_bge_token_counter(model_name: str = "BAAI/bge-small-en-v1.5") -> TokenCountFn:
    """Use the real Hugging Face tokenizer for exact BGE token counts."""
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(model_name)

    def _count(text: str) -> int:
        if not text:
            return 0
        # add_special_tokens=True accounts for [CLS] and [SEP]
        return len(tokenizer.encode(text, add_special_tokens=True, truncation=False))

    return _count


def _split_long_unit(text: str, max_tokens: int, count_tokens: TokenCountFn) -> list[str]:
    """Break a single oversized paragraph/line into <= max_tokens word slices."""
    if count_tokens(text) <= max_tokens:
        return [text]

    words = text.split()
    pieces: list[str] = []
    current: list[str] = []

    for word in words:
        candidate = " ".join(current + [word]) if current else word
        if current and count_tokens(candidate) > max_tokens:
            pieces.append(" ".join(current))
            current = [word]
        else:
            current.append(word)

    if current:
        pieces.append(" ".join(current))
    return pieces


def _pack_units(
    units: list[str],
    max_tokens: int,
    overlap_tokens: int,
    count_tokens: TokenCountFn,
) -> list[str]:
    """Greedily pack text units into chunks <= max_tokens with trailing overlap."""
    normalized: list[str] = []
    for unit in units:
        cleaned = unit.strip()
        if not cleaned:
            continue
        normalized.extend(_split_long_unit(cleaned, max_tokens, count_tokens))

    if not normalized:
        return []

    chunks: list[str] = []
    current: list[str] = []

    for unit in normalized:
        candidate = "\n\n".join(current + [unit]) if current else unit
        if current and count_tokens(candidate) > max_tokens:
            chunks.append("\n\n".join(current))
            # Build trailing overlap from the end of the previous chunk
            overlap: list[str] = []
            if overlap_tokens > 0:
                for prev in reversed(current):
                    test_overlap = "\n\n".join([prev] + overlap) if overlap else prev
                    if count_tokens(test_overlap) <= overlap_tokens:
                        overlap.insert(0, prev)
                    else:
                        break
            # Ensure overlap + new unit still fits within max_tokens
            while overlap and count_tokens("\n\n".join(overlap + [unit])) > max_tokens:
                overlap.pop(0)
            current = overlap + [unit]
        else:
            current.append(unit)

    if current:
        chunks.append("\n\n".join(current))
    return chunks


def _split_into_paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]


def _split_into_heading_sections(text: str) -> list[str]:
    """Group lines into sections starting at Markdown or ALL-CAPS headings."""
    lines = text.splitlines()
    sections: list[str] = []
    current: list[str] = []

    for line in lines:
        stripped = line.strip()
        is_heading = bool(stripped) and bool(_HEADING_RE.match(stripped)) and len(stripped) <= 90
        if is_heading and current:
            sections.append("\n".join(current).strip())
            current = [line]
        else:
            current.append(line)

    if current:
        sections.append("\n".join(current).strip())

    # Sub-split oversized sections on paragraph boundaries while keeping content intact
    result: list[str] = []
    for section in sections:
        if section:
            result.append(section)
    return result


def chunk_pages(
    pages: list[DocumentPage],
    *,
    strategy: str = "fixed",
    max_tokens: int = 400,
    overlap_tokens: int = 60,
    count_tokens: TokenCountFn | None = None,
) -> list[Chunk]:
    """Chunk loaded document pages using 'fixed' or 'heading' strategy."""
    if max_tokens > MAX_SAFE_CHUNK_TOKENS:
        raise ValueError(
            f"max_tokens={max_tokens} exceeds MAX_SAFE_CHUNK_TOKENS={MAX_SAFE_CHUNK_TOKENS}."
        )
    if strategy not in {"fixed", "heading"}:
        raise ValueError(f"Unsupported chunk strategy: {strategy!r}. Use 'fixed' or 'heading'.")

    counter = count_tokens or conservative_token_count
    all_chunks: list[Chunk] = []

    for doc_page in pages:
        if not doc_page.text or not doc_page.text.strip():
            continue

        if strategy == "fixed":
            units = _split_into_paragraphs(doc_page.text)
            raw_chunks = _pack_units(units, max_tokens, overlap_tokens, counter)
        else:
            sections = _split_into_heading_sections(doc_page.text)
            raw_chunks = []
            for section in sections:
                if counter(section) <= max_tokens:
                    raw_chunks.append(section)
                else:
                    sub_units = _split_into_paragraphs(section)
                    raw_chunks.extend(_pack_units(sub_units, max_tokens, overlap_tokens, counter))

        for idx, text in enumerate(raw_chunks):
            tok = counter(text)
            if tok > MAX_SAFE_CHUNK_TOKENS:
                raise RuntimeError(
                    f"Guardrail violated: chunk from {doc_page.source} p.{doc_page.page} "
                    f"has {tok} tokens (> {MAX_SAFE_CHUNK_TOKENS})."
                )
            chunk_id = f"{doc_page.source}::p{doc_page.page}::c{idx}"
            all_chunks.append(
                Chunk(
                    chunk_id=chunk_id,
                    source=doc_page.source,
                    page=doc_page.page,
                    chunk_index=idx,
                    text=text,
                    token_count=tok,
                    strategy=strategy,
                )
            )

    return all_chunks
