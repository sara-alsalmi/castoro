"""Two-post goalpost pipe support (see pipe_support.py)."""
from .pipe_support import build_frame


def build(nps: float = 6):
    return build_frame(nps)
