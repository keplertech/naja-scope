#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Fair, auditable agent comparison: naja-scope versus source analysis.

The runner deliberately separates the agent provider from the tool arm.  Every
configured model runs both arms with the same question, design context, process
environment, timeout, reasoning effort, and (where supported) turn limit.

Supported agent CLIs:
  anthropic:<model>  -> Claude Code (`claude -p`)
  openai:<model>     -> Codex CLI (`codex exec`)
  mistral:<model>    -> Mistral Vibe (`vibe -p`), against the Mistral API or
                        any OpenAI-compatible server such as llama-server

Real runs spend model credits.  Use --dry-run to validate the matrix, scoring,
commands, repository revision, and design configuration without starting an
agent or loading the design.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
from importlib import metadata as importlib_metadata
import json
import os
from pathlib import Path
import platform
import random
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from typing import Any, Iterable


HERE = Path(__file__).resolve().parent
REPO = HERE.parent

SCOPE_TOOLS = [
    "status", "resolve", "find", "get_hierarchy", "get_drivers",
    "get_loads", "trace_cone", "get_source", "get_module_card",
    "get_stats", "get_intent",
]
CLAUDE_SCOPE_ALLOWED = ",".join(
    f"mcp__naja-scope__{name}" for name in SCOPE_TOOLS)
CLAUDE_SCOPE_DENIED = ",".join(
    ["Bash", "Read", "Edit", "Write", "Glob", "Grep", "WebFetch",
     "WebSearch", "Task"])

PROVIDER_CLIS = {"anthropic": "claude", "openai": "codex", "mistral": "vibe"}

# Mistral Vibe 3.x ("unified execution") always offers the model the same
# top-level catalog: search_tool_functions, run_typescript, read_file,
# write_file, edit, bash and skill.  `enabled_tools` cannot remove those names,
# but the runtime denies every builtin outside it.  MCP tools are matched by
# their display name `<server>_<tool>`.
VIBE_MCP_SERVER = "naja_scope"
VIBE_SCOPE_ENABLED = [f"{VIBE_MCP_SERVER}_{name}" for name in SCOPE_TOOLS]
# The same read-only capabilities as Claude's Bash,Read,Grep,Glob source arm
# (Vibe has no separate glob tool; `find` through bash covers it).
VIBE_SOURCE_ENABLED = ["bash", "read_file", "grep"]
VIBE_SHELL_OR_FILE = {
    "bash", "read_file", "write_file", "edit", "grep", "skill", "web_fetch",
    "web_search", "fetch",
}
VIBE_FORBIDDEN_PREFIXES = ("file_system.", "process.", "skill.", "web.")
VIBE_WRITE_TOOLS = {"write_file", "edit", "file_system.write_file",
                    "file_system.edit"}


@dataclass(frozen=True)
class MistralSettings:
    """How the mistral provider reaches its model.

    The defaults target the Mistral API.  Point `api_base` at an
    OpenAI-compatible endpoint (for example llama-server's /v1) to drive a
    local open-weights model with the same harness.
    """
    api_base: str = "https://api.mistral.ai/v1"
    api_key_env: str = "MISTRAL_API_KEY"
    input_price: float = 0.0
    output_price: float = 0.0
    temperature: float | None = None

    @property
    def backend(self) -> str:
        return "mistral" if "api.mistral.ai" in self.api_base else "generic"


@dataclass(frozen=True)
class AgentSpec:
    provider: str
    model: str

    @property
    def key(self) -> str:
        return f"{self.provider}:{self.model}"


def parse_agent_spec(text: str) -> AgentSpec:
    provider, sep, model = text.partition(":")
    if not sep or not provider or not model:
        raise argparse.ArgumentTypeError(
            "agent must be PROVIDER:MODEL, for example "
            "anthropic:claude-sonnet-4-6")
    provider = provider.lower()
    if provider not in PROVIDER_CLIS:
        raise argparse.ArgumentTypeError(
            f"unsupported provider {provider!r}; use "
            f"{', '.join(sorted(PROVIDER_CLIS))}")
    return AgentSpec(provider, model)


def _expand(value: Any, source_root: Path) -> Any:
    if isinstance(value, str):
        return value.replace("${SOURCE_ROOT}", str(source_root))
    if isinstance(value, list):
        return [_expand(item, source_root) for item in value]
    if isinstance(value, dict):
        return {key: _expand(item, source_root) for key, item in value.items()}
    return value


def load_config(path: Path, source_root: Path) -> dict[str, Any]:
    config = json.loads(path.read_text(encoding="utf-8"))
    config = _expand(config, source_root.resolve())
    required = {"id", "label", "load", "environment", "questions"}
    missing = sorted(required - set(config))
    if missing:
        raise ValueError(f"design config lacks: {', '.join(missing)}")
    if not config["questions"]:
        raise ValueError("design config has no questions")
    return config


def git_metadata(path: Path) -> dict[str, Any]:
    def run(*args: str) -> str:
        proc = subprocess.run(
            ["git", "-C", str(path), *args], capture_output=True, text=True)
        return proc.stdout.strip() if proc.returncode == 0 else ""

    revision = run("rev-parse", "HEAD")
    dirty_lines = run("status", "--short").splitlines()
    return {
        "revision": revision or None,
        "dirty": bool(dirty_lines),
        "dirty_paths": len(dirty_lines),
        "dirty_status": dirty_lines,
    }


