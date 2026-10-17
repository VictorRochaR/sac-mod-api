import pytest

from app.domain.chunking import chunk_text


def test_packs_paragraphs_up_to_size():
    text = "aaa\n\nbbb\n\nccc"
    assert chunk_text(text, size=8, overlap=0) == ["aaa\n\nbbb", "ccc"]


def test_splits_long_paragraph_with_overlap():
    chunks = chunk_text("0123456789", size=6, overlap=2)
    assert chunks == ["012345", "456789"]


def test_ignores_blank_input():
    assert chunk_text("  \n\n \n", size=10, overlap=0) == []


def test_rejects_invalid_overlap():
    with pytest.raises(ValueError):
        chunk_text("x", size=5, overlap=5)
