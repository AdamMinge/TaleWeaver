"""The item card the shop and gear screens show for the highlighted row: what it is, then
what the change would do (the server's comparison rows)."""

from rich.text import Text

from ..theme import Theme


def item_card(
    name: str,
    about: list[tuple[str, str]],
    compare: list[tuple[str, str]],
    heading: str,
    theme: Theme,
) -> list[Text]:
    rows = [Text(name, style="bold")]
    rows += [Text(f"  {label}  {value}") for label, value in about]
    if compare:
        rows.append(Text(heading, style=theme.style("heading")))
        rows += [
            Text(f"  {label}  {value}", style=theme.style("change")) for label, value in compare
        ]
    return rows
