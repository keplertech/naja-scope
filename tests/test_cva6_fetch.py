# SPDX-License-Identifier: Apache-2.0
"""Existing checkouts must never be patched or switched by demo setup."""
import os
from pathlib import Path
import subprocess


FETCH = Path(__file__).resolve().parents[1] / "examples" / "_cva6_fetch.sh"


def test_existing_checkout_requires_upstream_preparation(tmp_path):
    repo = tmp_path / "cva6"
    hpd = repo / "core/cache_subsystem/hpdcache"
    hpd.mkdir(parents=True)
    (repo / "config/target").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test",
                    "-c", "user.email=test@example.com", "commit", "-qm",
                    "fixture", "--allow-empty"], check=True)
    subprocess.run(["git", "init", "-q", str(hpd)], check=True)
    source = hpd / "request.sv"
    source.write_text("old\n")
    patch = repo / "verif/patches/hpdcache-bufferable-attribute.patch"
    patch.parent.mkdir(parents=True)
    patch.write_text("diff --git a/request.sv b/request.sv\n"
                     "--- a/request.sv\n+++ b/request.sv\n"
                     "@@ -1 +1 @@\n-old\n+new\n")
    env = {k: v for k, v in os.environ.items()
           if k not in {"TARGET_CFG", "CVA6_REF", "CVA6_TOP", "HPDCACHE_DIR"}}
    env["CVA6_REPO_DIR"] = str(repo)
    command = ["bash", "-c", 'set -eu; source "$1"', "bash", str(FETCH)]
    revision = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"])
    result = subprocess.run(command, env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "upstream HPDcache preparation" in result.stderr
    assert source.read_text() == "old\n"
    assert subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"]) == revision

    # Once prepared externally, repeated demo setup succeeds without mutation.
    subprocess.run(["git", "-C", str(hpd), "apply", str(patch)], check=True)
    for _ in range(2):
        result = subprocess.run(command, env=env, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        assert "config: profile_rva20s64; top: cva6_example_axi" in result.stderr
        assert source.read_text() == "new\n"
        assert subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"]) == revision
