"""
Chat endpoints — use the multi-agent orchestrator to answer questions.

Pipeline (handled by orchestrator):
    0. Condenser  → rewrites follow-ups into standalone questions
    1. Retriever  → finds relevant chunks
    2. Analyst    → extracts key facts
    3. Reporter   → writes the final answer
    4. Critic     → verifies answer faithfulness

Two endpoints over the same pipeline:
    POST /api/chat         → blocking, returns the whole result at once
    POST /api/chat/stream  → Server-Sent Events; agent steps and answer
                             tokens arrive as they are produced

The endpoints stay thin — they validate input, delegate, and shape output.
"""
import json

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import List, Optional, Dict

from app.config import settings
from app.agents.orchestrator import run_pipeline, run_pipeline_events

router = APIRouter()


# ── Request / Response models ────────────────────────────────
class Message(BaseModel):
    role: str        # 'user' or 'assistant'
    content: str


class ChatRequest(BaseModel):
    question:  str = Field(..., min_length=1, max_length=4000)
    history:   Optional[List[Message]] = []
    doc_ids:   Optional[List[str]]     = None    # filter to specific docs
    min_score: Optional[float]         = None    # defaults to settings
    top_k:     Optional[int]           = None    # defaults to settings


class SourceChunk(BaseModel):
    doc_name: str
    page:     int
    location: str = ""
    snippet:  str
    score:    float


class AgentStep(BaseModel):
    agent:      str
    icon:       str
    summary:    str
    details:    Optional[str] = None
    duration_s: float


class TrustReport(BaseModel):
    faithful: bool
    score:    float
    issues:   List[str]
    verdict:  str


class ChatResponse(BaseModel):
    answer:        str
    sources:       List[SourceChunk]
    agent_steps:   List[AgentStep]
    trust:         TrustReport
    timings:       Dict[str, float]
    chunks_found:  int
    question_used: str


def _history_dicts(req: ChatRequest) -> List[Dict]:
    return (
        [{"role": m.role, "content": m.content} for m in req.history]
        if req.history else []
    )


def _clamped(req: ChatRequest) -> Dict:
    """Keep client-supplied retrieval knobs inside sane bounds."""
    min_score = req.min_score
    if min_score is not None:
        min_score = max(0.0, min(1.0, min_score))

    top_k = req.top_k
    if top_k is not None:
        top_k = max(1, min(50, top_k))

    return {"min_score": min_score, "top_k": top_k}


# ── Blocking endpoint ─────────────────────────────────────────
@router.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    """Run the multi-agent pipeline and return the structured result."""
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    try:
        result = run_pipeline(
            question = req.question,
            history  = _history_dicts(req),
            doc_ids  = req.doc_ids,
            **_clamped(req),
        )
    except RuntimeError as e:
        # Pipeline aborted (upstream model or search failure)
        raise HTTPException(status_code=502, detail=str(e))

    return ChatResponse(
        answer        = result["answer"],
        sources       = [SourceChunk(**s) for s in result["sources"]],
        agent_steps   = [AgentStep(**s)   for s in result["agent_steps"]],
        trust         = TrustReport(**result["trust"]),
        timings       = result["timings"],
        chunks_found  = result["chunks_found"],
        question_used = result["question_used"],
    )


# ── Streaming endpoint ────────────────────────────────────────
@router.post("/chat/stream")
async def chat_stream(req: ChatRequest):
    """
    Run the pipeline and stream progress as Server-Sent Events.

    Each event is a single `data:` line holding a JSON object whose "type"
    field is one of: question, step, sources, token, answer, trust, done, error.
    """
    if not req.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    history = _history_dicts(req)
    knobs   = _clamped(req)

    def event_stream():
        try:
            for event in run_pipeline_events(
                question = req.question,
                history  = history,
                doc_ids  = req.doc_ids,
                **knobs,
            ):
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as e:
            # Never let a traceback escape into a half-written stream
            payload = {"type": "error", "message": f"Pipeline failed: {e}"}
            yield f"data: {json.dumps(payload)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # Stops nginx and friends from buffering the stream
            "X-Accel-Buffering": "no",
        },
    )
