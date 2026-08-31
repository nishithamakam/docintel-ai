"""
Vector Store — FAISS-based storage and retrieval.
Stores normalized embeddings + metadata, persists to disk.

The index is flat (IndexFlatIP), so vectors can be reconstructed and the
index rebuilt when a document is deleted. All mutating operations are
guarded by a lock because FastAPI runs sync endpoints in a threadpool.
"""
import hashlib
import logging
import pickle
import threading

import faiss
import numpy as np
from typing import List, Dict, Optional

from app.config import settings

# ── Paths ────────────────────────────────────────────────────────────────────
INDEX_DIR  = settings.index_dir
INDEX_PATH = INDEX_DIR / "index.faiss"
META_PATH  = INDEX_DIR / "meta.pkl"

INDEX_DIR.mkdir(parents=True, exist_ok=True)

# ── Dimension of text-embedding-3-small ──────────────────────────────────────
EMBEDDING_DIM = 1536

# Messages stay ASCII: a Windows console defaults to cp1252 and raises
# UnicodeEncodeError on emoji, which would kill startup at import time.
logger = logging.getLogger(__name__)


def file_hash(path) -> str:
    """SHA-256 of a file's contents — used to detect duplicate uploads."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


class VectorStore:
    """
    Wraps a FAISS flat index with aligned metadata.
    Supports add, search (with optional doc_id filter + score threshold),
    per-document listing and deletion, and disk persistence.
    """

    def __init__(self):
        self._lock = threading.Lock()

        if INDEX_PATH.exists() and META_PATH.exists():
            logger.info("Loading existing index from %s", INDEX_PATH)
            self.index = faiss.read_index(str(INDEX_PATH))
            with open(META_PATH, "rb") as f:
                self.metadata = pickle.load(f)
            logger.info("Loaded %d chunks", len(self.metadata))
        else:
            logger.info("Creating new FAISS index")
            self.index = faiss.IndexFlatIP(EMBEDDING_DIM)
            self.metadata: List[Dict] = []

    # ── Add ──────────────────────────────────────────────────────────────────
    def add(self, embeddings: np.ndarray, metadata: List[Dict]) -> None:
        """
        Add embeddings + aligned metadata to the store.

        Args:
            embeddings: float32 array of shape (n, EMBEDDING_DIM)
            metadata:   list of n dicts (one per chunk)
        """
        if len(embeddings) == 0:
            return

        if len(embeddings) != len(metadata):
            raise ValueError(
                f"embeddings/metadata length mismatch: "
                f"{len(embeddings)} vs {len(metadata)}"
            )

        vecs = embeddings.astype("float32")
        faiss.normalize_L2(vecs)

        with self._lock:
            self.index.add(vecs)
            self.metadata.extend(metadata)
            self._save()

        logger.info("Added %d chunks. Total chunks: %d",
                    len(embeddings), len(self.metadata))

    # ── Search ───────────────────────────────────────────────────────────────
    def search(
        self,
        query_vec: np.ndarray,
        k: int = 5,
        doc_ids: Optional[List[str]] = None,
        min_score: float = 0.0,
    ) -> List[Dict]:
        """
        Find the top-k most similar chunks to a query vector.

        Args:
            query_vec:  float32 array of shape (1, EMBEDDING_DIM)
            k:          number of results to return (after filtering)
            doc_ids:    optional list of doc IDs to restrict search to;
                        if None, searches across all documents
            min_score:  minimum cosine similarity score (0-1);
                        chunks below this threshold are dropped

        Returns:
            List of metadata dicts with an added 'score' field,
            sorted by descending relevance.
        """
        if self.index.ntotal == 0:
            return []

        query_vec = query_vec.astype("float32")
        faiss.normalize_L2(query_vec)

        # Over-fetch so filters do not leave us short. When restricted to a
        # subset of docs the matches may be spread thin, so fetch generously.
        fetch_k = min(max(k * 5, k) if doc_ids else k, self.index.ntotal)
        scores, idxs = self.index.search(query_vec, fetch_k)

        results = []
        for score, idx in zip(scores[0], idxs[0]):
            if idx == -1:
                continue

            meta = dict(self.metadata[idx])
            meta["score"] = float(score)

            # Filter 1: restrict to selected docs
            if doc_ids and meta.get("doc_id") not in doc_ids:
                continue

            # Filter 2: drop weak matches
            if meta["score"] < min_score:
                continue

            results.append(meta)

            if len(results) >= k:
                break

        return results

    # ── Document registry ────────────────────────────────────────────────────
    def list_docs(self) -> List[Dict]:
        """
        Summarize the indexed corpus, one row per document.

        Returns the same shape the upload endpoint returns, so the frontend
        can render a restored library identically to a fresh upload.
        """
        docs: Dict[str, Dict] = {}

        for meta in self.metadata:
            doc_id = meta.get("doc_id")
            if not doc_id:
                continue

            entry = docs.get(doc_id)
            if entry is None:
                entry = {
                    "doc_id":        doc_id,
                    "filename":      meta.get("doc_name", "unknown"),
                    "file_type":     meta.get("file_type", "Unknown"),
                    "uploaded_at":   meta.get("uploaded_at"),
                    "chunks":        0,
                    "_page_numbers": set(),
                }
                docs[doc_id] = entry

            entry["chunks"] += 1
            page = meta.get("page_number")
            if page is not None:
                entry["_page_numbers"].add(page)

        out = []
        for entry in docs.values():
            entry["pages"] = len(entry.pop("_page_numbers"))
            out.append(entry)

        # Newest first; docs predating the uploaded_at field sort last
        out.sort(key=lambda d: d.get("uploaded_at") or "", reverse=True)
        return out

    def find_doc_by_hash(self, content_hash: str) -> Optional[str]:
        """Return the doc_id already indexed for this file hash, if any."""
        if not content_hash:
            return None
        for meta in self.metadata:
            if meta.get("content_hash") == content_hash:
                return meta.get("doc_id")
        return None

    def get_doc_path(self, doc_id: str) -> Optional[str]:
        """Return the on-disk path recorded for a document, if known."""
        for meta in self.metadata:
            if meta.get("doc_id") == doc_id:
                return meta.get("source_path")
        return None

    # ── Delete ───────────────────────────────────────────────────────────────
    def delete_doc(self, doc_id: str) -> int:
        """
        Remove every chunk belonging to a document.

        A flat index has no in-place removal that keeps our metadata list
        aligned, so we reconstruct the surviving vectors and rebuild.

        Returns the number of chunks removed.
        """
        with self._lock:
            keep = [i for i, m in enumerate(self.metadata)
                    if m.get("doc_id") != doc_id]
            removed = len(self.metadata) - len(keep)

            if removed == 0:
                return 0

            if keep:
                # reconstruct_n gives us every stored vector; select the keepers
                all_vecs = self.index.reconstruct_n(0, self.index.ntotal)
                kept_vecs = np.asarray(all_vecs, dtype="float32")[keep]
            else:
                kept_vecs = np.zeros((0, EMBEDDING_DIM), dtype="float32")

            new_index = faiss.IndexFlatIP(EMBEDDING_DIM)
            if len(kept_vecs):
                # Already normalized on the way in — this is a no-op safeguard
                faiss.normalize_L2(kept_vecs)
                new_index.add(kept_vecs)

            self.index = new_index
            self.metadata = [self.metadata[i] for i in keep]
            self._save()

        logger.info("Removed %d chunks for doc %s. Total chunks: %d",
                    removed, doc_id, len(self.metadata))
        return removed

    # ── Persist ──────────────────────────────────────────────────────────────
    def _save(self) -> None:
        """Write index and metadata to disk. Caller must hold the lock."""
        faiss.write_index(self.index, str(INDEX_PATH))
        with open(META_PATH, "wb") as f:
            pickle.dump(self.metadata, f)


# Singleton — imported everywhere
store = VectorStore()
