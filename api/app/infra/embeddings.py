import hashlib
import math
import re
import threading


class FastEmbedEmbedder:
    """Local multilingual embeddings via ONNX; the model is downloaded on first use.

    Requests run in a thread pool, so loading is guarded by a lock: concurrent first calls
    would otherwise load (and download) the model several times at once, which fails.
    `warm_up()` loads it at startup so no request pays for it.

    `threads` caps ONNX Runtime's intra-op pool. Its default is one thread per CPU core, and with
    dozens of requests embedding at once those pools fight over the cores and burn CPU (measured:
    ~157 ms of CPU per short question). One thread per inference, parallelism across requests, is far cheaper.
    """

    def __init__(self, model_name: str, threads: int | None = 1):
        self._model_name = model_name
        self._threads = threads
        self._model = None
        self._lock = threading.Lock()

    def warm_up(self) -> None:
        self._load()

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [vector.tolist() for vector in self._load().embed(texts)]

    def _load(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    from fastembed import TextEmbedding

                    self._model = TextEmbedding(model_name=self._model_name, threads=self._threads)
        return self._model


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
