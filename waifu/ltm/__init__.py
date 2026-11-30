"""Brain-inspired long-term & short-term memory (graph of concept units + synapses, sleep consolidation).

Adapted from "ltm_for_llms" by Sithij (shared with the project owner). The storage layer, models and fuzzy
time perception are used as-is; consolidation was rewired to use her own brain (local open model or Gemini)
instead of a fixed LM Studio client, and the MCP server / visualizer were left out.
"""
