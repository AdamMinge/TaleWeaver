"""The base for wire models: frozen, and tolerant of fields they don't know.

Readers ignore unknown fields, so a 1.x peer can add fields without breaking 1.0 peers
(minor versions are compatible); unknown message *types* are still rejected.
"""

from pydantic import BaseModel, ConfigDict


class WireModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")
