"""The shared Jinja environment. Autoescaping is on for every .html template."""

from pathlib import Path

from fastapi.templating import Jinja2Templates

APP_DIR = Path(__file__).parent

templates = Jinja2Templates(directory=APP_DIR / "templates")
