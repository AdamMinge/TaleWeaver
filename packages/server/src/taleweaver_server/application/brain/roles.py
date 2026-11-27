"""The model roles: who is asked, on which model, how hard, and how much it may write.

A new role is a new constant here; the coordinator never changes for it.
"""

from dataclasses import dataclass
from typing import Literal

from taleweaver_server.domain.llm import Effort, ModelCall


@dataclass(frozen=True)
class Role:
    name: str  # also the metering role
    tier: Literal["main", "cheap"]
    effort: Effort
    max_tokens: int  # thinking counts towards it

    def call(self, models: tuple[str, str]) -> ModelCall:
        model = models[0] if self.tier == "main" else models[1]
        return ModelCall(
            role=self.name, model=model, effort=self.effort, max_tokens=self.max_tokens
        )


DECIDE = Role("decide", "main", "medium", 16_000)  # structured: TurnPlan
OPENING = Role("opening", "main", "medium", 16_000)  # structured: TurnPlan
NARRATE = Role("narrate", "main", "low", 6_000)  # streamed prose
MEMORY = Role("memory", "cheap", "low", 8_000)  # structured: MemoryReply
RECAP = Role("recap", "cheap", "low", 2_000)  # structured: RecapReply
TACTICIAN = Role("tactician", "main", "low", 4_000)  # structured: TacticReply
AFTERMATH = Role("aftermath", "main", "low", 4_000)  # streamed prose
