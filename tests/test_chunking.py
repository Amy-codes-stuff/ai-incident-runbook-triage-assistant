"""Offline tests for chunking strategies and BGE max-token guardrail."""

import pytest

from app.chunking import DocumentPage, chunk_pages, conservative_token_count
from app.config import MAX_SAFE_CHUNK_TOKENS


def test_fixed_chunking_respects_max_tokens():
    long_text = "\n\n".join(
        f"Paragraph {i}: " + ("EC2 security group rule allows port 22 SSH traffic. " * 12)
        for i in range(10)
    )
    pages = [DocumentPage(source="ec2-guide.pdf", page=3, text=long_text)]
    chunks = chunk_pages(pages, strategy="fixed", max_tokens=400, overlap_tokens=60)

    assert len(chunks) > 1
    assert all(c.token_count <= 400 for c in chunks)
    assert all(c.token_count <= MAX_SAFE_CHUNK_TOKENS for c in chunks)
    assert all(c.source == "ec2-guide.pdf" and c.page == 3 for c in chunks)


def test_heading_chunking_splits_sections_and_caps_oversized_section():
    text = (
        "# SSH Timeout\n\n"
        + ("Check security group inbound rules on port 22. " * 90)
        + "\n\n# IAM AccessDenied\n\n"
        "Verify the instance profile policy allows s3:GetObject."
    )
    pages = [DocumentPage(source="runbook.md", page=1, text=text)]
    chunks = chunk_pages(pages, strategy="heading", max_tokens=400, overlap_tokens=50)

    assert len(chunks) >= 2
    assert all(c.token_count <= MAX_SAFE_CHUNK_TOKENS for c in chunks)
    assert any("s3:GetObject" in c.text for c in chunks)


def test_chunk_pages_rejects_limit_above_bge_safe_cap():
    pages = [DocumentPage(source="doc.txt", page=1, text="short text")]
    with pytest.raises(ValueError, match="MAX_SAFE_CHUNK_TOKENS"):
        chunk_pages(pages, max_tokens=512)


def test_oversized_single_paragraph_is_word_sliced():
    giant = "timeout " * 1000
    pages = [DocumentPage(source="huge.txt", page=1, text=giant)]
    chunks = chunk_pages(
        pages,
        strategy="fixed",
        max_tokens=300,
        overlap_tokens=0,
        count_tokens=conservative_token_count,
    )
    assert len(chunks) > 2
    assert all(c.token_count <= 300 for c in chunks)
