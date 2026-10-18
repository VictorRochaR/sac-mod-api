from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.deps import (
    AdminKeyDep,
    AnyKeyDep,
    ThrottledKeyDep,
    decide_review_uc,
    erase_review_uc,
    list_reviews_uc,
    submit_review_uc,
)
from app.api.schemas import ReviewDecision, ReviewDetailOut, ReviewIn, ReviewOut
from app.application.use_cases.privacy import EraseReview
from app.application.use_cases.reviews import DecideReview, ListReviews, SubmitReview
from app.domain.entities import KeyScope, ReviewStatus

router = APIRouter(prefix="/v1/reviews", tags=["reviews"])


@router.post("", response_model=ReviewOut, status_code=status.HTTP_201_CREATED)
def submit_review(body: ReviewIn, key: ThrottledKeyDep, uc: Annotated[SubmitReview, Depends(submit_review_uc)]):
    """Moderates a review. `status` is `approved` (published) or `pending_review` (held for a human)."""
    return uc.execute(key.tenant_id, key.id, body.text, body.product_id, body.author_name, body.rating)


@router.get("", response_model=list[ReviewDetailOut] | list[ReviewOut])
def list_reviews(
    key: AnyKeyDep,
    uc: Annotated[ListReviews, Depends(list_reviews_uc)],
    status_filter: Annotated[ReviewStatus | None, Query(alias="status")] = None,
    product_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Public keys only ever see approved reviews; admin keys can filter by any status."""
    if key.scope is KeyScope.PUBLIC:
        reviews = uc.execute(key.tenant_id, ReviewStatus.APPROVED, product_id, limit, offset)
        return [ReviewOut.model_validate(r) for r in reviews]
    reviews = uc.execute(key.tenant_id, status_filter, product_id, limit, offset)
    return [ReviewDetailOut.model_validate(r, from_attributes=True) for r in reviews]


@router.delete("/{review_id}", status_code=status.HTTP_204_NO_CONTENT)
def erase_review(review_id: UUID, key: AdminKeyDep, uc: Annotated[EraseReview, Depends(erase_review_uc)]):
    """Right to erasure: permanently deletes a review and the author name stored with it."""
    uc.execute(key.tenant_id, review_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{review_id}/decision", response_model=ReviewDetailOut)
def decide_review(
    review_id: UUID, body: ReviewDecision, key: AdminKeyDep, uc: Annotated[DecideReview, Depends(decide_review_uc)]
):
    """A human resolves a review that was held as `pending_review`."""
    return uc.execute(key.tenant_id, review_id, approve=body.decision == "approve")
