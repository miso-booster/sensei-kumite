"""Backward-compatible imports for the security LLM judge."""

from sensei_kumite.oracles.llm_judge import JudgeDecision, run_llm_judge

__all__ = ["JudgeDecision", "run_llm_judge"]
