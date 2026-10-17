def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    """Split text into chunks of at most `size` chars, preferring paragraph boundaries.

    Paragraphs are packed together while they fit. A paragraph longer than `size`
    is cut into windows that share `overlap` chars with their neighbour.
    """
    if size <= 0:
        raise ValueError("size must be positive")
    if not 0 <= overlap < size:
        raise ValueError("overlap must be in [0, size)")

    paragraphs = [p.strip() for p in text.replace("\r\n", "\n").split("\n\n")]
    chunks: list[str] = []
    current = ""

    for paragraph in filter(None, paragraphs):
        if len(paragraph) > size:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_window(paragraph, size, overlap))
            continue
        candidate = f"{current}\n\n{paragraph}" if current else paragraph
        if len(candidate) <= size:
            current = candidate
        else:
            chunks.append(current)
            current = paragraph

    if current:
        chunks.append(current)
    return chunks


def _window(text: str, size: int, overlap: int) -> list[str]:
    step = size - overlap
    windows = []
    for start in range(0, len(text), step):
        windows.append(text[start : start + size].strip())
        if start + size >= len(text):
            break
    return [w for w in windows if w]
