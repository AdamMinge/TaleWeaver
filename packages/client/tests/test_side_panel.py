from taleweaver_client.ui.side_panel import TABS, SidePanel, render_rows
from taleweaver_protocol import Panel


def test_heading_rows_are_bold_and_labels_padded() -> None:
    text = render_rows(
        Panel(
            panel="journal",
            title="Journal",
            rows=[("Quests", ""), ("Find the Wagons", "they vanished"), ("Ox", "lost")],
        )
    )
    plain = text.plain.splitlines()
    assert plain[0] == "Quests"
    assert plain[1] == "Find the Wagons  they vanished" and plain[2] == "Ox               lost"
    heading = next(span for span in text.spans if text.plain[span.start : span.end] == "Quests")
    assert "bold" in str(heading.style)


def test_tabs_wrap() -> None:
    panel = SidePanel()
    assert panel.current == "stats" and TABS[0] == "stats"
    assert panel.next_tab(-1) == "notes" and panel.next_tab(1) == "skills"
    panel.select("notes")
    assert panel.next_tab(1) == "stats"


def test_unknown_panel_is_a_transient_view() -> None:
    panel = SidePanel()
    assert panel.show(Panel(panel="look", title="Potion", rows=[("Price", "8")])) is True
    assert panel.current == "view"
    assert panel.show(Panel(panel="journal", title="Journal", rows=[])) is False  # stored for later
    panel.select("journal")
    assert panel.current == "journal"
