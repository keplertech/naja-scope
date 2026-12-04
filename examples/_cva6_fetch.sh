#!/usr/bin/env bash
# examples/_cva6_fetch.sh — shared setup for the CVA6 demo scripts. Sourced by
# cva6_demo.sh and cva6_demo_agent.sh, not meant to be run directly.
#
# Clones CVA6 at a pinned upstream revision (unless CVA6_REPO_DIR already points at
# a checkout) and exports the env vars naja-scope's flist ${VAR} substitution
# needs. Only the submodules the profile_rva20s64 config actually pulls in
# are initialized (hpdcache for the cache subsystem, cvfpu + its nested
# fpu_div_sqrt_mvp submodule for the F/D FPU) — not the corev_apu/verif/docs
# submodule set, which naja-scope never parses.

CVA6_REF="${CVA6_REF:-c6ef9a6b53272c1e708ef2ba85229a57eb4a4f4f}"
CVA6_REPO_URL="${CVA6_REPO_URL:-https://github.com/openhwfoundation/cva6.git}"
_CVA6_CLONED=0

if [ -z "${CVA6_REPO_DIR:-}" ]; then
  CVA6_REPO_DIR="$(mktemp -d)/cva6"
  echo "Cloning $CVA6_REPO_URL @ $CVA6_REF into $CVA6_REPO_DIR ..." >&2
  git init --quiet "$CVA6_REPO_DIR"
  git -C "$CVA6_REPO_DIR" remote add origin "$CVA6_REPO_URL"
  git -C "$CVA6_REPO_DIR" fetch --quiet --depth 1 origin "$CVA6_REF"
  git -C "$CVA6_REPO_DIR" checkout --quiet --detach FETCH_HEAD
  git -C "$CVA6_REPO_DIR" submodule update --init --quiet --depth 1 -- \
    core/cache_subsystem/hpdcache core/cvfpu
  git -C "$CVA6_REPO_DIR/core/cvfpu" submodule update --init --quiet --depth 1 -- \
    src/fpu_div_sqrt_mvp
  _CVA6_CLONED=1
else
  echo "Using existing CVA6 checkout: $CVA6_REPO_DIR" >&2
fi

if [ -d "$CVA6_REPO_DIR/config/target" ]; then
  TARGET_CFG="${TARGET_CFG:-profile_rva20s64}"
  CVA6_TOP=cva6_example_axi
else
  TARGET_CFG="${TARGET_CFG:-cv64a6_imafdc_sv39}"
  CVA6_TOP=cva6
fi

# This patch is part of CVA6's own build preparation; see its
# flows/repo_config/dependencies.yml submodule_patches. Never patch a user checkout.
_CVA6_PATCH="$CVA6_REPO_DIR/verif/patches/hpdcache-bufferable-attribute.patch"
if [ -f "$_CVA6_PATCH" ]; then
  _CVA6_PATCH="$(cd "$(dirname "$_CVA6_PATCH")" && pwd)/$(basename "$_CVA6_PATCH")"
  _CVA6_HPD="$CVA6_REPO_DIR/core/cache_subsystem/hpdcache"
  if git -C "$_CVA6_HPD" apply --reverse --check "$_CVA6_PATCH" 2>/dev/null; then
    : # Already prepared by the upstream flow.
  elif [ "$_CVA6_CLONED" = 1 ]; then
    git -C "$_CVA6_HPD" apply --check "$_CVA6_PATCH"
    git -C "$_CVA6_HPD" apply "$_CVA6_PATCH"
  else
    echo "CVA6 needs its upstream HPDcache preparation: $_CVA6_PATCH" >&2
    echo "Run CVA6's dependency setup, or unset CVA6_REPO_DIR for an isolated clone." >&2
    return 1
  fi
fi

echo "CVA6 revision: $(git -C "$CVA6_REPO_DIR" rev-parse HEAD); config: $TARGET_CFG; top: $CVA6_TOP" >&2
export CVA6_REPO_DIR TARGET_CFG CVA6_TOP
export HPDCACHE_DIR="${HPDCACHE_DIR:-$CVA6_REPO_DIR/core/cache_subsystem/hpdcache}"
