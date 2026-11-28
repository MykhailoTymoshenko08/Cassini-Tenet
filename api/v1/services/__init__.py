"""Service interfaces (model, routing, land cover) and their mock implementations."""


class BackendNotAvailable(Exception):
    """The configured backend (MODEL/ROUTING/LANDCOVER_BACKEND) cannot serve the call. HTTP 501."""
