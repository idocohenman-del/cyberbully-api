from fastapi import APIRouter, Depends, HTTPException

from .. import classifier
from ..schemas import ClassifyRequest, ClassifyResponse
from ..security import rate_limit

router = APIRouter(prefix="/classify", tags=["classify"])


@router.post("", response_model=ClassifyResponse,
             dependencies=[Depends(rate_limit("classify", 60, 60))])
def classify_text(body: ClassifyRequest):
    """Public demo endpoint (rate-limited). The app uses /alerts/monitor instead."""
    try:
        r = classifier.classify(body.text)
    except FileNotFoundError as exc:
        raise HTTPException(503, str(exc))
    except Exception as exc:
        raise HTTPException(500, f"Model error: {exc}")

    is_bully = bool(r["flagged"])
    return ClassifyResponse(
        label="BULLYING" if is_bully else "SAFE",
        is_bullying=is_bully,
        prob_bully=r["prob_bully"],
        confidence=r["prob_bully"] if is_bully else 1 - r["prob_bully"],
        categories=r["categories"],
        flagged=r["flagged"],
        severity=r["severity"],
    )
