"""
Orchestrator — runs the multi-agent pipeline.
0. Condenser (follow-ups only) → 1. Retriever → 2. Analyst
                                → 3. Reporter → 4. Critic

The pipeline is written once, as a generator that emits events
(`run_pipeline_events`). Streaming callers forward those events to the
browser as they arrive; the blocking caller (`run_pipeline`) drains the
same generator and assembles the final response dict. One code path, so
the two endpoints cannot drift apart.

Event types emitted:
    question  — the original and (if rewritten) standalone question
    step      — an agent finished; carries the agent_steps entry
    sources   — retrieved chunks, shaped for the UI
    token     — a text delta from the Reporter
    answer    — the complete answer text
    trust     — the Critic's faithfulness report
    done      — timings and chunk count; always last on success
    error     — the pipeline aborted; carries a user-facing message
"""
import time
from typing import List, Dict, Optional, Iterator, Any

from app.config import settings
from app.agents.condenser import condense
from app.agents.retriever import retrieve
from app.agents.analyst   import analyze
from app.agents.reporter  import report_stream
from app.agents.critic    import critique

# Broad questions need wide coverage, not just the top few precise matches
SUMMARY_KEYWORDS = [
    "summarize", "summary", "key points", "main points",
    "overview", "what is this", "what's this", "tell me about",
    "main idea", "key takeaways", "highlights", "in summary",
    "give me a summary", "what are the main", "outline",
]

NO_CHUNKS_ANSWER = (
    "I couldn't find relevant information in the selected documents. "
    "Try rephrasing, or make sure the right documents are selected."
)


def _is_summary_question(question: str) -> bool:
    q = question.lower()
    return any(kw in q for kw in SUMMARY_KEYWORDS)


def _shape_sources(chunks: List[Dict]) -> List[Dict]:
    return [
        {
            "doc_name": c["doc_name"],
            "page": c["page_number"],
            "location": f"{c.get('section_kind', 'page').capitalize()} {c['page_number']}",
            "snippet": c["text"][:300],
            "score": round(c["score"], 4),
        }
        for c in chunks
    ]


