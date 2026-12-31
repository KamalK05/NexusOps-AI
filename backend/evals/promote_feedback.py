"""Export unpromoted thumbs-down chat feedback as eval candidates."""

import json
from pathlib import Path

from src.database.feedback import list_feedback

OUT_PATH = Path(__file__).resolve().parent / "feedback_candidates.json"


def main() -> None:
    rows = list_feedback(rating=-1, only_unpromoted=True, limit=100)
    candidates = [
        {
            "id": f"fb_{r['feedback_id']}",
            "category": "feedback_review",
            "query": r["user_query"],
            "observed_intent": r["last_intent"],
            "assistant_preview": r["assistant_response"][:200],
            "expected_file": "",
            "comment": r["comment"] or "",
        }
        for r in rows
    ]
    OUT_PATH.write_text(json.dumps(candidates, indent=2), encoding="utf-8")
    print(f"Wrote {len(candidates)} candidate(s) to {OUT_PATH}")


if __name__ == "__main__":
    main()