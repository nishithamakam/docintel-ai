"""
Upload endpoint — accepts many file types, runs ingestion pipeline.
Supports: PDF, Word, PowerPoint, and plain-text formats.

Safety notes:
    - The client-supplied filename is sanitized before it touches the
      filesystem (never trust it for path construction).
    - The upload is streamed to disk with a hard size cap so a large
      request cannot fill the volume.
    - Re-uploading an identical file is detected by content hash and
      returns the existing document instead of duplicating every chunk.
"""
import os
import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, UploadFile, File, HTTPException
from pydantic import BaseModel

from app.config import settings
from app.ingestion.pdf_parser  import parse_pdf
from app.ingestion.docx_parser import parse_docx
from app.ingestion.text_parser import parse_text_file, parse_pptx
from app.ingestion.chunker     import chunk_pages
from app.ingestion.embedder    import embed_texts
from app.storage.vector_store  import store, file_hash

router = APIRouter()

# Map extensions to parser type
PDF_EXTS  = {".pdf"}
DOCX_EXTS = {".docx", ".doc"}
PPTX_EXTS = {".pptx", ".ppt"}
TEXT_EXTS = {".txt", ".md", ".csv", ".json", ".log", ".py",
             ".js", ".html", ".xml", ".yaml", ".yml", ".rtf"}

# Anything outside this set is replaced with an underscore
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._ ()\[\]&+,'-]")

# Streamed to disk in 1 MB blocks
_COPY_BLOCK = 1024 * 1024


class UploadResponse(BaseModel):
    doc_id:      str
    filename:    str
    file_type:   str
    pages:       int
    chunks:      int
    message:     str
    duplicate:   bool = False
    uploaded_at: str | None = None


def safe_filename(raw: str) -> str:
    """
    Reduce a client-supplied filename to a bare, filesystem-safe basename.

    Strips any directory components (defeats ../ traversal and absolute
    paths, including Windows-style backslashes), removes unusual characters,
    and caps the length.
    """
    # Normalize separators, then take only the final component
    name = raw.replace("\\", "/").split("/")[-1]
    name = _SAFE_NAME.sub("_", name).strip(". ")

    if not name:
        name = "upload"

    # Leave room for the doc_id prefix within typical path limits
    if len(name) > 120:
        stem, ext = os.path.splitext(name)
        name = stem[: 120 - len(ext)] + ext

    return name


@router.post("/upload", response_model=UploadResponse)
async def upload_file(file: UploadFile = File(...)):
    original_name = file.filename or ""
    filename = safe_filename(original_name)
    ext = os.path.splitext(filename)[1].lower()

    # Determine parser
    if ext in PDF_EXTS:
        file_type = "PDF"
    elif ext in DOCX_EXTS:
        file_type = "Word"
    elif ext in PPTX_EXTS:
        file_type = "PowerPoint"
    elif ext in TEXT_EXTS:
        file_type = "Text"
    else:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ext}'. Supported: PDF, Word, "
                   f"PowerPoint, and text files (.txt, .md, .csv, .json, etc.)",
        )

    # Save to disk, enforcing the size cap as we stream
    doc_id    = str(uuid.uuid4())[:8]
    save_dir  = settings.upload_dir
    save_dir.mkdir(parents=True, exist_ok=True)
    save_path = save_dir / f"{doc_id}_{filename}"

    written = 0
    try:
        with open(save_path, "wb") as out:
            while True:
                block = await file.read(_COPY_BLOCK)
                if not block:
                    break
                written += len(block)
                if written > settings.max_upload_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds the {settings.max_upload_mb} MB limit.",
                    )
                out.write(block)
    except HTTPException:
        _discard(save_path)
        raise
    except Exception as e:
        _discard(save_path)
        raise HTTPException(status_code=500, detail=f"Failed to save file: {e}")

    if written == 0:
        _discard(save_path)
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    # Skip re-ingesting a file we already have, byte for byte
    content_hash = file_hash(save_path)
    existing_id  = store.find_doc_by_hash(content_hash)
    if existing_id:
        _discard(save_path)
        existing = next(
            (d for d in store.list_docs() if d["doc_id"] == existing_id), None
        )
        return UploadResponse(
            doc_id      = existing_id,
            filename    = existing["filename"] if existing else filename,
            file_type   = existing["file_type"] if existing else file_type,
            pages       = existing["pages"] if existing else 0,
            chunks      = existing["chunks"] if existing else 0,
            message     = "This file is already in your library — reusing it.",
            duplicate   = True,
            uploaded_at = existing.get("uploaded_at") if existing else None,
        )

    # Parse
    try:
        if file_type == "PDF":
            pages = parse_pdf(str(save_path))
        elif file_type == "Word":
            pages = parse_docx(str(save_path))
        elif file_type == "PowerPoint":
            pages = parse_pptx(str(save_path))
        else:
            pages = parse_text_file(str(save_path))
    except Exception as e:
        _discard(save_path)
        raise HTTPException(status_code=500, detail=f"Failed to parse file: {e}")

    if not pages:
        _discard(save_path)
        raise HTTPException(status_code=400, detail="Document appears to be empty.")

    # Chunk
    chunks = chunk_pages(pages, doc_id=doc_id, doc_name=filename)
    if not chunks:
        _discard(save_path)
        raise HTTPException(
            status_code=400,
            detail="No text content found in document. If this is a scanned "
                   "PDF it has no extractable text layer.",
        )

    # Stamp document-level metadata onto every chunk so the library view and
    # dedupe check can be answered from the index alone.
    uploaded_at = datetime.now(timezone.utc).isoformat()
    for c in chunks:
        c["file_type"]    = file_type
        c["uploaded_at"]  = uploaded_at
        c["content_hash"] = content_hash
        c["source_path"]  = str(save_path)

    # Embed + store
    try:
        texts = [c["text"] for c in chunks]
        embeddings = embed_texts(texts)
    except Exception as e:
        _discard(save_path)
        raise HTTPException(
            status_code=502,
            detail=f"Failed to generate embeddings: {e}",
        )

    if len(embeddings) != len(chunks):
        _discard(save_path)
        raise HTTPException(
            status_code=502,
            detail="Embedding service returned an unexpected number of vectors.",
        )

    try:
        store.add(embeddings, chunks)
    except Exception as e:
        _discard(save_path)
        raise HTTPException(status_code=500, detail=f"Failed to index document: {e}")

    return UploadResponse(
        doc_id      = doc_id,
        filename    = filename,
        file_type   = file_type,
        pages       = len(pages),
        chunks      = len(chunks),
        message     = f"Successfully processed {filename}",
        uploaded_at = uploaded_at,
    )


def _discard(path) -> None:
    """Remove a partially-processed upload, ignoring cleanup errors."""
    try:
        os.remove(path)
    except OSError:
        pass
