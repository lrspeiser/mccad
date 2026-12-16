"""Headless electromechanical design study. See docs for production architecture."""

# Only a packaged Mac distribution has a release manifest.
from pathlib import Path as _Path

if (_Path(__file__).parent.parent / "components.json").is_file():
    from .components import activate as _activate

    _activate()
