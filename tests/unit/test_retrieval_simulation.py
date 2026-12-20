"""Offline, deterministic schedules for the real rurality retrieval state machine."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "rurality_simulation", Path(__file__).parents[2] / "scripts" / "materialize_sa2_rurality.py"
)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MODULE
_SPEC.loader.exec_module(_MODULE)


@pytest.mark.parametrize(
    ("schedule", "expected_sleeps"),
    [
        ((), []),
        ((OSError,), [0.5]),
        ((TimeoutError, OSError), [0.5, 1.0]),
        ((OSError, TimeoutError, OSError), [0.5, 1.0]),
    ],
    ids=["immediate", "retry-once", "retry-twice", "exhausted"],
)
def test_retry_schedule_has_exact_attempt_and_clock_budget(
    monkeypatch, schedule: tuple[type[Exception], ...], expected_sleeps: list[float]
) -> None:
    attempts: list[int] = []
    sleeps: list[float] = []

    def response(_request, *, timeout: int):
        attempts.append(timeout)
        if len(attempts) <= len(schedule):
            raise schedule[len(attempts) - 1]("scripted retrieval failure")
        return io.BytesIO(b'{"synthetic": true}')

    monkeypatch.setattr(_MODULE, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(_MODULE, "urlopen", response)
    monkeypatch.setattr(_MODULE.time, "sleep", sleeps.append)
    if len(schedule) == 3:
        with pytest.raises(RuntimeError, match="after three attempts") as error:
            _MODULE._get_json("https://example.invalid/synthetic")
        assert isinstance(error.value.__cause__, schedule[-1])
    else:
        assert _MODULE._get_json("https://example.invalid/synthetic") == {"synthetic": True}
    assert attempts == [60] * min(len(schedule) + 1, 3)
    assert sleeps == expected_sleeps


def test_invalid_response_is_terminal_without_retry(monkeypatch) -> None:
    calls: list[int] = []

    def response(_request, *, timeout: int):
        calls.append(timeout)
        return io.BytesIO(b"[]")

    monkeypatch.setattr(_MODULE, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(_MODULE, "urlopen", response)
    monkeypatch.setattr(_MODULE.time, "sleep", lambda _: pytest.fail("invalid data must not retry"))
    with pytest.raises(TypeError, match="must be an object"):
        _MODULE._get_json("https://example.invalid/synthetic")
    assert calls == [60]


@pytest.mark.parametrize("reverse", [False, True], ids=["forward", "reverse"])
@pytest.mark.parametrize("workers", [1, 2])
def test_subdivision_cache_resume_replays_across_completion_orders(
    tmp_path: Path, monkeypatch, reverse: bool, workers: int
) -> None:
    root = _MODULE.Cell(0.0, 0.0, 2.0, 2.0)
    children = root.subdivide()
    pages = {
        root.centre: [{"id": "999"}] * 100,
        children[0].centre: [{"id": "2"}, {"id": "1"}],
        children[1].centre: [{"id": "3"}, {"id": "2"}],
        children[2].centre: [],
        children[3].centre: [],
    }
    completions: list[tuple[float, float]] = []
    worker_budgets: list[int] = []

    class ScriptedExecutor:
        """Keep map's ordered results while prescribing task completion order without threads."""

        def __init__(self, *, max_workers: int) -> None:
            worker_budgets.append(max_workers)

        def __enter__(self):
            return self

        def __exit__(self, *_args) -> None:
            return None

        def map(self, function, items):
            ordered = list(items)
            completion_order = ordered[::-1] if reverse else ordered
            results = {cell: function(cell) for cell in completion_order}
            return iter(results[cell] for cell in ordered)

    def getter(url: str) -> dict:
        query = parse_qs(urlsplit(url).query)
        centre = (float(query["x"][0]), float(query["y"][0]))
        completions.append(centre)
        return {"vectorQuery": {"layers": {str(_MODULE.LAYER_ID): {"features": pages[centre]}}}}

    monkeypatch.setattr(_MODULE, "initial_cells", lambda: [root])
    monkeypatch.setattr(_MODULE, "EXPECTED_DIGITISED_FEATURE_COUNT", 3)
    monkeypatch.setattr(_MODULE, "ThreadPoolExecutor", ScriptedExecutor)
    fresh = tmp_path / "fresh"
    result = _MODULE.fetch_all_polygons(
        "synthetic", getter=getter, workers=workers, cache_dir=fresh
    )
    assert result == [{"id": "1"}, {"id": "2"}, {"id": "3"}]
    expected_order = [child.centre for child in children]
    assert completions == [root.centre, *(expected_order[::-1] if reverse else expected_order)]
    assert worker_budgets == [workers, workers]

    replay = _MODULE.fetch_all_polygons(
        "synthetic",
        getter=lambda _: pytest.fail("a complete cache must not make a request"),
        workers=workers,
        cache_dir=fresh,
    )
    assert replay == result

    partial = tmp_path / "partial"
    partial.mkdir()
    for cached in (root, children[0]):
        (partial / cached.cache_name).write_bytes((fresh / cached.cache_name).read_bytes())
    completions.clear()
    resumed = _MODULE.fetch_all_polygons(
        "synthetic", getter=getter, workers=workers, cache_dir=partial
    )
    assert resumed == result
    remaining = [child.centre for child in children[1:]]
    assert completions == (remaining[::-1] if reverse else remaining)
    assert {p.name: p.read_bytes() for p in fresh.iterdir()} == {
        p.name: p.read_bytes() for p in partial.iterdir()
    }


def test_incomplete_and_capped_traversals_do_not_publish_success(
    tmp_path: Path, monkeypatch
) -> None:
    root = _MODULE.Cell(0.0, 0.0, 2.0, 2.0, depth=7)
    monkeypatch.setattr(_MODULE, "initial_cells", lambda: [root])
    monkeypatch.setattr(_MODULE, "EXPECTED_DIGITISED_FEATURE_COUNT", 3)

    def payload(features: list[dict]) -> dict:
        return {"vectorQuery": {"layers": {str(_MODULE.LAYER_ID): {"features": features}}}}

    with pytest.raises(ValueError, match="got 2"):
        _MODULE.fetch_all_polygons(
            "synthetic",
            getter=lambda _: payload([{"id": "1"}, {"id": "2"}]),
            workers=1,
            cache_dir=tmp_path / "incomplete",
        )
    with pytest.raises(ValueError, match="remained capped"):
        _MODULE.fetch_all_polygons(
            "synthetic",
            getter=lambda _: payload([{"id": "1"}] * 100),
            workers=1,
            cache_dir=tmp_path / "capped",
        )


def test_invalid_cache_fails_without_network_fallback(tmp_path: Path) -> None:
    cell = _MODULE.Cell(0.0, 0.0, 2.0, 2.0)
    (tmp_path / cell.cache_name).write_text(json.dumps({"invalid": "page"}), encoding="utf-8")
    with pytest.raises(TypeError, match="Invalid cached rurality page"):
        _MODULE._query_cell(
            cell, "synthetic", lambda _: pytest.fail("invalid cache must fail closed"), tmp_path
        )
