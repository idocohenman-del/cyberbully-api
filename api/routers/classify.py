import logging

from fastapi import APIRouter, Depends

from .. import classifier
from ..errors import ApiError, model_unavailable
from ..schemas import ClassifyRequest, ClassifyResponse
from ..security import rate_limit

log = logging.getLogger(__name__)
router = APIRouter(prefix="/classify", tags=["classify"])


@router.post("", response_model=ClassifyResponse,
             dependencies=[Depends(rate_limit("classify", 60, 60))])
def classify_text(body: ClassifyRequest):
    """Public demo endpoint (rate-limited). The app uses /alerts/monitor instead."""
    try:
        r = classifier.classify(body.text)
    except FileNotFoundError as exc:
        log.warning("classify: model unavailable: %s", exc)
        raise model_unavailable()
    except Exception:
        log.exception("classify: model error")      # the details stay in the log
        raise ApiError(500, "Model error", "model_error")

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
