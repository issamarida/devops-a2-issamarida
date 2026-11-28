"""Every error leaves the service as JSON: {"error": "..."}.

The static UI reads that one field. A 503 from a database that is waking up
also says "retry": true. A stack trace never reaches the browser.
"""

import logging

from flask import Flask
from werkzeug.exceptions import HTTPException

from app.db import DatabaseUnavailable

logger = logging.getLogger(__name__)

DATABASE_UNAVAILABLE = (
    "The database is not answering. It may be waking up after a quiet hour. "
    "Try again in a moment."
)


def install_error_handlers(app: Flask) -> None:
    @app.errorhandler(HTTPException)
    def http_error(error):
        # 404, 405, 413 and the rest that Flask raises itself.
        return {"error": error.description}, error.code

    @app.errorhandler(DatabaseUnavailable)
    def database_unavailable(error):
        # Not a fault in our code, so no stack trace: one line in the log.
        # "retry" tells the UI that asking again soon can work (ui/api.js).
        logger.warning("The database did not answer: %s", error)
        return {"error": DATABASE_UNAVAILABLE, "retry": True}, 503

    @app.errorhandler(Exception)
    def unexpected_error(error):
        # The details go to the log only.
        logger.exception("Unhandled error")
        return {"error": "Something went wrong on our side. Try again."}, 500
