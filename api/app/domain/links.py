import re
import unicodedata

from app.domain.entities import ProductLink, SourceRef


def _words(text: str) -> str:
    """Accent-free lowercase words separated by single spaces, so markdown and punctuation do not matter."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", plain))


def _mentions(answer_words: str, title: str) -> bool:
    full = _words(title)
    if not full:
        return False
    tokens = full.split()
    while tokens and any(c.isdigit() for c in tokens[-1]):  # "Garrafa Termica 500ml" is often written "Garrafa Termica"
        tokens.pop()
    haystack = f" {answer_words} "
    return f" {full} " in haystack or (len(" ".join(tokens)) >= 4 and f" {' '.join(tokens)} " in haystack)


def recommended_links(answer: str, sources: list[SourceRef], limit: int = 3) -> list[ProductLink]:
    """Links of the products the answer actually names, in source order, without repeats.

    Links come from the merchant's catalog, never from the model, and a product the answer does
    not mention gets none: a link is a recommendation.
    """
    answer_words = _words(answer)
    links: dict[str, ProductLink] = {}
    for source in sources:
        if source.url and source.title and source.url not in links and _mentions(answer_words, source.title):
            links[source.url] = ProductLink(source.title, source.url)
    return list(links.values())[:limit]
