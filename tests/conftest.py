import pytest

from core.repo import MemoryRepo, semayi_hazirla


@pytest.fixture
def repo():
    r = MemoryRepo()
    semayi_hazirla(r)
    return r
