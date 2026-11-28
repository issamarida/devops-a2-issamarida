"""Watchlist rules: clean up the ticker, check the input, block duplicates."""

import re
from datetime import datetime, timezone

from app.db import IntegrityError
from app.watchlist.repository import (
    WatchlistItem,
    WatchlistLimitReached,
    WatchlistRepository,
)

# 1 to 10 characters. Uppercase letters, digits or dots (like BRK.B).
TICKER_PATTERN = re.compile(r"^[A-Z0-9.]{1,10}$")


class InvalidWatchlistItemError(ValueError):
    pass


class DuplicateTickerError(Exception):
    pass


class ItemNotFoundError(LookupError):
    pass


def normalize_ticker(ticker: str) -> str:
    return ticker.strip().upper()


def check_name_and_notes(name: str, notes: str) -> None:
    if name == "":
        raise InvalidWatchlistItemError("Name can't be blank.")
    if len(name) > 100 or len(notes) > 500:
        raise InvalidWatchlistItemError(
            "Use at most 100 characters for the name and 500 for notes."
        )


class WatchlistService:
    def __init__(self, repository: WatchlistRepository):
        self.repository = repository

    def add_item(self, ticker: str, name: str, notes: str = "") -> WatchlistItem:
        ticker = normalize_ticker(ticker)
        name = name.strip()
        notes = notes.strip()

        if not TICKER_PATTERN.fullmatch(ticker) or not any(c.isalnum() for c in ticker):
            raise InvalidWatchlistItemError(
                "Ticker must be 1-10 letters, digits or dots."
            )
        check_name_and_notes(name, notes)

        added_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        try:
            return self.repository.add(ticker, name, notes, added_at)
        except WatchlistLimitReached as error:
            raise InvalidWatchlistItemError(str(error)) from None
        except IntegrityError:
            # The UNIQUE constraint on owner and ticker rejected it
            raise DuplicateTickerError(f"{ticker} is already on the watchlist.") from None

    def list_items(self) -> list[WatchlistItem]:
        return self.repository.list_all()

    def update_item(
        self, ticker: str, name: str | None = None, notes: str | None = None
    ) -> WatchlistItem:
        """Changes the name, the notes or both. None keeps the stored value.

        The ticker itself never changes: alert rules in the other service are
        keyed on it, so a new ticker is a new asset.
        """
        ticker = normalize_ticker(ticker)
        current = self.repository.get_by_ticker(ticker)
        if current is None:
            raise ItemNotFoundError(f"{ticker} isn't on the watchlist.")
        name = current.name if name is None else name.strip()
        notes = current.notes if notes is None else notes.strip()
        check_name_and_notes(name, notes)
        updated = self.repository.update(ticker, name, notes)
        if updated is None:  # removed by another request in the meantime
            raise ItemNotFoundError(f"{ticker} isn't on the watchlist.")
        return updated

    def remove_item(self, ticker: str) -> bool:
        return self.repository.delete(normalize_ticker(ticker))

    def is_watched(self, ticker: str) -> bool:
        return self.repository.exists(normalize_ticker(ticker))
