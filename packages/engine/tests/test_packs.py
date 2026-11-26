import pytest
from taleweaver_engine.content import Skill, Source
from taleweaver_engine.packs import (
    PackError,
    PackFiles,
    ParsedPack,
    load_pack,
    pack_fingerprint,
    parse_pack,
    resolve_pack,
)


def manifest(id: str, **extra: str) -> str:
    lines = [f"schema_version: 1\nid: {id}\nname: {id.title()}\nversion: 1"]
    lines += [f"{k}: {v}" for k, v in extra.items()]
    return "\n".join(lines) + "\n"


def files(manifest_text: str, setting: str = "", **entries: str) -> PackFiles:
    return PackFiles(manifest=manifest_text, entries=entries, setting=setting)


BASE_ENTRIES = """
- {kind: status, id: guard, negative: false, modifiers: {defense: 4}}
- {kind: status, id: broken, modifiers: {damage_taken_pct: 25}}
- {kind: source, id: slash, category: physical}
- {kind: source, id: fire, category: magical}
- {kind: skill, id: old, attribute: wits}
"""


def base() -> ParsedPack:
    return parse_pack(
        files(manifest("base"), setting="# Base world", **{"core.yaml": BASE_ENTRIES})
    )


def test_minimal_pack_resolves() -> None:
    r = resolve_pack("base", {"base": base()})
    assert [p.id for p in r.chain] == ["base"]
    assert r.currency == "gold"
    assert r.setting == "# Base world"
    assert r.origins[("skill", "old")] == "base/core.yaml"


def test_every_problem_is_reported_with_file_and_id() -> None:
    with pytest.raises(PackError) as e:
        parse_pack(
            files(
                manifest("bad"),
                **{
                    "a.yaml": "- [unclosed",
                    "b.yaml": "- {kind: skill, id: s}",
                    "c.yaml": "{kind: skill}",
                    "d.yaml": "- {kind: skill, id: t, attribute: wits}\n" * 2,
                },
            )
        )
    errs = e.value.errors
    assert any(x.startswith("a.yaml: #0: YAML syntax error") for x in errs)
    assert "b.yaml: s: attribute: Field required" in errs
    assert any(x.startswith("c.yaml: #0: expected a list of entries") for x in errs)
    assert "d.yaml: t: duplicate skill id (first defined in d.yaml)" in errs
    assert str(e.value) == "\n".join(errs)


def test_bad_manifest_is_reported() -> None:
    with pytest.raises(PackError) as e:
        parse_pack(files("schema_version: 2\nid: Bad Id\nname: x\nversion: 0\n"))
    assert all(x.startswith("pack.yml: ") for x in e.value.errors)
    assert len(e.value.errors) == 3


def test_setting_cap() -> None:
    with pytest.raises(PackError, match=r"setting\.md: longer than 6000 characters"):
        parse_pack(files(manifest("big"), setting="x" * 6001))


def test_extends_remove_and_replace() -> None:
    child = parse_pack(
        files(
            manifest("child", extends="[base]", remove="{skill: [old]}", currency="crowns"),
            setting="# Child",
            **{"over.yaml": "- {kind: source, id: fire, category: physical}"},
        )
    )
    r = resolve_pack("child", {"base": base(), "child": child})
    assert [p.id for p in r.chain] == ["base", "child"]
    assert not r.registry.has("skill", "old")
    assert r.registry.get(Source, "fire").category == "physical"
    assert r.origins[("source", "fire")] == "child/over.yaml"
    assert r.currency == "crowns"
    assert r.setting == "# Base world\n\n# Child"


def test_diamond_merges_each_ancestor_once() -> None:
    b = parse_pack(files(manifest("b", extends="[base]")))
    c = parse_pack(files(manifest("c", extends="[base]")))
    a = parse_pack(files(manifest("a", extends="[b, c]")))
    r = resolve_pack("a", {"base": base(), "b": b, "c": c, "a": a})
    assert [p.id for p in r.chain] == ["base", "b", "c", "a"]


def test_extends_cycle() -> None:
    a = parse_pack(files(manifest("a", extends="[b]")))
    b = parse_pack(files(manifest("b", extends="[a]")))
    with pytest.raises(PackError, match="extends cycle: a -> b -> a"):
        resolve_pack("a", {"a": a, "b": b})


def test_missing_parent_and_missing_pack() -> None:
    a = parse_pack(files(manifest("a", extends="[zz]")))
    with pytest.raises(PackError, match="pack 'a' extends unknown pack 'zz'"):
        resolve_pack("a", {"a": a})
    with pytest.raises(PackError, match="unknown pack 'nope'"):
        resolve_pack("nope", {})


