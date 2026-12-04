import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.utils.config import ConfigManager


def test_config_loads_yaml_from_config_dir():
    cfg = ConfigManager()
    assert cfg.get("gemini.model_vision") == "models/gemini-3.5-flash-lite"
    assert cfg.get("gemini.extraction.response_mime_type") == "application/json"
    assert cfg.get("gemini.report.max_output_tokens") == 4000
    assert cfg.get("gemini.report.temperature") == 0.7


def test_config_get_path():
    cfg = ConfigManager()
    p = cfg.get_path("data/cache")
    assert p.is_absolute()
    assert p == ROOT / "data" / "cache"
