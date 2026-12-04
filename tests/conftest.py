import pytest

from layoff_radar.db import get_session


@pytest.fixture
def session(tmp_path):
    s = get_session(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    yield s
    s.close()
