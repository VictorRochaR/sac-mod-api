import hashlib
import math
import re


class FastEmbedEmbedder:
    """Local multilingual embeddings via ONNX; the model is downloaded on first use."""

    def __init__(self, model_name: str):
        self._model_name = model_name
        self._model = None

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(model_name=self._model_name)
        return [vector.tolist() for vector in self._model.embed(texts)]


class HashingEmbedder:
    """Deterministic bag-of-words embedder: no model download, texts sharing words are close.

    Meant for tests and offline development, not for retrieval quality.
    """

    def __init__(self, dim: int):
        self._dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self._dim
        for token in re.findall(r"\w+", text.lower()):
            bucket = int(hashlib.md5(token.encode()).hexdigest(), 16) % self._dim
            vector[bucket] += 1.0
        norm = math.sqrt(sum(v * v for v in vector)) or 1.0
        return [v / norm for v in vector]
