from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile, status

from app.api.deps import AdminKeyDep
from app.api.providers import delete_document_uc, get_document_uc, ingest_uc, list_documents_uc, search_uc
from app.api.schemas import DocumentOut, SearchHitOut, SearchRequest
from app.application.use_cases.documents import DeleteDocument, GetDocument, IngestDocument, ListDocuments
from app.application.use_cases.search import SearchCatalog

router = APIRouter(prefix="/v1", tags=["catalog"])


@router.post("/documents", response_model=DocumentOut, status_code=status.HTTP_201_CREATED)
def upload_document(
    request: Request,
    key: AdminKeyDep,
    uc: Annotated[IngestDocument, Depends(ingest_uc)],
    file: Annotated[UploadFile, File(description="txt, md, csv, xlsx or pdf")],
):
    """Parses, chunks and embeds the file. Uploading an existing filename replaces it."""
    # Read one byte past the limit so an oversized upload is rejected without buffering all of it.
    data = file.file.read(request.app.state.settings.max_upload_bytes + 1)
    return uc.execute(key.tenant_id, file.filename or "upload", file.content_type or "", data)


@router.get("/documents", response_model=list[DocumentOut])
def list_documents(key: AdminKeyDep, uc: Annotated[ListDocuments, Depends(list_documents_uc)]):
    return uc.execute(key.tenant_id)


@router.get("/documents/{document_id}", response_model=DocumentOut)
def get_document(document_id: UUID, key: AdminKeyDep, uc: Annotated[GetDocument, Depends(get_document_uc)]):
    return uc.execute(key.tenant_id, document_id)


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: UUID, key: AdminKeyDep, uc: Annotated[DeleteDocument, Depends(delete_document_uc)]
):
    uc.execute(key.tenant_id, document_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/search", response_model=list[SearchHitOut])
def search(body: SearchRequest, key: AdminKeyDep, uc: Annotated[SearchCatalog, Depends(search_uc)]):
    """Raw semantic retrieval over the tenant's catalog; useful to inspect what the RAG sees."""
    return [
        SearchHitOut(
            document_id=h.chunk.document_id,
            filename=h.filename,
            position=h.chunk.position,
            content=h.chunk.content,
            score=h.score,
            title=h.chunk.title,
            url=h.chunk.url,
        )
        for h in uc.execute(key.tenant_id, body.query, body.limit)
    ]
