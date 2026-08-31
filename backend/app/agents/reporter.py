"""
Reporter Agent — writes the final answer for the user.

Exposes two entry points over the same prompt:
    report()        — blocking, returns the finished answer
    report_stream() — yields text deltas as the model produces them
"""
from typing import List, Dict, Iterator, Optional
from openai import OpenAI
from app.config import settings

client = OpenAI(
    api_key=settings.openai_api_key,
    base_url=settings.openai_base_url,
)

# How many prior turns to show the reporter for tone/continuity
MAX_HISTORY_TURNS = 6

REPORTER_SYSTEM_PROMPT = """You are a Reporter Agent in a multi-agent document Q&A system.

Your job is to write a clear, helpful answer to the user's question using
ONLY the facts provided to you by the Analyst Agent.

RULES:
1. Use ONLY the facts provided. Do NOT add outside knowledge.
2. Write in natural, professional prose — not bullet points (unless the
   answer is genuinely a list).
3. Keep inline citations like (Source 1, Page 3) directly after each claim.
4. Be concise: aim for 2-5 sentences unless the question demands more.
5. If the facts are "NO_RELEVANT_FACTS", politely say:
   "I couldn't find relevant information in the uploaded documents."
6. Do NOT invent details. If a fact is not stated, do not state it.
7. Use markdown formatting (bold, bullets) only when it improves clarity.
8. If earlier conversation turns are shown, use them only to keep your
   tone and framing consistent — never as a source of facts.

TONE:
- Professional but friendly
- Confident but precise
- Like a helpful enterprise assistant
"""

NO_FACTS_ANSWER = (
    "I couldn't find relevant information in the uploaded documents "
    "to answer this question. Try rephrasing, or upload a document "
    "that covers this topic."
)

EMPTY_ANSWER = (
    "I couldn't generate a response for this question. "
    "Please try rephrasing it."
)


def _has_facts(facts: str, chunks: List[Dict]) -> bool:
    return bool(facts) and facts.strip() != "NO_RELEVANT_FACTS" and bool(chunks)


def _build_messages(
    question: str,
    facts: str,
    chunks: List[Dict],
    history: Optional[List[Dict]] = None,
) -> List[Dict]:
    """Assemble the reporter's prompt: facts first, raw excerpts as backup."""
    context_parts = []
    for i, chunk in enumerate(chunks, 1):
        context_parts.append(
            f"[Source {i}: {chunk['doc_name']}, Page {chunk['page_number']}]\n"
            f"{chunk['text']}"
        )
    raw_context = "\n\n---\n\n".join(context_parts)

    prior = ""
    if history:
        recent = history[-MAX_HISTORY_TURNS:]
        lines = [
            f"{'User' if m.get('role') == 'user' else 'Assistant'}: {m.get('content', '')}"
            for m in recent
            if m.get("content")
        ]
        if lines:
            prior = "EARLIER CONVERSATION (for tone only):\n" + "\n".join(lines) + "\n\n"

    return [
        {"role": "system", "content": REPORTER_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"{prior}"
                f"USER'S QUESTION:\n{question}\n\n"
                f"FACTS EXTRACTED BY ANALYST:\n{facts}\n\n"
                f"ORIGINAL DOCUMENT EXCERPTS (for reference):\n{raw_context}\n\n"
                f"Write the final answer now."
            ),
        },
    ]


def report(
    question: str,
    facts: str,
    chunks: List[Dict],
    history: Optional[List[Dict]] = None,
) -> str:
    """Generate the final answer from extracted facts."""
    # No-info case: skip the model call
    if not _has_facts(facts, chunks):
        return NO_FACTS_ANSWER

    response = client.chat.completions.create(
        model=settings.chat_model,
        messages=_build_messages(question, facts, chunks, history),
        temperature=0.3,
        max_completion_tokens=2500,
    )

    content = response.choices[0].message.content
    if not content:
        return EMPTY_ANSWER
    return content.strip()


def report_stream(
    question: str,
    facts: str,
    chunks: List[Dict],
    history: Optional[List[Dict]] = None,
) -> Iterator[str]:
    """
    Same as report(), but yields text deltas as they arrive.

    The caller is responsible for joining the deltas if it also needs the
    complete answer (for example, to hand it to the Critic).
    """
    if not _has_facts(facts, chunks):
        yield NO_FACTS_ANSWER
        return

    stream = client.chat.completions.create(
        model=settings.chat_model,
        messages=_build_messages(question, facts, chunks, history),
        temperature=0.3,
        max_completion_tokens=2500,
        stream=True,
    )

    produced_any = False
    for event in stream:
        if not event.choices:
            continue
        delta = event.choices[0].delta
        piece = getattr(delta, "content", None)
        if piece:
            produced_any = True
            yield piece

    if not produced_any:
        yield EMPTY_ANSWER
