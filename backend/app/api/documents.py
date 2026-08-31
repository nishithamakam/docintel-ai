"""
Documents endpoints — list and delete the indexed corpus.

The FAISS metadata is the source of truth for what is searchable, so the
library survives a browser refresh (and a backend restart) without a
separate database.
"""
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List, Optional

from app.config import settings
from app.storage.vector_store import store

router = APIRouter()


class DocumentInfo(BaseModel):
    doc_id:      str
    filename:    str
    file_type:   str
    pages:       int
    chunks:      int
    uploaded_at: Optional[str] = None


class DocumentList(BaseModel):
    documents:    List[DocumentInfo]
    total_chunks: int


class DeleteResponse(BaseModel):
    doc_id:          str
    chunks_removed:  int
    file_removed:    bool
    message:         str


@router.get("/documents", response_model=DocumentList)
def list_documents():
    """Return every indexed document, newest first."""
    docs = store.list_docs()
    return DocumentList(
        documents    = [DocumentInfo(**d) for d in docs],
        total_chunks = sum(d["chunks"] for d in docs),
    )


@router.delete("/documents/{doc_id}", response_model=DeleteResponse)
def delete_document(doc_id: str):
    """
    Remove a document from the index and delete its uploaded file.

    Returns 404 if the document is not in the index.
    """
    source_path = store.get_doc_path(doc_id)

    removed = store.delete_doc(doc_id)
    if removed == 0:
        raise HTTPException(
            status_code=404,
            detail=f"No document with id '{doc_id}' is indexed.",
        )

    file_removed = _remove_upload(source_path) if source_path else False

    return DeleteResponse(
        doc_id         = doc_id,
        chunks_removed = removed,
        file_removed   = file_removed,
        message        = f"Removed {removed} chunk(s).",
    )


def _remove_upload(source_path: str) -> bool:
    """
    Delete an uploaded file, but only if it really sits inside the upload
    directory. The path comes from the pickled index, so it is treated as
    untrusted input rather than assumed safe.
    """
    try:
        target = Path(source_path).resolve()
        uploads = settings.upload_dir.resolve()
        if not target.is_relative_to(uploads):
            return False
        os.remove(target)
        return True
    except (OSError, ValueError):
        return False
