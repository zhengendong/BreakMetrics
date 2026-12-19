"""Stable report contract. No evaluation engine is enabled in this release."""

def empty_report(clip_id: str) -> dict:
    return {
        "schemaVersion": 1,
        "clipId": clip_id,
        "action": "flare",
        "rubricVersion": None,
        "stages": {
            phase: {"status": "unconfigured", "score": None, "suggestions": []}
            for phase in ("entry", "connection")
        },
    }
