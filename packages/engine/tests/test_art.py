"""A pack's art style: parsed from pack.yml, inherited along the chain like currency."""

import pytest
from taleweaver_engine.packs import PackError, PackFiles, load_pack, parse_manifest
from taleweaver_engine.packs.art import DEFAULT_ART, DEFAULT_FRAMING, ArtStyle

BASE = "schema_version: 1\nid: base\nname: Base\nversion: 1\n"
CHILD = "schema_version: 1\nid: child\nname: Child\nversion: 1\nextends: [base]\n"
GRIM = "art:\n  style: grim oil\n  avoid: text\n  framing:\n    item: '{subject} on a cloth'\n"


def _load(base: str, child: str) -> ArtStyle:
    packs = {
        "base": PackFiles(manifest=base, entries={}),
        "child": PackFiles(manifest=child, entries={}),
    }
    return load_pack("child", packs, validate=False).art


def test_art_is_inherited_like_currency() -> None:
    assert _load(BASE + GRIM, CHILD).style == "grim oil"
    own = "art:\n  style: bright ink\n  avoid: blur\n"
    assert _load(BASE + GRIM, CHILD + own).style == "bright ink"


def test_missing_framing_falls_back_to_default() -> None:
    art = _load(BASE + GRIM, CHILD)
    assert art.framing_for("item") == "{subject} on a cloth"
    assert art.framing_for("place") == DEFAULT_FRAMING["place"]


def test_framing_without_subject_is_rejected() -> None:
    bad = BASE + "art:\n  style: s\n  avoid: a\n  framing:\n    item: a sword\n"
    with pytest.raises(PackError, match="subject"):
        parse_manifest(bad)


def test_unknown_framing_kind_is_rejected() -> None:
    bad = BASE + "art:\n  style: s\n  avoid: a\n  framing:\n    spell: '{subject}'\n"
    with pytest.raises(PackError):
        parse_manifest(bad)


def test_no_art_anywhere_gives_the_default() -> None:
    assert _load(BASE, CHILD) == DEFAULT_ART
    assert all("{subject}" in DEFAULT_ART.framing_for(k) for k in DEFAULT_FRAMING)
