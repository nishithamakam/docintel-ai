"""
Retriever Agent — finds relevant document chunks for a question.

Job:
    Given a question, return the top-k most semantically similar
    chunks from the FAISS vector store.

This is the "search brain" of the system.
"""
from typing import List, Dict, Optional
from app.config import settings
from app.ingestion.embedder import embed_texts
from app.storage.vector_store import store


def retrieve(
    question: str,
    k: Optional[int] = None,
    doc_ids: Optional[List[str]] = None,
    min_score: Optional[float] = None,
) -> List[Dict]:
    """
    Retrieve relevant chunks for a question.

    Args:
        question:   the user's question
        k:          number of chunks to return
        doc_ids:    optional list of doc IDs to restrict search to
        min_score:  minimum cosine similarity threshold

    Returns:
        List of chunk dicts, each with: doc_id, doc_name,
        page_number, text, score
    """
    # Fall back to the configured defaults rather than magic numbers
    if k is None:
        k = settings.top_k
    if min_score is None:
        min_score = settings.min_score

    # Step 1: Embed the question into a vector
    query_vector = embed_texts([question])

    # Step 2: Search FAISS for similar chunks
    chunks = store.search(
        query_vector,
        k=k,
        doc_ids=doc_ids,
        min_score=min_score,
    )

    return chunks