def test_removing_what_was_not_inherited_is_an_error() -> None:
    child = parse_pack(files(manifest("child", extends="[base]", remove="{skill: [ghost]}")))
    with pytest.raises(PackError, match="child: cannot remove skill 'ghost': not inherited"):
        resolve_pack("child", {"base": base(), "child": child})


def test_registry_problems_carry_pack_and_file() -> None:
    bad = parse_pack(
        files(
            manifest("bad", extends="[base]"),
            **{
                "abilities.yaml": (
                    "- {kind: ability, id: zap, target: one_enemy,"
                    " effects: [{damage: {source: ice}}]}"
                )
            },
        )
    )
    with pytest.raises(PackError) as e:
        resolve_pack("bad", {"base": base(), "bad": bad})
    assert e.value.errors == ["bad/abilities.yaml: zap: unknown source 'ice'"]


def test_entries_keep_their_file() -> None:
    p = base()
    assert [(type(e), f) for e, f in p.entries][-1] == (Skill, "core.yaml")


def test_fingerprint_changes_with_any_text() -> None:
    a = files(manifest("p"), **{"x.yaml": "[]"})
    assert pack_fingerprint(a) == pack_fingerprint(files(manifest("p"), **{"x.yaml": "[]"}))
    assert pack_fingerprint(a) != pack_fingerprint(files(manifest("p"), **{"x.yaml": "[] "}))
    assert pack_fingerprint(a) != pack_fingerprint(files(manifest("p"), "s", **{"x.yaml": "[]"}))


REWARDS = """rewards:
  coin: {trivial: 1, small: 2, fair: 3, large: 4, hoard: 5}
  xp: {trivial: 1, small: 2, fair: 3, large: 4, hoard: 5}
"""


def test_pack_can_override_rewards() -> None:
    child = parse_pack(files(manifest("child", extends="[base]") + REWARDS))
    r = resolve_pack("child", {"base": base(), "child": child})
    assert r.rewards.coin["hoard"] == 5
    assert resolve_pack("base", {"base": base()}).rewards.coin["hoard"] == 250


def test_partial_reward_table_is_a_pack_error() -> None:
    partial = REWARDS.replace(", hoard: 5}\n  xp", "}\n  xp")
    with pytest.raises(PackError, match=r"pack\.yml: rewards"):
        parse_pack(files(manifest("child") + partial))


def test_load_pack_reports_parse_and_resolve_problems_together() -> None:
    p = files(
        manifest("p"),
        **{
            "a.yaml": "- [unclosed",
            "b.yaml": "- {kind: skill, id: s}",
            "c.yaml": (
                "- {kind: ability, id: zap, target: one_enemy, effects: [{damage: {source: ice}}]}"
            ),
            "core.yaml": BASE_ENTRIES,
        },
    )
    with pytest.raises(PackError) as e:
        load_pack("p", {"p": p})
    errs = e.value.errors
    assert any(x.startswith("p/a.yaml: #0: YAML syntax error") for x in errs)
    assert "p/b.yaml: s: attribute: Field required" in errs
    assert "p/c.yaml: zap: unknown source 'ice'" in errs


def test_load_pack_resolves_a_clean_chain() -> None:
    child = files(manifest("child", extends="[base]"))
    base_files = files(manifest("base"), setting="# Base world", **{"core.yaml": BASE_ENTRIES})
    r = load_pack("child", {"base": base_files, "child": child})
    assert [ref.id for ref in r.chain] == ["base", "child"]


def test_load_pack_with_a_broken_manifest_still_reports_entry_problems() -> None:
    bad = files("id: x\n", **{"b.yaml": "- {kind: skill, id: s}"})
    with pytest.raises(PackError) as e:
        load_pack("x", {"x": bad})
    assert any(x.startswith("x/pack.yml: ") for x in e.value.errors)
    assert "x/b.yaml: s: attribute: Field required" in e.value.errors


ZAP_ICE = "- {kind: ability, id: zap, target: one_enemy, effects: [{damage: {source: ice}}]}"


def test_resolve_without_validation_skips_registry_problems() -> None:
    bad = files(
        manifest("bad", extends="[base]"),
        **{"a.yaml": ZAP_ICE},
    )
    available = {"base": files(manifest("base"), **{"core.yaml": BASE_ENTRIES}), "bad": bad}
    with pytest.raises(PackError):
        load_pack("bad", available)
    resolved = load_pack("bad", available, validate=False)
    assert resolved.registry.has("ability", "zap")
    with pytest.raises(PackError, match="extends cycle"):
        load_pack("a", {"a": files(manifest("a", extends="[a]"))}, validate=False)
