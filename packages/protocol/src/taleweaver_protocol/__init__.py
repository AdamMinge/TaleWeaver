"""TaleWeaver wire protocol: messages shared by server and client."""

from importlib.metadata import version as _dist_version

from .version import PROTOCOL_VERSION, is_compatible

__version__ = _dist_version("taleweaver-protocol")

__all__ = ["PROTOCOL_VERSION", "__version__", "is_compatible"]
