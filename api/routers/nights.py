"""Context §4 (Mode 1): per-night risk summary for the night selector and 7-day outlook."""

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query

from api import schemas as s
from api.providers import Provider, get_provider

router = APIRouter(tags=["nights"])
MAX_SPAN_DAYS = 120


@router.get("/nights", response_model=s.NightList)
def nights(
    from_: date | None = Query(None, alias="from", description="Default: today"),
    to: date | None = Query(None, description="Default: from + 7 days"),
    provider: Provider = Depends(get_provider),
) -> s.NightList:
    start = from_ or date.today()
    end = to or start + timedelta(days=7)
    if end < start or (end - start).days > MAX_SPAN_DAYS:
        raise HTTPException(422, f"'to' must be within {MAX_SPAN_DAYS} days after 'from'")
    return provider.nights(start, end)
