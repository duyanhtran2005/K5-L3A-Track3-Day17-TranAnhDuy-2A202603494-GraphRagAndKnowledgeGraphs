"""Part 6 — GraphRAG: answer by walking the knowledge graph, not by ranking chunks.

    seeds     entities/symbols named in the question  +  pages BM25 likes best
    expand    breadth-first walk up to `hops`, skipping structural edges and hub nodes
    textualize  typed facts  "head -[REL]-> tail  (source; evidence)"  + best chunk per reached page

Global/community summaries (Edge et al., 2024) are a stretch goal; this is the *local* variant.

    python -m kb.graph_rag "Can I use the 3D view together with map mode?"
    python -m kb.graph_rag --related "map mode"
"""
from __future__ import annotations

import argparse
import re
from collections import Counter, deque
from functools import lru_cache
from itertools import chain

from . import llm
from .flat_rag import generate
from .graph_build import ENTITY_TYPES, canon, load
from .retriever import get_retriever, tokenize

SKIP_RELATIONS = {"IN_SECTION", "NEXT", "MEMBER_OF"}   # structural: they connect everything to everything
HUB_DEGREE = 40                                        # do not expand *through* nodes busier than this
MAX_FACTS = 40
MAX_PAGES = 6


@lru_cache(maxsize=1)
def graph():
    return load()


def _label(g, n: str) -> str:
    return g.nodes[n].get("label", n)


# --------------------------------------------------------------------------- seeds
def seeds(question: str, g=None, k_pages: int = 3) -> list[str]:
    """Return seed node ids for the question, most specific first, no duplicates:
      1. every Symbol / Entity node whose canonical label occurs in the question
         (match whole words; for single-word labels require length >= 4 to avoid noise),
      2. the pages of the top-`k_pages` BM25 chunks for the question ("page:<slug>").
    """
    if g is None:
        g = graph()
    text = canon(question)
    labels = [(node, canon(data["label"])) for node, data in g.nodes(data=True)
              if data.get("type") in ("Symbol", *ENTITY_TYPES) and data.get("label")]
    matches = [node for node, label in sorted(labels, key=lambda pair: -len(pair[1]))
               if len(label) >= 4 and re.search(rf"(?<!\w){re.escape(label)}(?!\w)", text)]
    retriever = get_retriever()
    page_seeds = [f"page:{retriever.chunks[i]['slug']}"
                  for i, _ in retriever.bm25.top(tokenize(question), k_pages)]
    return list(dict.fromkeys(matches + [node for node in page_seeds if node in g]))


# --------------------------------------------------------------------------- expand
def expand(g, start: list[str], hops: int = 2) -> tuple[set[str], list[tuple]]:
    """Breadth-first walk from the seeds over edges in BOTH directions (g.out_edges and
    g.in_edges), up to `hops` steps. Ignore edges whose relation is in SKIP_RELATIONS.
    A node with total degree > HUB_DEGREE may be reached but is not expanded further
    (seeds are always expanded). Returns (visited nodes, list of traversed edges as
    (u, v, data) tuples, each edge once)."""
    seeds = dict.fromkeys(node for node in start if node in g)
    nodes = set(seeds)
    queue = deque((node, 0) for node in seeds)
    seen_edges = set()
    edges = []
    while queue:
        node, depth = queue.popleft()
        if depth >= hops or (node not in seeds and g.degree(node) > HUB_DEGREE):
            continue
        adjacent = chain(g.out_edges(node, keys=True, data=True), g.in_edges(node, keys=True, data=True))
        for head, tail, key, data in adjacent:
            edge_id = head, tail, key
            if edge_id in seen_edges or data["relation"] in SKIP_RELATIONS:
                continue
            seen_edges.add(edge_id)
            edges.append((head, tail, data))
            neighbour = tail if head == node else head
            if neighbour not in nodes:
                nodes.add(neighbour)
                queue.append((neighbour, depth + 1))
    return nodes, edges


# --------------------------------------------------------------------------- textualize
def _edge_score(d: dict, question_tokens: set[str], g, u, v) -> float:
    """Prefer semantic (llm) edges and edges whose endpoints share words with the question."""
    words = set(tokenize(_label(g, u) + " " + _label(g, v)))
    return {"llm": 3.0, "derived": 1.0}.get(d.get("layer"), 0.5) + len(words & question_tokens)


