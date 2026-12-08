import sys
import os
import pytest

# Ensure workspace root is in sys.path for test imports
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


@pytest.fixture(autouse=True)
def _isolate_app_data_dir(tmp_path, monkeypatch):
    """Prevent tests from reading or overwriting the user's live %APPDATA% config/logs/caches."""
    monkeypatch.setenv("AI_DESK_DATA_DIR", str(tmp_path / "app_data"))
    monkeypatch.setenv("AI_DESK_NO_GUI_ERROR", "1")
