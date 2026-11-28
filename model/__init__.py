"""driftwatch ml module: era5 wind -> monte carlo balloon drift -> landing zones."""

from __future__ import annotations


def get_last_result():
    """last SimResult computed in this process (debugging; the backend passes priors explicitly)."""
    from model.simulate import get_last

    return get_last()
