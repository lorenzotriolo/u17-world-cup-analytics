import pytest

from u17.config import Settings


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path)
