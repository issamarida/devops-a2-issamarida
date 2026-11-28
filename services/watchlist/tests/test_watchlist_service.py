import pytest

from app.watchlist.service import (
    DuplicateTickerError,
    InvalidWatchlistItemError,
    ItemNotFoundError,
)


def test_add_item_normalizes_ticker_to_uppercase(watchlist_service):
    item = watchlist_service.add_item("  aapl ", "Apple Inc.")

    assert item.ticker == "AAPL"
    assert [i.ticker for i in watchlist_service.list_items()] == ["AAPL"]


def test_add_item_stores_name_notes_and_timestamp(watchlist_service):
    item = watchlist_service.add_item("brk.b", " Berkshire Hathaway ", " long term ")

    assert item.ticker == "BRK.B"
    assert item.name == "Berkshire Hathaway"
    assert item.notes == "long term"
    assert item.added_at


def test_add_item_rejects_duplicate_ticker_case_insensitively(watchlist_service):
    watchlist_service.add_item("MSFT", "Microsoft")

    with pytest.raises(DuplicateTickerError):
        watchlist_service.add_item("msft", "Microsoft again")
    assert len(watchlist_service.list_items()) == 1


@pytest.mark.parametrize("name", ["", "   "])
def test_add_item_rejects_blank_name(watchlist_service, name):
    with pytest.raises(InvalidWatchlistItemError):
        watchlist_service.add_item("AAPL", name)
    assert watchlist_service.list_items() == []


@pytest.mark.parametrize(
    "ticker", ["", "   ", "AA PL", "AAPL$", "BRK-B", "ABCDEFGHIJK"]
)
def test_add_item_rejects_invalid_ticker(watchlist_service, ticker):
    with pytest.raises(InvalidWatchlistItemError):
        watchlist_service.add_item(ticker, "Some Company")
    assert watchlist_service.list_items() == []


def test_is_watched_before_and_after_add(watchlist_service):
    assert watchlist_service.is_watched("TSLA") is False

    watchlist_service.add_item("TSLA", "Tesla")

    assert watchlist_service.is_watched("TSLA") is True
    assert watchlist_service.is_watched("tsla") is True


def test_remove_item(watchlist_service):
    watchlist_service.add_item("NVDA", "Nvidia")

    assert watchlist_service.remove_item("nvda") is True
    assert watchlist_service.is_watched("NVDA") is False
    assert watchlist_service.list_items() == []


def test_remove_item_that_is_not_watched_returns_false(watchlist_service):
    assert watchlist_service.remove_item("NOPE") is False


def test_add_item_accepts_ticker_of_exactly_ten_characters(watchlist_service):
    assert (
        watchlist_service.add_item("ABCDEFGHIJ", "Ten Letters").ticker == "ABCDEFGHIJ"
    )


def test_notes_default_to_empty(watchlist_service):
    assert watchlist_service.add_item("AAPL", "Apple").notes == ""


def test_list_items_starts_empty(watchlist_service):
    assert watchlist_service.list_items() == []


@pytest.mark.parametrize(
    "ticker,name,notes",
    [("...", "name", ""), ("AAPL", "x" * 101, ""), ("AAPL", "name", "x" * 501)],
)
def test_rejects_unusable_ticker_or_oversized_text(
    watchlist_service, ticker, name, notes
):
    with pytest.raises(InvalidWatchlistItemError):
        watchlist_service.add_item(ticker, name, notes)


def test_watchlist_capacity_is_enforced(watchlist_service):
    watchlist_service.repository.max_items = 1
    watchlist_service.add_item("AAPL", "Apple")
    with pytest.raises(InvalidWatchlistItemError, match="limited to 1"):
        watchlist_service.add_item("MSFT", "Microsoft")
    assert len(watchlist_service.list_items()) == 1


def test_update_item_changes_only_the_fields_it_is_given(watchlist_service):
    watchlist_service.add_item("AAPL", "Apple", "first note")

    renamed = watchlist_service.update_item(" aapl ", name=" Apple Inc. ")
    noted = watchlist_service.update_item("AAPL", notes=" Buy below 180 ")

    assert (renamed.name, renamed.notes) == ("Apple Inc.", "first note")
    assert (noted.name, noted.notes) == ("Apple Inc.", "Buy below 180")


def test_update_item_can_clear_the_note(watchlist_service):
    watchlist_service.add_item("AAPL", "Apple", "first note")

    assert watchlist_service.update_item("AAPL", notes="   ").notes == ""


@pytest.mark.parametrize(
    ("name", "notes", "message"),
    [("  ", None, "Name can't be blank."), (None, "x" * 501, "at most 100"), ("x" * 101, None, "at most 100")],
)
def test_update_item_applies_the_same_rules_as_add(watchlist_service, name, notes, message):
    watchlist_service.add_item("AAPL", "Apple", "kept")

    with pytest.raises(InvalidWatchlistItemError, match=message):
        watchlist_service.update_item("AAPL", name=name, notes=notes)
    item = watchlist_service.list_items()[0]
    assert (item.name, item.notes) == ("Apple", "kept")


def test_update_item_that_is_not_watched_is_refused(watchlist_service):
    with pytest.raises(ItemNotFoundError, match="TSLA isn't on the watchlist."):
        watchlist_service.update_item("tsla", notes="anything")


def test_update_item_removed_in_the_meantime_is_refused(watchlist_service, monkeypatch):
    watchlist_service.add_item("AAPL", "Apple")
    # Another request deletes the row between the read and the write.
    monkeypatch.setattr(watchlist_service.repository, "update", lambda *args: None)

    with pytest.raises(ItemNotFoundError):
        watchlist_service.update_item("AAPL", notes="too late")
