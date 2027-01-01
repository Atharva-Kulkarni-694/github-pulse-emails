"""Entry point: `flask run`, `flask worker` and `waitress-serve app:app` all start here."""
from pulse import create_app

app = create_app()
