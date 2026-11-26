import pytest
from engine_helpers import make_registry
from taleweaver_engine.registry import Registry


@pytest.fixture
def registry() -> Registry:
    return make_registry()
