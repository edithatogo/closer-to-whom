"""Protect the byte format of existing provenance fingerprints."""

from __future__ import annotations

import math
import random
import struct
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any

import pytest

from closer_to_whom.provenance import canonical_json_bytes, sha256_bytes


def test_canonical_json_keeps_historical_bytes() -> None:
    """Retain key ordering, UTF-8, float notation, nulls and ISO date spelling."""
    fixtures: list[tuple[Any, bytes]] = [
        ({"z": {"b": 2, "a": 1}, "a": "Māori"}, b'{"a":"M\xc4\x81ori","z":{"a":1,"b":2}}'),
        (
            [0.0, -0.0, 1.0, 1e-4, 1e-5, 1e-6, 1e-7, 1e15, 1e16, 1e20],
            b"[0.0,-0.0,1.0,0.0001,0.00001,1e-6,1e-7,1000000000000000.0,1e+16,1e+20]",
        ),
        ([math.nan, math.inf, -math.inf], b"[null,null,null]"),
        (
            [
                date(2026, 12, 17),
                datetime(2026, 12, 17, 1, 2, 3, 12345, tzinfo=UTC),
                datetime(2026, 12, 17, 1, 2, 3, tzinfo=timezone(timedelta(hours=12))),
                time(1, 2, 3),
            ],
            b'["2026-12-17","2026-12-17T01:02:03.012345+00:00",'
            b'"2026-12-17T01:02:03+12:00","01:02:03"]',
        ),
        ([-(2**63), 2**64 - 1], b"[-9223372036854775808,18446744073709551615]"),
    ]
    for value, expected in fixtures:
        assert canonical_json_bytes(value) == expected


def test_canonical_json_matches_historical_float_fingerprint() -> None:
    """Use a fixed benign float corpus captured from the previous encoder."""
    rng = random.Random(20261217)
    values = [struct.unpack("!d", rng.getrandbits(64).to_bytes(8, "big"))[0] for _ in range(20000)]
    finite_values = [value for value in values if math.isfinite(value)]
    assert sha256_bytes(canonical_json_bytes(finite_values)) == (
        "bfab4b721804f11e00c67544d8e54acf984c303bb2049c6a0074963b6f8f05fe"
    )


def test_canonical_json_rejects_non_json_values() -> None:
    """Do not silently expand the fingerprint input contract during migration."""
    for value in (b"bytes", {1: "key"}, object(), 2**64, -(2**63) - 1, time(tzinfo=UTC)):
        with pytest.raises(TypeError):
            canonical_json_bytes(value)
