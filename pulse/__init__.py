import logging

import click
from flask import Flask

from . import db, web
from .config import load_config
from .scheduler import run_forever, send_due


def create_app(overrides: dict | None = None) -> Flask:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app = Flask(__name__)
    app.config.update(load_config(overrides))
    if app.config["TRUST_PROXY"]:
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    db.init_app(app)
    web.init_app(app)

    @app.cli.command("send-digests")
    def send_digests():
        """Send every digest that is due now, then stop. Use this with cron."""
        click.echo(send_due(app))

    @app.cli.command("worker")
    def worker():
        """Keep running and send digests when they are due."""
        run_forever(app)

    return app