def config_fingerprint(config: dict[str, Any], source: dict[str, Any]) -> str:
    design = {key: config.get(key) for key in (
        "id", "label", "configuration", "load", "environment")}
    material = json.dumps(
        {"design": design, "source": source}, sort_keys=True,
        separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(material.encode()).hexdigest()[:16]


def design_context(config: dict[str, Any], source: dict[str, Any]) -> str:
    load = config["load"]
    env = config.get("environment", {})
    lines = [
        f"Design: {config['label']} (id={config['id']})",
        f"Source revision: {source.get('revision') or 'unrecorded'}",
        f"Source tree dirty: {source.get('dirty', False)}",
        f"Top module: {load.get('top')}",
        f"Configuration: {config.get('configuration', 'unspecified')}",
        f"File list: {load.get('flist')}",
        "Elaboration environment:",
    ]
    lines.extend(f"  {key}={value}" for key, value in sorted(env.items()))
    if config.get("source_guidance"):
        lines.append("Source-analysis guidance:")
        lines.extend(f"  - {item}" for item in config["source_guidance"])
    if config.get("excluded_artifacts"):
        lines.append("Artifacts that are not evidence for this configuration:")
        lines.extend(f"  - {item}" for item in config["excluded_artifacts"])
    return "\n".join(lines)


def agent_prompt(
    arm: str,
    question: dict[str, Any],
    config: dict[str, Any],
    source: dict[str, Any],
) -> str:
    context = design_context(config, source)
    common = (
        "Work carefully until you have the strongest evidence available. "
        "Do not use the network. End with exactly one final line in the form "
        "ANSWER: <concise answer>.\n\n"
    )
    if arm == "source":
        role = (
            "You are the source-analysis arm of a controlled hardware-design "
            "benchmark. You have the complete, exact configuration below. "
            "Use any useful read-only local analysis: rg/grep, file reads, "
            "find, git, awk/sed, shell pipelines, and read-only scripts or "
            "one-liners. Follow the configured file list, includes, defines, "
            "packages, generate conditions, and parameter flow. You may inspect "
            "a generated artifact only when its metadata proves that it was "
            "built from this exact revision and configuration. Do not use "
            "naja-scope, another netlist database, an HDL elaborator, synthesis, "
            "or simulation. If source text cannot establish a post-elaboration "
            "fact, explain that limitation instead of guessing.\n\n"
        )
    elif arm == "scope":
        role = (
            "You are the naja-scope arm of a controlled hardware-design "
            "benchmark. Query only the naja-scope MCP tools. The design is "
            "already loaded with the exact configuration below. Do not use "
            "shell commands, direct file reads, repository search, other MCP "
            "servers, or the network. Use get_source only for the bounded source "
            "excerpt associated with a resolved design object.\n\n"
        )
    else:
        raise ValueError(f"unknown arm: {arm}")
    return (
        role + common + "EXACT DESIGN CONTEXT\n" + context +
        "\n\nQUESTION\n" + question["question"].strip())


# `ANSWER:` at the start of a line, also when wrapped in Markdown emphasis or a
# quote/heading marker (`**ANSWER:**`, `**ANSWER**:`, `> ANSWER:`).
ANSWER_MARKER = re.compile(
    r"(?im)^[ \t]*(?:[*_>#]+[ \t]*)?ANSWER[*_]*[ \t]*:[ \t]*(?:[*_]+[ \t]*)?")


def extract_answer(text: str) -> str | None:
    """Return the last ANSWER block, including multiline continuations.

    The old harness kept only the first line, creating a false negative when an
    agent put a code block after ``ANSWER:``.  Missing markers are review items,
    not automatic failures.
    """
    matches = list(re.finditer(ANSWER_MARKER, text or ""))
    if not matches:
        return None
    answer = (text or "")[matches[-1].end():].strip()
    return re.sub(r"[*_]+$", "", answer).strip()


def score_answer(text: str, check: dict[str, Any]) -> tuple[str, str]:
    answer = extract_answer(text)
    if answer is None:
        return "review", "missing final ANSWER marker"
    normalized = re.sub(r"\s+", " ", answer.lower()).strip()
    ctype = check.get("type")
    if ctype == "contains_all":
        ok = all(str(term).lower() in normalized for term in check["terms"])
    elif ctype == "any_of":
        ok = any(all(str(term).lower() in normalized for term in group)
                 for group in check["groups"])
    elif ctype == "regex_all":
        ok = all(re.search(pattern, answer, re.I | re.S)
                 for pattern in check["patterns"])
    elif ctype == "primary_numeric":
        numbers = re.findall(r"(?<![A-Za-z_])-?\d[\d,]*(?:\.\d+)?", answer)
        if not numbers:
            return "review", "no numeric value in final answer"
        expected = float(check["value"])
        actual = float(numbers[0].replace(",", ""))
        ok = abs(actual - expected) <= float(check.get("tol", 0))
    else:
        raise ValueError(f"unknown check type: {ctype!r}")
    if ok:
        for pattern in check.get("reject_patterns", []):
            if re.search(pattern, answer, re.I | re.S):
                return "fail", f"matched rejection pattern: {pattern}"
        return "pass", "deterministic check passed"
    return "fail", "deterministic check failed"


def _claude_command(
    binary: str,
    spec: AgentSpec,
    arm: str,
    prompt: str,
    cwd: Path,
    source_root: Path,
    mcp_config: Path | None,
    max_turns: int,
    effort: str,
) -> list[str]:
    cmd = [
        binary, "-p", prompt, "--model", spec.model, "--effort", effort,
        "--output-format", "stream-json", "--verbose",
        "--no-session-persistence", "--restricted", "--disable-slash-commands",
        "--permission-mode", "dontAsk", "--max-turns", str(max_turns),
    ]
    if arm == "source":
        cmd += ["--strict-mcp-config", "--tools", "Bash,Read,Grep,Glob",
                "--add-dir", str(source_root)]
    else:
        if mcp_config is None:
            raise ValueError("scope arm requires an MCP config")
        cmd += [
            "--strict-mcp-config", "--mcp-config", str(mcp_config),
            "--tools", CLAUDE_SCOPE_ALLOWED,
            "--allowedTools", CLAUDE_SCOPE_ALLOWED,
            "--disallowedTools", CLAUDE_SCOPE_DENIED,
        ]
    return cmd


def _toml_string(value: str) -> str:
    return json.dumps(value)


def _codex_command(
    binary: str,
    spec: AgentSpec,
    arm: str,
    prompt: str,
    cwd: Path,
    source_root: Path,
    mcp_url: str | None,
    effort: str,
    last_message: Path,
) -> list[str]:
    agent_cwd = source_root if arm == "source" else cwd
    cmd = [
        binary, "exec", "--json", "--ephemeral", "--ignore-user-config",
        "--ignore-rules", "--skip-git-repo-check", "--model", spec.model,
        "--sandbox", "read-only", "--cd", str(agent_cwd),
        "--output-last-message", str(last_message),
        "-c", f"model_reasoning_effort={_toml_string(effort)}",
    ]
    if arm == "scope":
        if not mcp_url:
            raise ValueError("scope arm requires an MCP URL")
        cmd += ["-c", f"mcp_servers.naja_scope.url={_toml_string(mcp_url)}"]
    cmd.append(prompt)
    return cmd


VIBE_MODEL_ALIAS = "bench-model"


def vibe_paths(cwd: Path) -> dict[str, Path]:
    """Per-run Vibe state, all inside the run's throwaway scratch directory."""
    return {"home": cwd / "vibe-home", "export": cwd / "vibe-export",
            "work": cwd / "work"}


def vibe_config_toml(
    spec: AgentSpec,
    arm: str,
    mcp_url: str | None,
    settings: MistralSettings,
) -> str:
    """An isolated, non-interactive Vibe configuration for one run.

    Every run gets a fresh VIBE_HOME, so no user config, skills, plugins,
    connectors or session history leak in.  Telemetry, update checks,
    subagents and background processes are off; `outside_workdir = "deny"`
    keeps file and shell tools inside the agent's working directory.
    """
    enabled = VIBE_SCOPE_ENABLED if arm == "scope" else VIBE_SOURCE_ENABLED
    q = _toml_string
    lines = [
        f"active_model = {q(VIBE_MODEL_ALIAS)}",
        "enable_telemetry = false",
        "enable_update_checks = false",
        "enable_auto_update = false",
        "enable_otel = false",
        "enable_connectors = false",
        "enable_subagents = false",
        "enable_background_processes = false",
        "enable_notifications = false",
        "enable_pr_monitoring = false",
        "include_project_context = false",
        "show_greeting = false",
        f"enable_mcp = {'true' if arm == 'scope' else 'false'}",
        'outside_workdir = "deny"',
        "enabled_tools = [" + ", ".join(q(name) for name in enabled) + "]",
        "",
        "[[providers]]",
        'name = "bench"',
        f"api_base = {q(settings.api_base)}",
        f"api_key_env_var = {q(settings.api_key_env)}",
        f"backend = {q(settings.backend)}",
        "",
        "[[models]]",
        f"name = {q(spec.model)}",
        'provider = "bench"',
        f"alias = {q(VIBE_MODEL_ALIAS)}",
        f"input_price = {settings.input_price}",
        f"output_price = {settings.output_price}",
        'thinking = "off"',
    ]
    if settings.temperature is not None:
        lines.append(f"temperature = {settings.temperature}")
    if arm == "scope":
        if not mcp_url:
            raise ValueError("scope arm requires an MCP URL")
        lines += [
            "",
            "[[mcp_servers]]",
            f"name = {q(VIBE_MCP_SERVER)}",
            'transport = "streamable-http"',
            f"url = {q(mcp_url)}",
            "startup_timeout_sec = 60",
            "tool_timeout_sec = 300",
        ]
    # Headless runs cannot answer approval prompts; grant exactly the enabled
    # tools instead of using --auto-approve, which would bypass the ceiling.
    for name in enabled:
        lines += ["", f"[tools.{name}]", 'permission = "always"']
    return "\n".join(lines) + "\n"


def _mistral_command(
    binary: str,
    spec: AgentSpec,
    arm: str,
    prompt: str,
    cwd: Path,
    source_root: Path,
    mcp_url: str | None,
    max_turns: int,
    timeout: int,
    settings: MistralSettings,
) -> list[str]:
    paths = vibe_paths(cwd)
    paths["home"].mkdir(parents=True, exist_ok=True)
    (paths["home"] / "config.toml").write_text(
        vibe_config_toml(spec, arm, mcp_url, settings), encoding="utf-8")
    agent_cwd = source_root if arm == "source" else paths["work"]
    agent_cwd.mkdir(parents=True, exist_ok=True)
    return [
        binary, "-p", prompt, "--output", "streaming",
        "--max-turns", str(max_turns), "--time-limit", str(timeout),
        "--output-dir", str(paths["export"]), "--workdir", str(agent_cwd),
        "--model", VIBE_MODEL_ALIAS, "--trust",
    ]


def agent_env(spec: AgentSpec, cwd: Path) -> dict[str, str]:
    """Extra environment for one agent process."""
    if spec.provider == "mistral":
        return {"VIBE_HOME": str(vibe_paths(cwd)["home"])}
    return {}


def build_command(
    spec: AgentSpec,
    arm: str,
    prompt: str,
    cwd: Path,
    source_root: Path,
    mcp_url: str | None,
    mcp_config: Path | None,
    max_turns: int,
    effort: str,
    last_message: Path,
    timeout: int = 900,
    mistral: MistralSettings | None = None,
) -> list[str]:
    binary = shutil.which(PROVIDER_CLIS[spec.provider])
    if not binary:
        raise FileNotFoundError(f"{spec.provider} CLI is not installed")
    if spec.provider == "anthropic":
        return _claude_command(binary, spec, arm, prompt, cwd, source_root,
                               mcp_config, max_turns, effort)
    if spec.provider == "mistral":
        return _mistral_command(binary, spec, arm, prompt, cwd, source_root,
                                mcp_url, max_turns, timeout,
                                mistral or MistralSettings())
    return _codex_command(binary, spec, arm, prompt, cwd, source_root,
                          mcp_url, effort, last_message)


def _json_lines(text: str) -> list[dict[str, Any]]:
    events = []
    for line in text.splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            events.append(value)
    return events


def _usage_from_claude(events: list[dict[str, Any]]) -> dict[str, Any]:
    result = next((event for event in reversed(events)
                   if event.get("type") == "result"), {})
    models = result.get("modelUsage") or {}
    if models:
        input_tokens = sum(
            (item.get("inputTokens") or 0) +
            (item.get("cacheReadInputTokens") or 0) +
            (item.get("cacheCreationInputTokens") or 0)
            for item in models.values())
        output_tokens = sum((item.get("outputTokens") or 0)
                            for item in models.values())
    else:
        usage = result.get("usage") or {}
        input_tokens = sum(usage.get(key) or 0 for key in (
            "input_tokens", "cache_read_input_tokens",
            "cache_creation_input_tokens"))
        output_tokens = usage.get("output_tokens") or 0
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "turns": result.get("num_turns"),
        "cost_usd": result.get("total_cost_usd"),
        "terminal_reason": result.get("terminal_reason") or result.get("subtype"),
        "model_usage": models,
        "result_text": result.get("result") or "",
    }


