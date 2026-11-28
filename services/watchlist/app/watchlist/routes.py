"""Watchlist endpoints. Reads the JSON body, calls the service, answers with JSON."""

from dataclasses import asdict

from flask import Blueprint, request

from app.watchlist.service import (
    DuplicateTickerError,
    InvalidWatchlistItemError,
    ItemNotFoundError,
)


def item_json(item) -> dict:
    body = asdict(item)
    del body["owner_id"]  # the caller already knows whose list this is
    return body


def text(body, name) -> str:
    """A JSON field as text. Anything that is not text counts as empty."""
    value = body.get(name) if isinstance(body, dict) else None
    return value if isinstance(value, str) else ""


def optional_text(body, name) -> str | None:
    """A JSON field that may be left out. None means keep the stored value."""
    if not isinstance(body, dict) or name not in body:
        return None
    return text(body, name)


def create_watchlist_blueprint(get_service) -> Blueprint:
    bp = Blueprint("watchlist", __name__)

    @bp.get("/watchlist")
    def list_items():
        return {"items": [item_json(item) for item in get_service().list_items()]}

    @bp.post("/watchlist")
    def add_item():
        body = request.get_json(silent=True)
        try:
            item = get_service().add_item(
                text(body, "ticker"), text(body, "name"), text(body, "notes")
            )
        except InvalidWatchlistItemError as error:
            return {"error": str(error)}, 400
        except DuplicateTickerError as error:
            return {"error": str(error)}, 409
        return item_json(item), 201

    @bp.patch("/watchlist/<ticker>")
    def update_item(ticker):
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not ({"name", "notes"} & body.keys()):
            return {"error": "Send a name, a note or both to change."}, 400
        try:
            item = get_service().update_item(
                ticker, optional_text(body, "name"), optional_text(body, "notes")
            )
        except InvalidWatchlistItemError as error:
            return {"error": str(error)}, 400
        except ItemNotFoundError as error:
            return {"error": str(error)}, 404
        return item_json(item)

    @bp.delete("/watchlist/<ticker>")
    def delete_item(ticker):
        if get_service().remove_item(ticker):
            return "", 204
        return {"error": f"{ticker.upper()} isn't on the watchlist."}, 404

    return bp
