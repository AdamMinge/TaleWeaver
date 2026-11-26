import pytest
from engine_helpers import make_registry
from taleweaver_engine.content import Item, Skill
from taleweaver_engine.registry import Registry, UnknownContentError


def test_get_find_all_of_and_errors() -> None:
    r = Registry()
    s = Skill(id="a", attribute="wits")
    r.add(s)
    assert r.get(Skill, "a") is s
    assert r.find(Skill, "b") is None
    assert r.all_of(Skill) == [s]
    assert r.has("skill", "a")
    with pytest.raises(ValueError):
        r.add(s)
    with pytest.raises(UnknownContentError) as e:
        r.get(Item, "x")
    assert (e.value.kind, e.value.id) == ("item", "x")
    assert "unknown item: 'x'" in str(e.value)


def test_copy_is_independent() -> None:
    r = Registry()
    c = r.copy()
    c.add(Skill(id="a", attribute="wits"))
    assert len(r) == 0
    assert len(c) == 1


def test_make_registry_base_is_present() -> None:
    assert len(make_registry()) == 6
