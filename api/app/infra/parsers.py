import csv
import io
from pathlib import PurePath

from openpyxl import load_workbook
from pypdf import PdfReader

from app.domain.errors import UnsupportedFormat


class FileDocumentParser:
    """Turns an uploaded catalog file into plain text.

    Tabular files become one paragraph per row ("coluna: valor; ..."), so each product
    stays together when the text is chunked.
    """

    def parse(self, filename: str, data: bytes) -> str:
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
        return handler(data)

    @staticmethod
    def _decode(data: bytes) -> str:
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return data.decode("latin-1")

    def _text(self, data: bytes) -> str:
        return self._decode(data)

    def _csv(self, data: bytes) -> str:
        text = self._decode(data)
        dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t") if text.strip() else csv.excel
        return self._rows_to_text(list(csv.reader(io.StringIO(text), dialect)))

    def _xlsx(self, data: bytes) -> str:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sections = []
        for sheet in workbook.worksheets:
            rows = [["" if cell is None else str(cell) for cell in row] for row in sheet.iter_rows(values_only=True)]
            sections.append(self._rows_to_text(rows))
        return "\n\n".join(filter(None, sections))

    def _pdf(self, data: bytes) -> str:
        reader = PdfReader(io.BytesIO(data))
        return "\n\n".join(filter(None, (page.extract_text() or "" for page in reader.pages)))

    @staticmethod
    def _rows_to_text(rows: list[list[str]]) -> str:
        rows = [r for r in rows if any(c.strip() for c in r)]
        if not rows:
            return ""
        header, *body = rows
        return "\n\n".join(
            "; ".join(f"{h.strip()}: {v.strip()}" for h, v in zip(header, row) if v.strip()) for row in body
        )
