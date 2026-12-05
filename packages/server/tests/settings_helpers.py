"""The live settings' defaults the settings tests start from."""

from decimal import Decimal

from taleweaver_server.application.metering import Price
from taleweaver_server.application.settings import Defaults

HAIKU = Price(Decimal("0.10"), Decimal("0.50"), Decimal("0.01"), Decimal("0.125"))


DEFAULTS = Defaults(
    models=("claude-opus-5-5", "claude-haiku-5-5"),
    prices={"claude-haiku-5-5": HAIKU},
    daily_limit=Decimal("2.00"),
    monthly_limit=Decimal("20.00"),
    memory_window=8,
    idle_minutes=20,
)
