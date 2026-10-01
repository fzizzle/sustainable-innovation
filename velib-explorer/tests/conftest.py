import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest


@pytest.fixture(autouse=True)
def default_theme(tmp_path, monkeypatch):
    """Tests see the default theme, not whichever was last picked in the app."""
    from velib import config
    monkeypatch.setattr(config, "THEME_FILE", tmp_path / "theme.txt")
