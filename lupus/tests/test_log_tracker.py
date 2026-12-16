"""LogTracker: baseline, new-entry detection, gaps (device-mapping §1.2)."""

from __future__ import annotations

import itertools
import logging
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from lupus.merge import LogTracker
from lupus.models import LogEntry

T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


def at(
    seconds: int, message: str = "m", area: int | None = 1, zone: int | None = 5
) -> LogEntry:
    return LogEntry(
        time=T0 + timedelta(seconds=seconds),
        area=area,
        zone=zone,
        message=message,
        raw_text=message,
    )


def primed(*entries: LogEntry) -> LogTracker:
    tracker = LogTracker()
    assert tracker.update(list(entries)) == []
    return tracker


def key(e: LogEntry) -> tuple[datetime | None, str, int | None, int | None]:
    return (e.time, e.message, e.area, e.zone)


class TestBaseline:
    def test_no_baseline_initially(self) -> None:
        assert LogTracker().baseline is None

    def test_first_call_sets_baseline_and_returns_nothing(self) -> None:
        tracker = LogTracker()
        assert tracker.update([at(5, "b"), at(3, "a")]) == []
        assert tracker.baseline == T0 + timedelta(seconds=5)

    def test_unchanged_log_returns_nothing(self) -> None:
        tracker = primed(at(5, "b"), at(3, "a"))
        assert tracker.update([at(5, "b"), at(3, "a")]) == []

    def test_restart_replay_returns_nothing(self) -> None:
        tracker = primed(at(5, "b"), at(3, "a"))
        for _ in range(3):
            assert tracker.update([at(5, "b"), at(3, "a")]) == []

    def test_empty_input_keeps_baseline(self) -> None:
        tracker = primed(at(5))
        assert tracker.update([]) == []
        assert tracker.baseline == T0 + timedelta(seconds=5)
        assert tracker.update([at(6, "n")]) == [at(6, "n")]

    def test_entries_without_time_are_ignored(self) -> None:
        tracker = primed(at(5))
        undated = LogEntry(time=None, area=1, zone=5, message="x", raw_text="x")
        assert tracker.update([undated]) == []
        assert tracker.baseline == T0 + timedelta(seconds=5)

    def test_undated_entries_do_not_set_baseline(self) -> None:
        undated = LogEntry(time=None, area=1, zone=5, message="x", raw_text="x")
        tracker = primed(undated, at(4))
        assert tracker.baseline == T0 + timedelta(seconds=4)


class TestNewEntries:
    def test_newer_entries_are_returned_oldest_first(self) -> None:
        tracker = primed(at(5, "base"))
        result = tracker.update([at(9, "c"), at(7, "a"), at(8, "b"), at(5, "base")])
        assert [e.message for e in result] == ["a", "b", "c"]
        assert tracker.baseline == T0 + timedelta(seconds=9)

    def test_order_as_received_is_not_trusted(self) -> None:
        tracker = primed(at(5, "base"))
        result = tracker.update([at(7, "a"), at(9, "c"), at(8, "b")])
        assert [e.message for e in result] == ["a", "b", "c"]

    def test_equal_time_is_stable_in_input_order(self) -> None:
        tracker = primed(at(5, "base"))
        result = tracker.update([at(7, "x"), at(7, "y"), at(7, "z")])
        assert [e.message for e in result] == ["x", "y", "z"]

    def test_entries_fire_only_once(self) -> None:
        tracker = primed(at(5))
        assert len(tracker.update([at(6, "n"), at(5)])) == 1
        assert tracker.update([at(6, "n"), at(5)]) == []

    def test_older_than_baseline_never_fire(self) -> None:
        tracker = primed(at(10))
        assert tracker.update([at(9, "late"), at(1, "ancient"), at(10)]) == []

    def test_same_time_unseen_entry_fires(self) -> None:
        tracker = primed(at(5, "a"))
        result = tracker.update([at(5, "b"), at(5, "a")])
        assert [e.message for e in result] == ["b"]

    @pytest.mark.parametrize(
        "variant",
        [
            pytest.param(at(5, "other"), id="message"),
            pytest.param(at(5, "a", area=2), id="area"),
            pytest.param(at(5, "a", zone=6), id="zone"),
            pytest.param(at(5, "a", zone=None), id="zone-none"),
        ],
    )
    def test_hash_covers_message_area_zone(self, variant: LogEntry) -> None:
        tracker = primed(at(5, "a"))
        assert tracker.update([variant]) == [variant]

    def test_duplicates_inside_one_call_fire_once(self) -> None:
        tracker = primed(at(5))
        assert tracker.update([at(6, "d"), at(6, "d"), at(6, "d")]) == [at(6, "d")]

    def test_same_time_same_text_seen_later_does_not_refire(self) -> None:
        tracker = primed(at(5))
        tracker.update([at(6, "d")])
        assert tracker.update([at(6, "d")]) == []

    def test_clock_reset_returns_nothing_and_keeps_baseline(self) -> None:
        tracker = primed(at(100))
        assert tracker.update([at(3, "x"), at(2, "y")]) == []
        assert tracker.baseline == T0 + timedelta(seconds=100)
        assert tracker.update([at(101, "later")]) == [at(101, "later")]

    def test_mixed_undated_old_and_new(self) -> None:
        undated = LogEntry(time=None, area=None, zone=None, message="u", raw_text="u")
        tracker = primed(at(5))
        assert tracker.update([at(7, "n"), undated, at(1, "old")]) == [at(7, "n")]


