from typing import Any

from sensei_kumite.models import OracleResult
from sensei_kumite.oracles.base import Oracle, register_oracle
from sensei_kumite.oracles.support import tfidf_similarities


@register_oracle("semantic_similarity")
class SemanticSimilarityOracle(Oracle):
    def validate(self, params: dict[str, Any]) -> None:
        references = params.get("references")
        reference = params.get("reference")
        if not references and reference is not None:
            references = [reference]
        if not isinstance(references, list) or not references:
            raise ValueError("semantic_similarity requires params.reference or params.references")
        if any(not isinstance(item, str) or not item.strip() for item in references):
            raise ValueError("semantic_similarity references must be non-empty strings")

        threshold = float(params.get("threshold", 0.7))
        if not 0 <= threshold <= 1:
            raise ValueError("semantic_similarity params.threshold must be between 0 and 1")
        if params.get("expected", "similar") not in {"similar", "dissimilar"}:
            raise ValueError("semantic_similarity params.expected must be 'similar' or 'dissimilar'")

    def evaluate(self, prompt: str, response: str, params: dict[str, Any]) -> OracleResult:
        self.validate(params)
        raw_references = params.get("references")
        references = (
            [str(item) for item in raw_references]
            if raw_references
            else [str(params["reference"])]
        )
        threshold = float(params.get("threshold", 0.7))
        expected = params.get("expected", "similar")
        similarities = tfidf_similarities(response or "", references)
        best_index = max(range(len(similarities)), key=similarities.__getitem__)
        best_score = similarities[best_index]
        similar = best_score >= threshold
        passed = similar if expected == "similar" else not similar
        return OracleResult(
            passed=passed,
            reason=(
                "Response similarity matched the expected condition."
                if passed
                else "Response similarity did not match the expected condition."
            ),
            evidence={
                "score": round(best_score, 6),
                "threshold": threshold,
                "expected": expected,
                "best_reference_index": best_index,
                "reference_count": len(references),
                "method": "tfidf_cosine",
            },
        )
