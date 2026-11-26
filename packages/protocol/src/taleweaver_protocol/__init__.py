"""TaleWeaver wire protocol: messages shared by server and client."""

from importlib.metadata import version as _dist_version

from .health import HealthResponse
from .version import PROTOCOL_VERSION, is_compatible

__version__ = _dist_version("taleweaver-protocol")

__all__ = ["PROTOCOL_VERSION", "HealthResponse", "__version__", "is_compatible"]