def _walk_dicts(value: Any) -> Iterable[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk_dicts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_dicts(item)


def _usage_from_codex(events: list[dict[str, Any]]) -> dict[str, Any]:
    candidates = []
    for event in events:
        for item in _walk_dicts(event):
            if "input_tokens" in item and "output_tokens" in item:
                candidates.append(item)
    usage = max(candidates,
                key=lambda item: (item.get("input_tokens") or 0) +
                                 (item.get("output_tokens") or 0),
                default={})
    return {
        # OpenAI input_tokens already includes cached input; cached_input_tokens
        # is a subset and must not be added again.
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "cached_input_tokens": usage.get("cached_input_tokens"),
        "reasoning_output_tokens": usage.get("reasoning_output_tokens"),
        "turns": None,
        "cost_usd": None,
        "terminal_reason": events[-1].get("type") if events else None,
    }


def _usage_from_vibe(export: dict[str, Any]) -> dict[str, Any]:
    """Usage from Vibe's --output-dir export.json.

    Like OpenAI, Vibe's input_tokens already include cached input;
    cached_input_tokens is a subset and is not added again.
    """
    usage = export.get("usage") or {}
    return {
        "input_tokens": usage.get("input_tokens"),
        "output_tokens": usage.get("output_tokens"),
        "cached_input_tokens": usage.get("cached_input_tokens"),
        "turns": export.get("steps"),
        "cost_usd": export.get("cost_usd"),
        "terminal_reason": export.get("stop_reason") or export.get("outcome"),
        "vibe_version": export.get("vibe_version"),
        "vibe_exit_code": export.get("exit_code"),
        "vibe_error": export.get("error"),
    }


def _vibe_answer(events: list[dict[str, Any]]) -> str:
    """Text of the last assistant message in a Vibe --output streaming trace."""
    for event in reversed(events):
        if event.get("type") == "message" and event.get("role") == "assistant":
            parts = [part.get("text", "") for part in event.get("content") or []
                     if isinstance(part, dict) and part.get("type") == "text"]
            text = "\n".join(part for part in parts if part)
            if text.strip():
                return text
    return ""


def _vibe_tool_calls(journal: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Tool calls recorded in a Vibe session journal.

    `model` holds the calls the model emitted (run_typescript,
    search_tool_functions, read_file, ...).  `runtime` holds every tool the
    runtime was asked to execute, including calls made from inside
    run_typescript and calls it then denied.  A run_typescript program that
    uses the runtime's global `fetch` is reported as a pseudo-tool `fetch`.
    """
    model: list[str] = []
    runtime: list[str] = []
    for record in journal:
        payload = record.get("payload")
        if not isinstance(payload, dict):
            continue
        if record.get("type") == "action_intent" and payload.get("kind") == "tool":
            call = (payload.get("request") or {}).get("call") or {}
            if call.get("name"):
                runtime.append(str(call["name"]))
            elif call.get("tool_name"):
                # MCP/provided tools, usually called from run_typescript.
                group = call.get("group_name")
                runtime.append(f"{group}.{call['tool_name']}" if group
                               else str(call["tool_name"]))
        if record.get("type") == "action_result":
            outer = payload.get("result") or {}
            inner = outer.get("result") if isinstance(outer, dict) else None
            for part in (inner or {}).get("parts") or []:
                if not isinstance(part, dict) or part.get("type") != "tool_call":
                    continue
                name = str(part.get("name") or "")
                model.append(name)
                if name == "run_typescript":
                    try:
                        code = json.loads(part.get("arguments_json") or "{}").get("code", "")
                    except (json.JSONDecodeError, AttributeError):
                        code = str(part.get("arguments_json"))
                    if re.search(r"\bfetch\s*\(", code or ""):
                        runtime.append("fetch")
    return {"model": model, "runtime": runtime}


def _read_json_lines(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return _json_lines(path.read_text(encoding="utf-8", errors="replace"))


def vibe_compliance_warnings(arm: str, calls: dict[str, list[str]]) -> list[str]:
    """Isolation violations for a Vibe run; attempted-but-denied calls count."""
    warnings = []
    for name in calls.get("model", []) + calls.get("runtime", []):
        lowered = name.lower()
        if arm == "scope":
            if (lowered in VIBE_SHELL_OR_FILE
                    or lowered.startswith(VIBE_FORBIDDEN_PREFIXES)):
                warnings.append(f"scope arm used forbidden tool {name}")
        else:
            if "mcp" in lowered or VIBE_MCP_SERVER in lowered:
                warnings.append(f"source arm used MCP tool {name}")
            elif lowered in VIBE_WRITE_TOOLS:
                warnings.append(f"source arm used write tool {name}")
            elif lowered in {"fetch", "web_fetch", "web_search"}:
                warnings.append(f"source arm used network tool {name}")
    return sorted(set(warnings))


def trace_tool_names(provider: str, events: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for event in events:
        for item in _walk_dicts(event):
            if item.get("type") == "tool_use" and item.get("name"):
                names.append(str(item["name"]))
            item_type = str(item.get("type", ""))
            if item_type in {"command_execution", "CommandExecution"}:
                names.append("shell")
            elif "mcp" in item_type.lower():
                names.append(str(item.get("tool") or item.get("name") or item_type))
    return names


def compliance_warnings(arm: str, tool_names: list[str]) -> list[str]:
    warnings = []
    for name in tool_names:
        lowered = name.lower()
        if arm == "source" and "mcp" in lowered:
            warnings.append(f"source arm used MCP tool {name}")
        if arm == "scope" and (name == "shell" or lowered in {
                "bash", "read", "grep", "glob", "webfetch", "websearch"}):
            warnings.append(f"scope arm used forbidden tool {name}")
    return sorted(set(warnings))


def cli_version(spec: AgentSpec) -> str | None:
    binary = shutil.which(PROVIDER_CLIS[spec.provider])
    if not binary:
        return None
    proc = subprocess.run([binary, "--version"], capture_output=True, text=True)
    return (proc.stdout or proc.stderr).strip() or None


def package_version(name: str) -> str | None:
    try:
        return importlib_metadata.version(name)
    except importlib_metadata.PackageNotFoundError:
        return None


def run_one(
    spec: AgentSpec,
    arm: str,
    question: dict[str, Any],
    repetition: int,
    config: dict[str, Any],
    source: dict[str, Any],
    source_root: Path,
    outdir: Path,
    mcp_url: str | None,
    mcp_config: Path | None,
    max_turns: int,
    timeout: int,
    effort: str,
    mistral: MistralSettings | None = None,
) -> dict[str, Any]:
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_",
                  f"{spec.provider}_{spec.model}_{question['id']}_{arm}_r{repetition}")
    trace_path = outdir / f"{stem}.trace.jsonl"
    answer_path = outdir / f"{stem}.answer.txt"
    stderr_path = outdir / f"{stem}.stderr.txt"
    journal_path = outdir / f"{stem}.journal.jsonl"
    export_path = outdir / f"{stem}.export.json"
    vibe_journal: list[dict[str, Any]] = []
    vibe_export: dict[str, Any] = {}
    with tempfile.TemporaryDirectory(prefix="naja-scope-bench-") as scratch:
        cwd = Path(scratch)
        prompt = agent_prompt(arm, question, config, source)
        # Vibe enforces its own --time-limit; keep a slightly later hard stop.
        hard_timeout = timeout + 60 if spec.provider == "mistral" else timeout
        command = build_command(
            spec, arm, prompt, cwd, source_root, mcp_url, mcp_config,
            max_turns, effort, answer_path, timeout=timeout, mistral=mistral)
        env = os.environ.copy()
        env.update({str(key): str(value)
                    for key, value in config.get("environment", {}).items()})
        env.update(agent_env(spec, cwd))
        started = time.monotonic()
        try:
            agent_cwd = source_root if arm == "source" else cwd
            proc = subprocess.run(
                command, cwd=agent_cwd, env=env, capture_output=True, text=True,
                timeout=hard_timeout)
            stdout, stderr, timed_out = proc.stdout, proc.stderr, False
            returncode = proc.returncode
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout.decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr = exc.stderr.decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            timed_out, returncode = True, None
        wall_seconds = round(time.monotonic() - started, 3)
        if spec.provider == "mistral":
            export_dir = vibe_paths(cwd)["export"]
            export_file = export_dir / "export.json"
            if export_file.is_file():
                try:
                    vibe_export = json.loads(export_file.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    vibe_export = {}
            for chunk in sorted((export_dir / "session" / "journal").glob("*.jsonl")):
                vibe_journal.extend(_read_json_lines(chunk))
    trace_path.write_text(stdout, encoding="utf-8")
    stderr_path.write_text(stderr, encoding="utf-8")
    events = _json_lines(stdout)
    if spec.provider == "anthropic":
        usage = _usage_from_claude(events)
        answer = usage.pop("result_text")
        answer_path.write_text(answer, encoding="utf-8")
        tools = trace_tool_names(spec.provider, events)
        warnings = compliance_warnings(arm, tools)
    elif spec.provider == "mistral":
        journal_path.write_text(
            "".join(json.dumps(record) + "\n" for record in vibe_journal),
            encoding="utf-8")
        export_path.write_text(json.dumps(vibe_export, indent=2), encoding="utf-8")
        usage = _usage_from_vibe(vibe_export)
        answer = _vibe_answer(events)
        answer_path.write_text(answer, encoding="utf-8")
        calls = _vibe_tool_calls(vibe_journal)
        usage["model_tool_calls"] = calls["model"]
        tools = calls["runtime"]
        warnings = vibe_compliance_warnings(arm, calls)
        if returncode not in (None, 0) and usage.get("terminal_reason"):
            # Vibe exits non-zero when a turn/time limit stops the run; that
            # is an unfinished answer, not an agent crash.
            usage["nonzero_exit_reason"] = usage["terminal_reason"]
    else:
        usage = _usage_from_codex(events)
        answer = answer_path.read_text(encoding="utf-8") if answer_path.exists() else ""
        tools = trace_tool_names(spec.provider, events)
        warnings = compliance_warnings(arm, tools)
    redact_secret_files(
        [trace_path, stderr_path, answer_path, journal_path, export_path],
        mistral.api_key_env if mistral else None)
    score, score_reason = score_answer(answer, question["check"])
    terminal = str(usage.get("terminal_reason") or "")
    if spec.provider == "mistral" and "time" in terminal.lower():
        timed_out = True  # Vibe's own --time-limit stop (exit 3)
    if timed_out:
        score, score_reason = "invalid", "agent process timed out"
    elif returncode != 0:
        score, score_reason = "invalid", f"agent process exited {returncode}"
        if terminal:
            score_reason += f" ({terminal})"
    elif warnings:
        score, score_reason = "invalid", "; ".join(warnings)
    if warnings and score_reason not in ("; ".join(warnings),):
        score_reason += "; " + "; ".join(warnings)
    return {
        "provider": spec.provider,
        "model": spec.model,
        "arm": arm,
        "question_id": question["id"],
        "category": question.get("category"),
        "repetition": repetition,
        "score": score,
        "score_reason": score_reason,
        "answer": answer,
        "usage": usage,
        "tool_calls": len(tools),
        "tools": tools,
        "compliance_warnings": warnings,
        "wall_seconds": wall_seconds,
        "timed_out": timed_out,
        "returncode": returncode,
        "stderr_tail": stderr[-2000:],
        "trace": trace_path.name,
        "answer_file": answer_path.name,
        "stderr_file": stderr_path.name,
        **({"journal_file": journal_path.name, "export_file": export_path.name}
           if spec.provider == "mistral" else {}),
    }


def redact_secret_files(paths: Iterable[Path], env_var: str | None) -> None:
    """Defensively scrub an API key value from every saved artifact."""
    secret = os.environ.get(env_var or "") if env_var else None
    if not secret or len(secret) < 8:
        return
    for path in paths:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if secret in text:
            path.write_text(text.replace(secret, "[REDACTED]"), encoding="utf-8")


def served_model_id(settings: MistralSettings, model: str) -> dict[str, Any]:
    """Ask the endpoint which model actually answers for `model`.

    Mistral retires models by aliasing their IDs to a successor (in November
    2026 `labs-devstral-small-2512` silently answered as `mistral-medium-3-5`),
    so the requested ID alone does not prove what was measured.  This spends a
    single one-token completion.
    """
    import urllib.request

    key = os.environ.get(settings.api_key_env, "")
    body = json.dumps({"model": model, "max_tokens": 1, "messages": [
        {"role": "user", "content": "ok"}]}).encode()
    request = urllib.request.Request(
        settings.api_base.rstrip("/") + "/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 **({"Authorization": f"Bearer {key}"} if key else {})})
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            reply = json.loads(response.read().decode())
    except Exception as exc:  # noqa: BLE001 - report, never echo headers
        return {"requested": model, "served": None, "error": type(exc).__name__ + ": " + str(exc)[:300]}
    return {"requested": model, "served": reply.get("model"),
            "system_fingerprint": reply.get("system_fingerprint")}


class WarmServer:
    def __init__(self, config_path: Path, source_root: Path, outdir: Path,
                 host: str, port: int, timeout: int):
        self.ready = outdir / "server-ready.json"
        self.log = outdir / "server.log"
        self.host, self.port, self.timeout = host, port, timeout
        self.command = [
            sys.executable, str(HERE / "serve_design.py"),
            "--config", str(config_path), "--source-root", str(source_root),
            "--host", host, "--port", str(port),
            "--ready-file", str(self.ready),
        ]
        self.process: subprocess.Popen[str] | None = None
        self._log_handle = None

    def start(self) -> dict[str, Any]:
        try:
            with socket.create_server((self.host, self.port)):
                pass
        except OSError as exc:
            raise RuntimeError(
                f"cannot reserve warm-server address {self.host}:{self.port}: "
                f"{exc}") from exc
        self._log_handle = self.log.open("w", encoding="utf-8")
        self.process = subprocess.Popen(
            self.command, stdout=self._log_handle, stderr=subprocess.STDOUT,
            text=True)
        started = time.monotonic()
        ready: dict[str, Any] | None = None
        while time.monotonic() - started < self.timeout:
            if self.process.poll() is not None:
                raise RuntimeError(f"warm server exited; see {self.log}")
            if self.ready.exists():
                try:
                    ready = json.loads(self.ready.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    pass
            if ready:
                try:
                    with socket.create_connection(
                            (self.host, self.port), timeout=0.5):
                        return ready
                except OSError:
                    pass
            time.sleep(0.5)
        self.stop()
        raise TimeoutError(f"warm server not ready after {self.timeout}s")

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        if self._log_handle:
            self._log_handle.close()


def write_summary(outdir: Path, metadata: dict[str, Any],
                  results: list[dict[str, Any]]) -> None:
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for result in results:
        key = (result["provider"], result["model"], result["arm"])
        groups.setdefault(key, []).append(result)
    lines = [
        f"# Agent comparison: {metadata['design']['label']}", "",
        f"Configuration fingerprint: `{metadata['fingerprint']}`", "",
        "| Provider | Requested model | Models observed | CLI | Effort | Arm | "
        "Runs | Pass | Fail | Review/invalid | Input tokens | Output tokens | "
        "Tool calls | Wall s | Cost USD |",
        "|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    versions = metadata["agents"]
    for (provider, model, arm), rows in sorted(groups.items()):
        count = lambda status: sum(row["score"] == status for row in rows)
        observed = sorted({
            observed_model
            for row in rows
            for observed_model in (row["usage"].get("model_usage") or {model})
        })
        input_tokens = sum((row["usage"].get("input_tokens") or 0) for row in rows)
        output_tokens = sum((row["usage"].get("output_tokens") or 0) for row in rows)
        costs = [row["usage"].get("cost_usd") for row in rows
                 if row["usage"].get("cost_usd") is not None]
        cost = f"{sum(costs):.4f}" if costs else "n/a"
        lines.append(
            f"| {provider} | `{model}` | {', '.join(f'`{item}`' for item in observed)} | "
            f"{versions[f'{provider}:{model}'] or 'missing'} | {metadata['effort']} | "
            f"{arm} | {len(rows)} | {count('pass')} | {count('fail')} | "
            f"{count('review') + count('invalid')} | {input_tokens} | "
            f"{output_tokens} | {sum(row['tool_calls'] for row in rows)} | "
            f"{sum(row['wall_seconds'] for row in rows):.1f} | {cost} |")
    (outdir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (outdir / "summary.json").write_text(
        json.dumps({"metadata": metadata, "results": results}, indent=2),
        encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, required=True)
    parser.add_argument("--agent", type=parse_agent_spec, action="append", required=True,
                        help="repeatable PROVIDER:MODEL entry")
    parser.add_argument("--arm", choices=("both", "scope", "source"), default="both")
    parser.add_argument("--ids", nargs="*")
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument(
        "--start-repetition", type=int, default=1,
        help="number of the first repetition, to extend a series in a later "
             "invocation (use a distinct --seed)")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--effort", choices=("low", "medium", "high", "xhigh"),
                        default="high")
    parser.add_argument("--max-turns", type=int, default=24,
                        help="Claude Code and Mistral Vibe limit; Codex is "
                             "bounded by timeout")
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--server-ready-timeout", type=int, default=4500)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--out", type=Path, default=REPO / "benchmark-results")
    parser.add_argument("--allow-dirty", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    mistral_group = parser.add_argument_group(
        "mistral provider (Mistral Vibe)")
    mistral_group.add_argument(
        "--mistral-api-base", default=MistralSettings.api_base,
        help="Mistral API or an OpenAI-compatible server, e.g. "
             "http://127.0.0.1:8080/v1 for llama-server")
    mistral_group.add_argument(
        "--mistral-api-key-env", default=MistralSettings.api_key_env,
        help="environment variable holding the API key (never recorded)")
    mistral_group.add_argument(
        "--mistral-input-price", type=float, default=0.0,
        help="USD per million input tokens, for Vibe's cost report")
    mistral_group.add_argument(
        "--mistral-output-price", type=float, default=0.0,
        help="USD per million output tokens, for Vibe's cost report")
    mistral_group.add_argument(
        "--mistral-temperature", type=float, default=None,
        help="sampling temperature; default keeps Vibe's model default")
    mistral_group.add_argument(
        "--allow-model-alias", action="store_true",
        help="run even when the endpoint answers with a different model ID")
    args = parser.parse_args(argv)
    mistral = MistralSettings(
        api_base=args.mistral_api_base, api_key_env=args.mistral_api_key_env,
        input_price=args.mistral_input_price,
        output_price=args.mistral_output_price,
        temperature=args.mistral_temperature)

    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    if args.start_repetition < 1:
        parser.error("--start-repetition must be positive")
    source_root = args.source_root.resolve()
    if not source_root.is_dir():
        parser.error(f"source root does not exist: {source_root}")
    config_path = args.config.resolve()
    config = load_config(config_path, source_root)
    flist = Path(config["load"]["flist"])
    if not flist.is_file():
        parser.error(f"configured file list does not exist: {flist}")
    source = git_metadata(source_root)
    expected = config.get("expected_revision")
    if expected and source["revision"] != expected:
        parser.error(
            f"source revision {source['revision']} != expected {expected}")
    if source["dirty"] and not args.allow_dirty:
        parser.error(
            f"source tree has {source['dirty_paths']} changed path(s); use a "
            "clean checkout or pass --allow-dirty (recorded in metadata)")
    agent_keys = [spec.key for spec in args.agent]
    if len(agent_keys) != len(set(agent_keys)):
        parser.error("duplicate --agent entries are not allowed")

    questions = config["questions"]
    if args.ids:
        selected = set(args.ids)
        known = {q["id"] for q in questions}
        unknown = sorted(selected - known)
        if unknown:
            parser.error(f"unknown question id(s): {', '.join(unknown)}")
        questions = [q for q in questions if q["id"] in selected]
    if not questions:
        parser.error("no questions selected")
    for question in questions:
        status, reason = score_answer(
            "ANSWER: " + question["golden"], question["check"])
        if status != "pass":
            parser.error(f"golden self-check failed for {question['id']}: {reason}")

    arms = ["scope", "source"] if args.arm == "both" else [args.arm]
    fingerprint = config_fingerprint(config, source)
    versions = {spec.key: cli_version(spec) for spec in args.agent}
    metadata = {
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "fingerprint": fingerprint,
        "design": config,
        "source": source,
        "agents": versions,
        "agent_executables": {
            spec.key: shutil.which(PROVIDER_CLIS[spec.provider])
            for spec in args.agent
        },
        "harness_source": git_metadata(REPO),
        "runtime": {
            "python": sys.version,
            "platform": platform.platform(),
            "naja-scope": package_version("naja-scope"),
            "najaeda": package_version("najaeda"),
            "mcp": package_version("mcp"),
        },
        "repetitions": args.repetitions,
        "start_repetition": args.start_repetition,
        "seed": args.seed,
        "effort": args.effort,
        "max_turns_anthropic": args.max_turns,
        "max_turns_mistral": args.max_turns,
        "timeout_seconds": args.timeout_seconds,
        "suite_kind": config.get("suite_kind", "unspecified"),
    }
    if any(spec.provider == "mistral" for spec in args.agent):
        # The key itself is never recorded; only which variable held it.
        metadata["mistral"] = {
            "api_base": mistral.api_base,
            "backend": mistral.backend,
            "api_key_env": mistral.api_key_env,
            "input_price_usd_per_mtok": mistral.input_price,
            "output_price_usd_per_mtok": mistral.output_price,
            "temperature": mistral.temperature,
            "thinking": "off",
            "effort_applied": False,
            "scope_enabled_tools": VIBE_SCOPE_ENABLED,
            "source_enabled_tools": VIBE_SOURCE_ENABLED,
            "seed_note": "seed orders runs only; Vibe exposes no sampling seed",
        }

    # Keep the two arms for one model/question adjacent to minimize temporal
    # drift, but randomize both block order and which arm goes first.
    rng = random.Random(args.seed)
    blocks = [(spec, question, repetition)
              for repetition in range(
                  args.start_repetition,
                  args.start_repetition + args.repetitions)
              for question in questions
              for spec in args.agent]
    rng.shuffle(blocks)
    tasks = []
    for spec, question, repetition in blocks:
        block_arms = list(arms)
        rng.shuffle(block_arms)
        tasks.extend((spec, arm, question, repetition) for arm in block_arms)

    if args.dry_run:
        print(json.dumps(metadata, indent=2))
        print(f"\nMatrix: {len(tasks)} runs ({len(questions)} questions)")
        for spec, arm, question, repetition in tasks:
            print(f"  {spec.key} {arm} {question['id']} r{repetition}")
        with tempfile.TemporaryDirectory(prefix="naja-scope-bench-dry-") as scratch:
            scratch_path = Path(scratch)
            mcp_url = "http://127.0.0.1:8765/mcp"
            mcp_path = scratch_path / "mcp.json"
            mcp_path.write_text(json.dumps({"mcpServers": {"naja-scope": {
                "type": "http", "url": mcp_url}}}), encoding="utf-8")
            print("\nCommand adapters:")
            for spec in args.agent:
                for arm in arms:
                    question = questions[0]
                    prompt = agent_prompt(arm, question, config, source)
                    command = build_command(
                        spec, arm, prompt, scratch_path, source_root, mcp_url,
                        mcp_path, args.max_turns, args.effort,
                        scratch_path / "answer.txt",
                        timeout=args.timeout_seconds, mistral=mistral)
                    # Do not print the large embedded prompt.
                    printable = ["<PROMPT>" if item == prompt else item
                                 for item in command]
                    print(f"  {spec.key} {arm}: {shlex.join(printable)}")
                    if spec.provider == "mistral":
                        print(f"    VIBE_HOME config.toml ({arm} arm):")
                        print("      " + vibe_config_toml(
                            spec, arm, mcp_url, mistral).replace(
                                "\n", "\n      ").rstrip())
        return 0

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = args.out.resolve() / f"{config['id']}_{stamp}_{fingerprint}"
    outdir.mkdir(parents=True)
    (outdir / "metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8")

    for spec in args.agent:
        if spec.provider != "mistral":
            continue
        served = served_model_id(mistral, spec.model)
        metadata.setdefault("served_models", {})[spec.key] = served
        (outdir / "metadata.json").write_text(
            json.dumps(metadata, indent=2), encoding="utf-8")
        if served.get("served") != spec.model and not args.allow_model_alias:
            raise SystemExit(
                f"{spec.key}: endpoint answered as {served.get('served')!r} "
                f"({served.get('error') or 'model alias'}); refusing to run. "
                "Pass --allow-model-alias to record and continue.")

    server = None
    mcp_url = None
    mcp_config = outdir / "mcp.json"
    try:
        if "scope" in arms:
            server = WarmServer(
                config_path, source_root, outdir, args.host, args.port,
                args.server_ready_timeout)
            ready = server.start()
            if ready.get("fingerprint") != fingerprint:
                raise RuntimeError(
                    "warm-server configuration fingerprint does not match runner")
            mcp_url = ready["url"]
            metadata["warm_server"] = ready
            (outdir / "metadata.json").write_text(
                json.dumps(metadata, indent=2), encoding="utf-8")
        if "scope" in arms:
            mcp_config.write_text(json.dumps({"mcpServers": {"naja-scope": {
                "type": "http", "url": mcp_url}}}, indent=2), encoding="utf-8")
        results = []
        for spec, arm, question, repetition in tasks:
            print(f"[run] {spec.key} {arm} {question['id']} r{repetition}",
                  file=sys.stderr)
            result = run_one(
                spec, arm, question, repetition, config, source, source_root,
                outdir, mcp_url, mcp_config, args.max_turns,
                args.timeout_seconds, args.effort, mistral)
            results.append(result)
            result_path = outdir / (Path(result["trace"]).stem + ".result.json")
            result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
            write_summary(outdir, metadata, results)
    finally:
        if server:
            server.stop()
    print(f"Results: {outdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
