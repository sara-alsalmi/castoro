"""TAKWEEN Graph Builder (Stage 03): P&ID predictions -> geometric and semantic connectivity graphs.

Construction (graph_builder) never reads reference annotations. Evaluation (evaluation) is a separate command.
"""
from .config import GraphConfig

__all__ = ["GraphConfig"]
__version__ = "0.2.0-dev"
