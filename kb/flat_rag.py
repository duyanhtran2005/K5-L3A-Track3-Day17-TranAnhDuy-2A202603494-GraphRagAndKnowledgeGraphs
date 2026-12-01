"""Part 2c — Flat RAG baseline: retrieve top-k chunks once, then answer.

    python -m kb.flat_rag "How do I check WebGL support?"

`generate()` and ANSWER_SYSTEM are shared by every system in the benchmark. Only the
context differs, so accuracy differences come from retrieval/knowledge structure, not
from prompt tweaks.
"""
from __future__ import annotations

import sys

from . import llm
from .retriever import get_retriever

ANSWER_SYSTEM = """You answer questions about the Graph Nexus JavaScript SDK using ONLY the provided context.
Rules:
- Use only facts stated in the context. Do not use outside knowledge.
- Cite the source page slug in square brackets after each fact, e.g. [graph-nexus-integrations-webgl].
- If the context does not contain the answer, reply exactly: "The documentation does not cover this." and stop.
- If two sources contradict each other, say so explicitly and cite both sides instead of choosing one.
- Be concise: at most 6 sentences or a short list."""


def format_chunks(chunks: list[dict]) -> str:
    return "\n\n".join(f"[{c['slug']}] {c['text']}" for c in chunks)


def _strong_answer(prompt: str, system: str, max_tokens: int) -> str:
    answer = llm.chat(prompt, system=system, tier="strong", max_tokens=max_tokens).strip()
    if not answer and max_tokens < 2048:
        answer = llm.chat(prompt, system=system, tier="strong", max_tokens=2048).strip()
    if not answer:
        raise RuntimeError("The answer model returned no text.")
    return answer


def generate(question: str, context: str, max_tokens: int = 500) -> str:
    prompt = f"Context:\n{context}\n\nQuestion: {question}\n\nAnswer:"
    return _strong_answer(prompt, ANSWER_SYSTEM, max_tokens)


def closed_book(question: str) -> dict:
    """No retrieval at all: what does the model 'know' about a fictional SDK? (expect hallucination)"""
    text = _strong_answer(f"Question about the Graph Nexus JavaScript SDK: {question}\nAnswer concisely.",
                          "You are a helpful JavaScript expert.", 500)
    return {"answer": text, "pages": [], "context_tokens": 0}


def answer(question: str, k: int = 6, strategy: str = "heading") -> dict:
    chunks = get_retriever(strategy).search(question, k)
    context = format_chunks(chunks)
    return {"answer": generate(question, context), "pages": list(dict.fromkeys(c["slug"] for c in chunks)),
            "context_tokens": llm.approx_tokens(context)}


if __name__ == "__main__":
    q = " ".join(sys.argv[1:]) or "Does PDF export in Nexus require any third-party library?"
    out = answer(q)
    print(out["answer"], "\n\npages:", ", ".join(out["pages"]))
