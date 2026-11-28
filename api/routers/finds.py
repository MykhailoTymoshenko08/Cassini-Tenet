"""Historical finds overlay (real data from data/history/finds.csv, never mocked)."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Query

from api import schemas as s
from core.history.finds import load_finds

router = APIRouter(tags=["finds"])


@router.get("/finds", response_model=s.Finds)
def finds(
    from_: date | None = Query(None, alias="from"),
    to: date | None = Query(None),
    kind: Literal["balloon", "drone"] | None = None,
) -> s.Finds:
    rows = [
        f
        for f in load_finds()
        if (from_ is None or f.date >= from_)
        and (to is None or f.date <= to)
        and (kind is None or f.kind == kind)
    ]
    return s.Finds(
        finds=s.FeatureCollection(
            features=[
                s.Feature(
                    id=i,
                    geometry=s.Point(coordinates=(f.lon, f.lat)) if f.lat is not None else None,
                    properties=s.FindProps(
                        date=f.date,
                        night=f.night,
                        kind=f.kind,
                        district=f.district,
                        village=f.village,
                        count=f.count,
                        cargo=f.cargo,
                        precision=f.precision,
                        source_url=f.source_url,
                    ),
                )
                for i, f in enumerate(rows)
            ]
        )
    )
