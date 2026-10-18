import csv
import io
import unicodedata
from pathlib import PurePath
from urllib.parse import urlparse

from openpyxl import load_workbook
from pypdf import PdfReader

from app.domain.entities import TextBlock
from app.domain.errors import UnsupportedFormat

_TITLE_COLUMNS = {"nome", "name", "produto", "titulo", "title"}
_URL_COLUMNS = {"url", "link", "link_produto", "link_do_produto", "pagina", "href"}


def _column_key(header: str) -> str:
    plain = unicodedata.normalize("NFKD", header).encode("ascii", "ignore").decode()
    return plain.strip().lower().replace(" ", "_")


def _safe_url(value: str) -> str | None:
    """Only absolute http(s) links: the page renders them as hrefs, so `javascript:` and friends are dropped."""
    value = value.strip()
    parsed = urlparse(value)
    return value if parsed.scheme in ("http", "https") and parsed.netloc and len(value) <= 2000 else None


class FileDocumentParser:
    """Turns an uploaded catalog file into independent text blocks.

    Tabular files yield one block per row ("coluna: valor; ..."), so every product becomes its own
    chunk and retrieval returns whole products. A name column becomes the block's title and a link
    column its URL; the URL is kept out of the text so it never reaches the embeddings or the prompt.
    PDFs yield one block per page.
    """

    def parse(self, filename: str, data: bytes) -> list[TextBlock]:
        extension = PurePath(filename).suffix.lower()
        handler = {
            ".txt": self._text,
            ".md": self._text,
            ".csv": self._csv,
            ".xlsx": self._xlsx,
            ".pdf": self._pdf,
        }.get(extension)
        if handler is None:
            raise UnsupportedFormat(f"unsupported file type '{extension or filename}'")
        return [block for block in handler(data) if block.text.strip()]

    @staticmethod
    def _decode(data: bytes) -> str:
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return data.decode("latin-1")

    def _text(self, data: bytes) -> list[TextBlock]:
        return [TextBlock(self._decode(data))]

    def _csv(self, data: bytes) -> list[TextBlock]:
        text = self._decode(data)
        try:
            dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t")
        except csv.Error:  # e.g. a single column, nothing to sniff
            dialect = csv.excel
        return self._rows_to_blocks(list(csv.reader(io.StringIO(text), dialect)))

    def _xlsx(self, data: bytes) -> list[TextBlock]:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        blocks: list[TextBlock] = []
        for sheet in workbook.worksheets:
            rows = [["" if cell is None else str(cell) for cell in row] for row in sheet.iter_rows(values_only=True)]
            blocks.extend(self._rows_to_blocks(rows))
        return blocks

    def _pdf(self, data: bytes) -> list[TextBlock]:
        return [TextBlock(page.extract_text() or "") for page in PdfReader(io.BytesIO(data)).pages]

    @staticmethod
    def _rows_to_blocks(rows: list[list[str]]) -> list[TextBlock]:
        rows = [r for r in rows if any(c.strip() for c in r)]
        if not rows:
            return []
        header, *body = rows
        keys = [_column_key(h) for h in header]
        url_at = next((i for i, k in enumerate(keys) if k in _URL_COLUMNS), None)
        title_at = next((i for i, k in enumerate(keys) if k in _TITLE_COLUMNS), None)

        blocks = []
        for row in body:
            text = "; ".join(
                f"{h.strip()}: {v.strip()}" for i, (h, v) in enumerate(zip(header, row)) if v.strip() and i != url_at
            )
            title = row[title_at].strip()[:300] if title_at is not None and title_at < len(row) else None
            url = _safe_url(row[url_at]) if url_at is not None and url_at < len(row) else None
            blocks.append(TextBlock(text, title or None, url))
        return blocks
