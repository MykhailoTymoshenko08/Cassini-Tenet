"""Context §10: historical validation against real finds."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query

from api import schemas as s
from api.providers import Provider, get_provider

router = APIRouter(tags=["validate"])


@router.get("/validate", response_model=s.Validation)
def validate(
    from_: date = Query(alias="from"),
    to: date = Query(),
    provider: Provider = Depends(get_provider),
) -> s.Validation:
    if to < from_:
        raise HTTPException(422, "'to' must not be before 'from'")
    return provider.validate(from_, to)
