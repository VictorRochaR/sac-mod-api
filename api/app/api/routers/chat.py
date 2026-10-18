from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import ThrottledKeyDep
from app.api.providers import answer_question_uc
from app.api.schemas import ChatRequest, ChatResponse, LinkOut, SourceOut
from app.application.use_cases.chat import AnswerQuestion

router = APIRouter(prefix="/v1", tags=["chat"])


@router.post("/chat", response_model=ChatResponse)
def chat(body: ChatRequest, key: ThrottledKeyDep, uc: Annotated[AnswerQuestion, Depends(answer_question_uc)]):
    """Answers from the tenant's catalog. Callable with a public key straight from the storefront.

    `history` carries the previous turns (the API is stateless). When `handoff` is true the
    catalog did not cover the question and the client should offer a human agent.
    """
    result = uc.execute(key.tenant_id, key.id, body.question, [m.model_dump() for m in body.history])
    return ChatResponse(
        answer=result.answer,
        handoff=result.handoff,
        sources=[SourceOut(**vars(s)) for s in result.sources],
        links=[LinkOut(title=link.title, url=link.url) for link in result.links],
        cached=result.cached,
    )