def run_pipeline_events(
    question: str,
    history: Optional[List[Dict]] = None,
    doc_ids: Optional[List[str]] = None,
    min_score: Optional[float] = None,
    top_k: Optional[int] = None,
) -> Iterator[Dict[str, Any]]:
    """Run the pipeline, yielding progress events as each stage completes."""
    history = history or []
    base_min_score = settings.min_score if min_score is None else min_score
    base_top_k     = settings.top_k     if top_k     is None else top_k

    timings: Dict[str, float] = {}
    agent_steps: List[Dict] = []

    def step(agent: str, icon: str, summary: str, key: str, details=None) -> Dict:
        entry = {
            "agent": agent,
            "icon": icon,
            "summary": summary,
            "duration_s": timings[key],
        }
        if details is not None:
            entry["details"] = details
        agent_steps.append(entry)
        return {"type": "step", "step": entry}

    # ── STEP 0: CONDENSER (only when there is history to resolve) ──
    search_question = question
    t0 = time.time()
    if history:
        search_question = condense(question, history)
    timings["condenser"] = round(time.time() - t0, 2)

    rewritten = search_question.strip() != question.strip()
    yield {
        "type": "question",
        "original": question,
        "condensed": search_question,
        "rewritten": rewritten,
    }
    if rewritten:
        yield step(
            "Condenser", "refresh",
            "Resolved follow-up into a standalone question",
            "condenser",
            details=search_question,
        )

    # Adapt retrieval depth + threshold based on question type
    is_summary = _is_summary_question(search_question)
    if is_summary:
        effective_k = max(settings.summary_top_k, base_top_k)
        effective_min_score = min(settings.summary_min_score, base_min_score)
    else:
        effective_k = base_top_k
        effective_min_score = base_min_score

    # ── STEP 1: RETRIEVER ──
    t0 = time.time()
    try:
        chunks = retrieve(
            question=search_question,
            k=effective_k,
            doc_ids=doc_ids,
            min_score=effective_min_score,
        )
    except Exception as e:
        yield {
            "type": "error",
            "message": f"Search failed: {e}",
        }
        return
    timings["retriever"] = round(time.time() - t0, 2)

    mode = "broad summary" if is_summary else "focused"
    yield step(
        "Retriever", "search",
        f"Found {len(chunks)} chunk(s) ({mode} mode)",
        "retriever",
    )

    if not chunks:
        yield {"type": "sources", "sources": []}
        yield {"type": "answer", "answer": NO_CHUNKS_ANSWER}
        yield {
            "type": "trust",
            "trust": {
                "faithful": True,
                "score": 1.0,
                "issues": [],
                "verdict": "No relevant chunks retrieved.",
            },
        }
        yield {"type": "done", "timings": timings, "chunks_found": 0}
        return

    yield {"type": "sources", "sources": _shape_sources(chunks)}

    # ── STEP 2: ANALYST ──
    t0 = time.time()
    try:
        facts = analyze(question=search_question, chunks=chunks) or "NO_RELEVANT_FACTS"
    except Exception as e:
        yield {"type": "error", "message": f"Analysis failed: {e}"}
        return
    timings["analyst"] = round(time.time() - t0, 2)

    fact_count = len([l for l in facts.split("\n") if l.strip().startswith("-")])
    yield step(
        "Analyst", "list",
        f"Extracted {fact_count} key fact(s)",
        "analyst",
        details=facts,
    )

    # ── STEP 3: REPORTER (streamed) ──
    t0 = time.time()
    pieces: List[str] = []
    try:
        for delta in report_stream(
            question=search_question,
            facts=facts,
            chunks=chunks,
            history=history,
        ):
            pieces.append(delta)
            yield {"type": "token", "text": delta}
    except Exception as e:
        yield {"type": "error", "message": f"Answer generation failed: {e}"}
        return
    timings["reporter"] = round(time.time() - t0, 2)

    answer = "".join(pieces).strip() or (
        "I generated an empty response. Please rephrase your question."
    )
    yield step(
        "Reporter", "pen",
        f"Generated answer ({len(answer)} chars)",
        "reporter",
    )
    yield {"type": "answer", "answer": answer}

    # ── STEP 4: CRITIC ──
    t0 = time.time()
    trust = critique(answer=answer, chunks=chunks)
    timings["critic"] = round(time.time() - t0, 2)
    yield step(
        "Critic", "shield",
        trust.get("verdict", "Reviewed answer"),
        "critic",
        details=f"Faithfulness score: {trust.get('score', 0):.2f}",
    )
    yield {"type": "trust", "trust": trust}

    yield {"type": "done", "timings": timings, "chunks_found": len(chunks)}


def run_pipeline(
    question: str,
    history: Optional[List[Dict]] = None,
    doc_ids: Optional[List[str]] = None,
    min_score: Optional[float] = None,
    top_k: Optional[int] = None,
) -> Dict:
    """
    Blocking wrapper — drains the event stream and returns the assembled result.

    Raises RuntimeError if the pipeline emitted an error event, so the API
    layer can turn it into a proper HTTP status.
    """
    result = {
        "answer": "",
        "sources": [],
        "agent_steps": [],
        "trust": {
            "faithful": True, "score": 1.0, "issues": [],
            "verdict": "Not evaluated.",
        },
        "timings": {},
        "chunks_found": 0,
        "question_used": question,
    }

    for event in run_pipeline_events(
        question=question, history=history, doc_ids=doc_ids,
        min_score=min_score, top_k=top_k,
    ):
        kind = event["type"]
        if kind == "step":
            result["agent_steps"].append(event["step"])
        elif kind == "sources":
            result["sources"] = event["sources"]
        elif kind == "answer":
            result["answer"] = event["answer"]
        elif kind == "trust":
            result["trust"] = event["trust"]
        elif kind == "question":
            result["question_used"] = event["condensed"]
        elif kind == "done":
            result["timings"] = event["timings"]
            result["chunks_found"] = event["chunks_found"]
        elif kind == "error":
            raise RuntimeError(event["message"])
        # 'token' events are ignored — the 'answer' event carries the full text

    return result
