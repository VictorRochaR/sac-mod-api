import io
import sys
import types

import pytest
from openpyxl import Workbook

from app.domain.errors import UnsupportedFormat
from app.infra.embeddings import FastEmbedEmbedder, HashingEmbedder
from app.infra.parsers import FileDocumentParser

block_parser = FileDocumentParser()


class _TextOnly:
    """Most tests only care about each block's text; test_links.py covers titles and URLs."""

    def parse(self, filename: str, data: bytes) -> list[str]:
        return [block.text for block in block_parser.parse(filename, data)]


parser = _TextOnly()


def minimal_pdf(*page_texts: str) -> bytes:
    """Smallest valid PDF with one text line per page."""
    objects = ["<</Type/Catalog/Pages 2 0 R>>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(page_texts)))
    objects.append(f"<</Type/Pages/Kids[{kids}]/Count {len(page_texts)}>>")
    font_id = 3 + 2 * len(page_texts)
    for i, text in enumerate(page_texts):
        stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET"
        objects.append(
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]/Contents {4 + 2 * i} 0 R"
            f"/Resources<</Font<</F1 {font_id} 0 R>>>>>>"
        )
        objects.append(f"<</Length {len(stream)}>>\nstream\n{stream}\nendstream")
    objects.append("<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>")

    out = b"%PDF-1.4\n"
    offsets = []
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{obj}\nendobj\n".encode()
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    out += f"trailer\n<</Size {len(objects) + 1}/Root 1 0 R>>\nstartxref\n{xref_at}\n%%EOF".encode()
    return out


def test_csv_yields_one_block_per_row():
    blocks = parser.parse("c.csv", b"nome,preco\nTenis,299\nMochila,189\n,\n")
    assert blocks == ["nome: Tenis; preco: 299", "nome: Mochila; preco: 189"]


def test_csv_with_semicolons_and_latin1_encoding():
    data = "nome;descrição\nGarrafa;térmica\n".encode("latin-1")
    assert parser.parse("c.csv", data) == ["nome: Garrafa; descrição: térmica"]


def test_single_column_csv_does_not_break_dialect_sniffing():
    assert parser.parse("c.csv", b"nome\nTenis\nMochila\n") == ["nome: Tenis", "nome: Mochila"]


def test_xlsx_yields_one_block_per_row_across_sheets():
    workbook = Workbook()
    workbook.active.append(["nome", "preco"])
    workbook.active.append(["Tenis", 299.9])
    second = workbook.create_sheet()
    second.append(["item", "cor"])
    second.append(["Mochila", None])
    buffer = io.BytesIO()
    workbook.save(buffer)

    assert parser.parse("c.xlsx", buffer.getvalue()) == ["nome: Tenis; preco: 299.9", "item: Mochila"]


def test_pdf_yields_one_block_per_page():
    blocks = parser.parse("manual.pdf", minimal_pdf("Mochila impermeavel", "Garrafa termica"))
    assert [b.strip() for b in blocks] == ["Mochila impermeavel", "Garrafa termica"]


def test_text_file_is_a_single_block_and_blank_files_yield_nothing():
    assert parser.parse("a.md", "# Troca\n\nAte 7 dias".encode()) == ["# Troca\n\nAte 7 dias"]
    assert parser.parse("a.txt", b"  \n ") == []


def test_unsupported_extension():
    with pytest.raises(UnsupportedFormat):
        parser.parse("virus.exe", b"x")


def test_hashing_embedder_is_deterministic_and_normalized():
    embedder = HashingEmbedder(16)
    [a1, b] = embedder.embed(["mochila azul", "garrafa"])
    [a2] = embedder.embed(["mochila azul"])
    assert a1 == a2 and a1 != b
    assert sum(v * v for v in a1) == pytest.approx(1.0)
    assert embedder.embed([""])[0] == [0.0] * 16


def test_fastembed_loads_the_model_once_even_with_concurrent_first_calls(monkeypatch):
    """Regression: concurrent first requests used to load the model several times and crash."""
    import threading
    import time

    loads = []

    class Vector(list):
        def tolist(self):
            return list(self)

    class SlowTextEmbedding:
        def __init__(self, model_name, threads):
            loads.append(model_name)
            time.sleep(0.1)

        def embed(self, texts):
            return (Vector([1.0]) for _ in texts)

    monkeypatch.setitem(sys.modules, "fastembed", types.SimpleNamespace(TextEmbedding=SlowTextEmbedding))
    embedder = FastEmbedEmbedder("modelo-x")

    threads = [threading.Thread(target=embedder.embed, args=(["a"],)) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]

    assert loads == ["modelo-x"]


def test_warm_up_loads_the_model_without_embedding_anything(monkeypatch):
    loads = []
    monkeypatch.setitem(
        sys.modules,
        "fastembed",
        types.SimpleNamespace(TextEmbedding=lambda model_name, threads: loads.append((model_name, threads)) or object()),
    )
    FastEmbedEmbedder("modelo-y", threads=2).warm_up()
    assert loads == [("modelo-y", 2)]  # the ONNX thread cap reaches the model


def test_fastembed_embedder_loads_model_once_and_converts_vectors(monkeypatch):
    loaded = []

    class FakeVector:
        def __init__(self, values):
            self._values = values

        def tolist(self):
            return self._values

    class FakeTextEmbedding:
        def __init__(self, model_name, threads):
            loaded.append(model_name)

        def embed(self, texts):
            return (FakeVector([float(len(t))]) for t in texts)

    monkeypatch.setitem(sys.modules, "fastembed", types.SimpleNamespace(TextEmbedding=FakeTextEmbedding))
    embedder = FastEmbedEmbedder("modelo-x")

    assert embedder.embed(["abc", "de"]) == [[3.0], [2.0]]
    embedder.embed(["f"])
    assert loaded == ["modelo-x"]
