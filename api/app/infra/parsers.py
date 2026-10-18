import csv
import io
from pathlib import PurePath

from openpyxl import load_workbook
from pypdf import PdfReader

from app.domain.errors import UnsupportedFormat


class FileDocumentParser:
    """Turns an uploaded catalog file into independent text blocks.

    Tabular files yield one block per row ("coluna: valor; ..."), so every product becomes
    its own chunk and retrieval returns whole products. PDFs yield one block per page.
    """

    def parse(self, filename: str, data: bytes) -> list[str]:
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
        return [block for block in handler(data) if block.strip()]

    @staticmethod
    def _decode(data: bytes) -> str:
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return data.decode("latin-1")

    def _text(self, data: bytes) -> list[str]:
        return [self._decode(data)]

    def _csv(self, data: bytes) -> list[str]:
        text = self._decode(data)
        try:
            dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t")
        except csv.Error:  # e.g. a single column, nothing to sniff
            dialect = csv.excel
        return self._rows_to_blocks(list(csv.reader(io.StringIO(text), dialect)))

    def _xlsx(self, data: bytes) -> list[str]:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        blocks: list[str] = []
        for sheet in workbook.worksheets:
            rows = [["" if cell is None else str(cell) for cell in row] for row in sheet.iter_rows(values_only=True)]
            blocks.extend(self._rows_to_blocks(rows))
        return blocks

    def _pdf(self, data: bytes) -> list[str]:
        return [page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages]

    @staticmethod
    def _rows_to_blocks(rows: list[list[str]]) -> list[str]:
        rows = [r for r in rows if any(c.strip() for c in r)]
        if not rows:
            return []
        header, *body = rows
        return ["; ".join(f"{h.strip()}: {v.strip()}" for h, v in zip(header, row) if v.strip()) for row in body]
