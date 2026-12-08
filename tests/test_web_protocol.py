"""The web client's protocol types are generated from taleweaver_protocol and kept current."""

from pathlib import Path

from gen_web_protocol import OUTPUT, generate

ROOT = Path(__file__).resolve().parents[1]


def test_the_generated_file_is_current() -> None:
    assert (ROOT / OUTPUT).read_text() == generate(), "run: uv run python tools/gen_web_protocol.py"


def test_server_fields_are_all_present_and_client_defaults_are_optional() -> None:
    ts = generate()
    story = ts.split("export interface StoryBlock {")[1].split("}")[0]
    assert "  speaker: string | null;" in story  # sent every time, maybe null
    assert "  seq: number | null;" in story
    command = ts.split("export interface Command {")[1].split("}")[0]
    assert "  args?: string[];" in command  # the server fills a default in
    assert '  type: "command";' in command  # the discriminator is always required


def test_literals_tuples_and_maps() -> None:
    ts = generate()
    assert '  kind: "fight";' in ts.split("export interface FightView {")[1].split("}")[0]
    panel = ts.split("export interface Panel {")[1].split("}")[0]
    assert "  rows: [string, string][];" in panel
    shop = ts.split("export interface ShopIntent {")[1].split("}")[0]
    assert "  buys?: Record<string, number>;" in shop
    assert '  action: "look" | "haggle" | "pay";' in shop


def test_unions_constants_and_rest_models() -> None:
    ts = generate()
    assert "export type ServerMessage =" in ts and "export type ClientMessage =" in ts
    assert "export type ScreenView = FightView | LootView | ShopView" in ts
    assert 'export const PROTOCOL_VERSION = "1.12";' in ts
    assert "export const CLOSE_REPLACED = 4001;" in ts
    for name in ("UserInfo", "GameSummary", "NewGameRequest", "PackInfo", "ErrorResponse"):
        assert f"export interface {name} {{" in ts
