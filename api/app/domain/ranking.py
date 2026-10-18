from collections.abc import Hashable, Sequence
from typing import TypeVar

K = TypeVar("K", bound=Hashable)


def reciprocal_rank_fusion(rankings: Sequence[Sequence[K]], k: int = 60) -> list[K]:
    """Merge several best-first rankings into one (Cormack et al., 2009).

    An item scores sum(1 / (k + rank)) over the rankings that contain it, so something both
    methods rank well beats something only one of them loves, and no score scaling is needed.
    """
    scores: dict[K, float] = {}
    for ranking in rankings:
        for position, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + position)
    return sorted(scores, key=lambda item: scores[item], reverse=True)
