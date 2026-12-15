"""Compatibility alias for existing scripts and patch targets."""
import sys
from pathlib import Path

if str(Path(__file__).resolve().parents[1] / 'src') not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from jlc_eco_refactor.studio import catalog as _implementation

sys.modules[__name__] = _implementation
