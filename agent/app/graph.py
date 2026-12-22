"""The whole graph, in one file, because it's genuinely small: two nodes,
one edge. Keeping it this small is a deliberate scope choice — see
"Explicit non-goals" in the top-level README.
"""
from __future__ import annotations

from langgraph.graph import END, StateGraph

from .nodes.investigator import investigate
from .nodes.reporter import report
from .state import InvestigationState


def build_graph():
    graph = StateGraph(InvestigationState)

    graph.add_node("investigator", investigate)
    graph.add_node("reporter", report)

    graph.set_entry_point("investigator")
    graph.add_edge("investigator", "reporter")
    graph.add_edge("reporter", END)

    return graph.compile()


# Compiled once at import time; FastAPI's webhook handler reuses this.
compiled_graph = build_graph()
