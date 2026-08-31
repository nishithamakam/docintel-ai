"""
Condenser Agent — turns a follow-up question into a standalone one.

Why this exists:
    Retrieval embeds the question on its own. A follow-up like
    "what about section 3?" or "why?" carries almost no searchable
    meaning, so the retriever returns noise and the answer is wrong.

    This agent reads the recent conversation and rewrites the question
    so it stands on its own — "What does section 3 of the onboarding
    policy say about probation periods?" — before it reaches retrieval.

It is skipped entirely on the first turn, and skipped when the question
already looks self-contained, so most requests pay no extra latency.
"""
import re
from typing import List, Dict, Optional
from openai import OpenAI
from app.config import settings

client = OpenAI(
    api_key=settings.openai_api_key,
    base_url=settings.openai_base_url,
)

# Only the last few turns matter for resolving a reference
MAX_HISTORY_TURNS = 6

CONDENSER_SYSTEM_PROMPT = """You rewrite follow-up questions so they can be understood on their own.

You are given a conversation and the user's latest question. Rewrite the latest
question as a single self-contained question that preserves the user's intent.

RULES:
1. Resolve pronouns and references ("it", "that", "the second one", "why?")
   using the conversation.
2. Keep the user's wording wherever possible. Do NOT answer the question.
3. Do NOT add topics, constraints or detail the user did not ask for.
4. If the question is already self-contained, return it UNCHANGED.
5. Output ONLY the rewritten question. No preamble, no quotes, no explanation.

Example:
  Conversation: user asked about the refund window; assistant said 30 days.
  Latest question: "what about digital goods?"
  Output: What is the refund window for digital goods?
"""

# A question is treated as a possible follow-up if it is short or leans on a
# referring expression that only makes sense given the previous turns.
_REFERENCE_WORDS = re.compile(
    r"\b(it|its|it's|that|this|these|those|they|them|their|he|she|his|her|"
    r"the (?:first|second|third|last|former|latter|same|above)|"
    r"why|why not|how so|and|also|what about|how about|instead|"
    r"more|other|others|another|else|previous|earlier)\b",
    re.IGNORECASE,
)


def needs_condensing(question: str, history: Optional[List[Dict]]) -> bool:
    """Cheap heuristic: is this question likely to depend on the history?"""
    if not history:
        return False

    q = question.strip()
    if not q:
        return False

    # Very short questions almost never stand alone
    if len(q.split()) <= 6:
        return True

    return bool(_REFERENCE_WORDS.search(q))


def condense(question: str, history: Optional[List[Dict]]) -> str:
    """
    Rewrite a follow-up question into a standalone one.

    Falls back to the original question on any failure — a degraded query
    is much better than a failed request.
    """
    if not needs_condensing(question, history):
        return question

    recent = (history or [])[-MAX_HISTORY_TURNS:]
    transcript = "\n".join(
        f"{'User' if m.get('role') == 'user' else 'Assistant'}: {m.get('content', '')}"
        for m in recent
        if m.get("content")
    )

    if not transcript:
        return question

    try:
        response = client.chat.completions.create(
            model=settings.chat_model,
            messages=[
                {"role": "system", "content": CONDENSER_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"CONVERSATION SO FAR:\n{transcript}\n\n"
                        f"LATEST QUESTION: {question}\n\n"
                        f"Rewrite it as a standalone question."
                    ),
                },
            ],
            temperature=0.0,
            max_completion_tokens=200,
        )
        rewritten = (response.choices[0].message.content or "").strip()
    except Exception:
        return question

    # Guard against the model returning an empty string, a refusal, or an
    # essay instead of a question
    if not rewritten or len(rewritten) > 500:
        return question

    return rewritten.strip('"').strip()
