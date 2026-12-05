"""The item card the shop and gear screens show for the highlighted row: what it is, then
what the change would do (the server's comparison rows, drawn as given). The box around
it carries the heading ("FOR Mira", "IF WORN")."""

from rich.text import Text

from ..theme import Theme

ARROW = chr(0x2192)  # the comparison's arrow


def item_card(
    name: str, about: list[tuple[str, str]], compare: list[tuple[str, str]], theme: Theme
) -> list[Text]:
    rows = [Text(name, style=theme.style("heading"))]
    width = max((len(label) for label, _ in [*about, *compare]), default=0)
    for label, value in about:
        rows.append(Text(f"  {label.ljust(width)}  ", style=theme.style("dim")).append(value))
    for label, value in compare:
        row = Text(f"  {label.ljust(width)}  ", style=theme.style("dim"))
        before, arrow, after = value.partition(ARROW)
        if not arrow:
            before, arrow, after = value.partition("->")
        row.append(before)
        if arrow:
            row.append(arrow, style=theme.style("rule")).append(after, style=theme.style("change"))
        rows.append(row)
    return rows