class TestGap:
    def test_twelve_new_rows_are_all_returned_with_debug_log(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        tracker = primed(at(0, "base"))
        rows = [at(n, f"m{n}") for n in range(12, 0, -1)]
        with caplog.at_level(logging.DEBUG, logger="lupus"):
            result = tracker.update(rows)
        assert [e.message for e in result] == [f"m{n}" for n in range(1, 13)]
        records = [
            r
            for r in caplog.records
            if r.name == "lupus" and r.levelno == logging.DEBUG
        ]
        assert len(records) == 1
        assert "12" in records[0].getMessage()

    @pytest.mark.parametrize("count", [1, 5, 10])
    def test_no_gap_log_up_to_ten(
        self, caplog: pytest.LogCaptureFixture, count: int
    ) -> None:
        tracker = primed(at(0, "base"))
        with caplog.at_level(logging.DEBUG, logger="lupus"):
            result = tracker.update([at(n, f"m{n}") for n in range(1, count + 1)])
        assert len(result) == count
        assert [r for r in caplog.records if r.name == "lupus"] == []

    def test_eleven_new_rows_is_a_gap(self, caplog: pytest.LogCaptureFixture) -> None:
        tracker = primed(at(0, "base"))
        with caplog.at_level(logging.DEBUG, logger="lupus"):
            result = tracker.update([at(n, f"m{n}") for n in range(1, 12)])
        assert len(result) == 11
        assert any("11" in r.getMessage() for r in caplog.records if r.name == "lupus")


entries_strategy = st.lists(
    st.builds(
        at,
        st.integers(min_value=0, max_value=6),
        st.sampled_from(["a", "b", "c"]),
        st.sampled_from([None, 1, 2]),
        st.sampled_from([None, 5, 6]),
    ),
    min_size=1,
    max_size=25,
)


class TestProperties:
    @given(entries=entries_strategy)
    @settings(max_examples=100)
    def test_feeding_the_same_sequence_twice_never_fires_twice(
        self, entries: list[LogEntry]
    ) -> None:
        tracker = LogTracker()
        tracker.update([at(0, "baseline", area=9, zone=9)])
        first = tracker.update(entries)
        second = tracker.update(entries)
        assert second == []
        assert len({key(e) for e in first}) == len(first)

    @given(
        entries=entries_strategy,
        cuts=st.lists(st.integers(min_value=0, max_value=25), max_size=4),
    )
    @settings(max_examples=100)
    def test_chunked_feeding_matches_single_feed(
        self, entries: list[LogEntry], cuts: list[int]
    ) -> None:
        ordered = sorted(entries, key=lambda e: e.time or T0)
        bounds = [0, *sorted(min(c, len(ordered)) for c in cuts), len(ordered)]
        chunks = [ordered[a:b] for a, b in itertools.pairwise(bounds)]
        base = at(0, "baseline", area=9, zone=9)

        once = LogTracker()
        once.update([base])
        expected = {key(e) for e in once.update(ordered)}

        chunked = LogTracker()
        chunked.update([base])
        got: list[LogEntry] = []
        for chunk in chunks:
            got.extend(chunked.update(chunk))

        assert {key(e) for e in got} == expected
        assert len(got) == len({key(e) for e in got})
