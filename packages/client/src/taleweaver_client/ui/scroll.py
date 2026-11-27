"""Keeping a cursor row on screen in a scrolled box (the lists draw their own cursor)."""

from textual.widget import Widget


def keep_in_view(box: Widget, line: int) -> None:
    """Scroll `box` so content line `line` is visible, centring it when it was not."""
    height = box.scrollable_content_region.height
    if height <= 0:
        return
    if not box.scroll_y <= line < box.scroll_y + height:
        box.scroll_to(y=max(0, line - height // 2), animate=False)
