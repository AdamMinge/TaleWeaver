"""Picture keys and prompts: pure, stable, and built only from the pack's style and the
subject's own words."""

import pytest
from taleweaver_engine.packs.art import ArtStyle
from taleweaver_server.application.pictures.prompt import (
    build_request,
    seed_for,
    style_hash,
    subject_text,
)
from taleweaver_server.domain.pictures import PictureKey

ART = ArtStyle(style="grim oil", avoid="text, blur", framing={"item": "{subject} on cloth"})
HALBERD = PictureKey(scope="pack", owner="warhammer_fantasy", kind="item", subject="halberd")


def test_prompt_is_framing_then_style() -> None:
    r = build_request(ART, "item", HALBERD, "Halberd, a long polearm", remakes=0)
    assert r.prompt == "Halberd, a long polearm on cloth, grim oil"
    assert r.negative == "text, blur"
    place = build_request(ART, "place", HALBERD, "Altdorf", remakes=0)
    assert place.prompt == "wide establishing view of Altdorf, grim oil"


def test_seed_is_stable_and_moves_with_remakes() -> None:
    assert seed_for(HALBERD.text, 0) == seed_for(HALBERD.text, 0)
    assert seed_for(HALBERD.text, 1) == (seed_for(HALBERD.text, 0) + 1) % 2**32
    assert seed_for("pack/x/item/y", 0) != seed_for(HALBERD.text, 0)
    r = build_request(ART, "item", HALBERD, "Halberd", remakes=2)
    assert r.seed == seed_for(HALBERD.text, 2)


def test_style_hash_changes_with_style_or_framing_only() -> None:
    same = ArtStyle(style="grim oil", avoid="text, blur", framing={"item": "{subject} on cloth"})
    assert style_hash(ART, "item") == style_hash(same, "item")
    assert len(style_hash(ART, "item")) == 16
    assert style_hash(ART, "item") != style_hash(ART, "place")
    other = ArtStyle(style="bright ink", avoid="text, blur", framing=ART.framing)
    assert style_hash(other, "item") != style_hash(ART, "item")
    # a framing the kind doesn't use doesn't change that kind's hash
    more = ArtStyle(
        style="grim oil", avoid="text, blur", framing={**ART.framing, "place": "{subject}!"}
    )
    assert style_hash(more, "item") == style_hash(ART, "item")


@pytest.mark.parametrize(
    ("framing", "size"),
    [
        ("person", (832, 1216)),
        ("creature", (832, 1216)),
        ("archetype", (832, 1216)),
        ("place", (1216, 832)),
        ("item", (1024, 1024)),
        ("faction", (1024, 1024)),
    ],
)
def test_sizes_follow_the_framing(framing: str, size: tuple[int, int]) -> None:
    r = build_request(ART, framing, HALBERD, "x", remakes=0)  # type: ignore[arg-type]
    assert (r.width, r.height) == size


def test_subject_text_is_capped_at_60_words() -> None:
    assert subject_text("Halberd", ["a polearm", "", "slash 8"]) == "Halberd, a polearm, slash 8"
    long = subject_text("Wolf", ["word " * 100])
    assert len(long.split()) == 60 and long.startswith("Wolf, word")
    assert not long.endswith(",")


def test_key_round_trips_and_rejects_bad_text() -> None:
    assert PictureKey.parse(HALBERD.text) == HALBERD
    assert HALBERD.text == "pack/warhammer_fantasy/item/halberd"
    g = "game/0b6f2c56-3d0b-4c58-9b65-5b1e7e0d6a10/entity/old-mill"
    assert PictureKey.parse(g).text == g
    for bad in (
        "pack/../item/x",
        "pack/p/spell/x",
        "pack/p/item/",
        "game/not-a-uuid/member/x",
        "pack/p/member/x",  # members belong to games
        "game/0b6f2c56-3d0b-4c58-9b65-5b1e7e0d6a10/archetype/x",  # archetypes to packs
        "pack/p/item/x/y",
        "PACK/p/item/x",
    ):
        with pytest.raises(ValueError):
            PictureKey.parse(bad)
