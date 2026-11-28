"""F3: historical validation against real finds."""

from datetime import date

from fastapi import APIRouter, HTTPException, Query

router = APIRouter(tags=["validate"])


@router.get("/validate")
def validate(
    from_: date = Query(alias="from"),
    to: date = Query(),
) -> dict:
    # -> {nights, hit_rate_top20, baseline_climatology, baseline_single_traj}
    raise HTTPException(501, "F3 not implemented")
