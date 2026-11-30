# SPDX-License-Identifier: Apache-2.0
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
UART_SV = os.path.join(FIXTURES, "uart.sv")


@pytest.fixture
def uart_session():
    """A freshly loaded uart design for each test that needs it.

    The naja universe is process-global and other test modules load different
    designs (gate netlists, intent fixtures) into it, so a cached session-scoped
    fixture would hand later tests whatever design ran last — order- and
    platform-dependent breakage. Reloading the ~110-line uart is ~0.02s, so we
    just (re)load it per test and stay isolated."""
    from naja_scope.session import SESSION

    SESSION.reset()
    SESSION.load_systemverilog([UART_SV])
    yield SESSION


@pytest.fixture(scope="module")
def cva6_session():
    """A fresh snapshot; explicit layouts retain exact legacy/main goldens."""
    from naja_scope import api

    snapshot = os.environ.get("NAJA_SCOPE_CVA6_SNAPSHOT") or os.path.join(
        os.path.dirname(__file__), "..", "internal", "eval", ".cache",
        "cva6-small", "snapshot")
    if not os.path.isfile(os.path.join(snapshot, "snl.mf")):
        if os.environ.get("NAJA_SCOPE_CVA6_SNAPSHOT"):
            pytest.fail(f"Requested CVA6 snapshot is absent: {snapshot}")
        pytest.skip("CVA6 snapshot absent; skipping slow regression")
    api.SESSION.reset()
    try:
        try:
            api.load_snapshot(snapshot)
        except RuntimeError as exc:
            if (not os.environ.get("NAJA_SCOPE_CVA6_SNAPSHOT")
                    and "Incompatible SNL snapshot producer" in str(exc)):
                pytest.skip(f"CVA6 snapshot is stale: {exc}")
            raise
        layout = os.environ.get("NAJA_SCOPE_CVA6_LAYOUT", "release")
        expected = {
            "release": (21, 10, {"and_2": 5, "not_1": 4, "or_2": 1, "naja_mux2__w111": 1}),
            "main-rv32": (13, 8, {"and_2": 3, "not_1": 2}),
            "main-rv64": (11, 9, {"and_2": 1, "not_1": 1}),
        }[layout]
        if layout == "release":
            path = ["cva6"]
            assert api.status()["top"]["name"] == "cva6"
        else:
            path = ["cva6_example_axi"]
            assert api.status()["top"]["name"] == path[0]
            for model in ("cva6_top", "cva6", "cva6_pipeline"):
                children = api.get_hierarchy(path=path, depth=1, limit=100)["root"]["children"]
                matches = [c for c in children if c["model"] == model]
                assert len(matches) == 1
                path = matches[0]["path"]
        yield {"path": path, "layout": layout, "expected": expected}
    finally:
        api.SESSION.reset()