def textualize(g, question: str, nodes: set[str], edges: list[tuple]) -> tuple[str, list[str]]:
    """Turn the subgraph into LLM context. Returns (context text, page slugs used).

    * Facts: keep llm-layer and RELATED/LINKS_TO/MENTIONS edges, rank them with _edge_score,
      keep the top MAX_FACTS, one line each:
          Chart.layout -[REQUIRES]-> chart.load   [graph-nexus-api-chart-layout] "evidence..."
      (llm edges carry an evidence quote; other edges just the source slug).
    * Passages: for the reached pages (page:<slug> nodes), rank them by how many kept facts
      cite them, keep MAX_PAGES, and add the best BM25 chunk *from that page* for the question.
      Format passages as "[slug] text" so generate() can cite them.
    """
    tokens = tokenize(question)
    question_words = set(tokens)
    ranked_edges = sorted(
        ((u, v, d) for u, v, d in edges
         if d.get("layer") == "llm" or d["relation"] in {"RELATED", "LINKS_TO", "MENTIONS"}),
        key=lambda edge: (-_edge_score(edge[2], question_words, g, edge[0], edge[1]),
                          -edge[2].get("weight", 0)),
    )
    facts = []
    citations: Counter[str] = Counter()
    for head, tail, data in ranked_edges[:MAX_FACTS]:
        source = data.get("source")
        if source and f"page:{source}" in g:
            sources = [source]
        else:
            sources = [n.removeprefix("page:") for n in (head, tail) if n.startswith("page:")]
        citations.update(dict.fromkeys(sources, 1))
        source_text = " ".join(f"[{slug}]" for slug in dict.fromkeys(sources))
        evidence = f' "{data["evidence"]}"' if data.get("evidence") else ""
        facts.append(f"{_label(g, head)} -[{data['relation']}]-> {_label(g, tail)} {source_text}{evidence}".rstrip())

    reached = {node.removeprefix("page:") for node in nodes if node.startswith("page:")}
    retriever = get_retriever()
    best = {}
    for chunk, score in zip(retriever.chunks, retriever.bm25.scores(tokens)):
        slug = chunk["slug"]
        if slug in reached and (slug not in best or score > best[slug][0]):
            best[slug] = (score, chunk["text"])
    pages = sorted(best, key=lambda slug: (-citations[slug], -best[slug][0], slug))[:MAX_PAGES]
    passages = [f"[{slug}] {best[slug][1]}" for slug in pages]
    context = "\n\n".join(section for section in ("\n".join(facts), "\n\n".join(passages)) if section)
    return context, list(dict.fromkeys([*citations, *pages]))


# --------------------------------------------------------------------------- answer
def answer(question: str, hops: int = 2, hybrid: bool = False) -> dict:
    """GraphRAG answer. hybrid=True also appends the flat-RAG top-4 chunks (graph + text)."""
    g = graph()
    start = seeds(question, g)
    nodes, edges = expand(g, start, hops)
    context, pages = textualize(g, question, nodes, edges)
    if hybrid:
        extra = [c for c in get_retriever().search(question, 4) if c["slug"] not in pages]
        context += "\n\n" + "\n\n".join(f"[{c['slug']}] {c['text']}" for c in extra)
        pages += list(dict.fromkeys(c["slug"] for c in extra))
    return {"answer": generate(question, context), "pages": pages, "seeds": start[:10],
            "subgraph": {"nodes": len(nodes), "edges": len(edges)},
            "context_tokens": llm.approx_tokens(context)}


def related(entity: str, g=None) -> list[str]:
    """Every semantic (llm-layer) edge touching an entity, for exploration in class."""
    g = g or graph()
    key = canon(entity)
    nodes = [n for n, d in g.nodes(data=True) if canon(d.get("label", "")) == key]
    out = []
    for n in nodes:
        for u, v, d in list(g.out_edges(n, data=True)) + list(g.in_edges(n, data=True)):
            if d.get("layer") == "llm":
                out.append(f"{_label(g, u)} -[{d['relation']}]-> {_label(g, v)}  [{d['source']}]")
    return sorted(set(out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--related")
    ap.add_argument("--hybrid", action="store_true")
    args = ap.parse_args()
    if args.related:
        print("\n".join(related(args.related)) or "(no semantic edges: did you build with the LLM layer?)")
    else:
        q = " ".join(args.question) or "Can I use the 3D view together with map mode?"
        out = answer(q, hybrid=args.hybrid)
        print(out["answer"], "\n\npages:", ", ".join(out["pages"]))
        print("seeds:", out["seeds"], "| subgraph:", out["subgraph"])
