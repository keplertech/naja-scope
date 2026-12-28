# Development

```sh
# from a checkout
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/python -m pytest -q
```

The full test suite runs against a plain `pip install` of `najaeda` — no native
build required. The CVA6 cross-hierarchy cone regression
(`tests/test_zzz_cone_cva6.py`) is slow and skips automatically unless a CVA6
snapshot is present.

To run the `profile_perf32_obi` regression, point
`NAJA_SCOPE_CVA6_PERF32_REPO` at a prepared CVA6 checkout with its pinned
dependencies and run `pytest -q tests/test_zzz_seed_cva6.py`. The test loads
`cva6_example_obi` and resolves the LSU by model before querying
`data_misaligned`. With CVA6 commit `af70530a7e9db1bb3facfb978321e54b677df841`
and najaeda 0.8.10, the bit has one `naja_mux2__w1` driver and zero loads.
The query reports `no_loads` and the read in `load_store_unit.sv:710`,
including source-linked exception logic and a follow-up cone query.

CI tests every supported Python version on Linux x86_64, plus native platform
lanes for Linux x86_64/aarch64, macOS arm64, and Windows x86_64.
