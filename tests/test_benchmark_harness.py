import argparse
import json
from pathlib import Path

import pytest

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    tomllib = None

from benchmarks.run_comparison import (
    AgentSpec,
    MistralSettings,
    VIBE_SCOPE_ENABLED,
    _mistral_command,
    _usage_from_claude,
    _usage_from_codex,
    _usage_from_vibe,
    _vibe_answer,
    _vibe_tool_calls,
    agent_env,
    agent_prompt,
    extract_answer,
    parse_agent_spec,
    redact_secret_files,
    score_answer,
    vibe_compliance_warnings,
    vibe_config_toml,
    write_summary,
)


def test_agent_specs_support_anthropic_and_openai():
    assert parse_agent_spec("anthropic:claude-example") == AgentSpec(
        "anthropic", "claude-example")
    assert parse_agent_spec("openai:gpt-example") == AgentSpec(
        "openai", "gpt-example")
    assert parse_agent_spec("mistral:ministral-example") == AgentSpec(
        "mistral", "ministral-example")
    with pytest.raises(argparse.ArgumentTypeError):
        parse_agent_spec("other:model")


def test_source_prompt_gets_exact_configuration_and_strong_tools():
    config = {
        "id": "d",
        "label": "Exact design",
        "configuration": "rv32",
        "load": {"top": "top", "flist": "/src/files.f"},
        "environment": {"TARGET_CFG": "rv32"},
        "source_guidance": ["Follow parameter flow."],
    }
    prompt = agent_prompt(
        "source", {"question": "How many?"}, config,
        {"revision": "abc123", "dirty": False})
    assert "Configuration: rv32" in prompt
    assert "TARGET_CFG=rv32" in prompt
    assert "revision: abc123" in prompt
    assert "rg/grep" in prompt
    assert "read-only scripts" in prompt
    assert "parameter flow" in prompt


def test_extract_answer_keeps_multiline_answer():
    text = "work\nANSWER: first line\nsecond line"
    assert extract_answer(text) == "first line\nsecond line"


def test_primary_numeric_does_not_accept_expected_number_after_wrong_answer():
    status, _ = score_answer(
        "ANSWER: 56 in this configuration; 34 in RV32.",
        {"type": "primary_numeric", "value": 34})
    assert status == "fail"


def test_rejection_pattern_overrides_positive_match():
    status, _ = score_answer(
        "ANSWER: value 34, but the current configuration is 56",
        {"type": "contains_all", "terms": ["34"],
         "reject_patterns": ["current configuration is 56"]})
    assert status == "fail"


def test_config_sensitive_checks_reject_rv64_as_current_answer():
    config = json.loads(
        (Path(__file__).parents[1] / "benchmarks/cva6-cv32.json").read_text())
    questions = {item["id"]: item for item in config["questions"]}
    plen = (
        "ANSWER: PLEN is the physical-address width and depends on XLEN. "
        "For the standard RV64 configuration PLEN = 56; RV32 gives 34.")
    csr = (
        "ANSWER: SELECT_COUNTER_WIDTH depends on IS_XLEN64/XLEN. "
        "For the standard RV64 configuration SELECT_COUNTER_WIDTH = 6; "
        "RV32 gives 5.")
    assert score_answer(plen, questions["cva6-plen-param"]["check"])[0] == "fail"
    assert score_answer(
        csr, questions["cva6-csr-counter-width"]["check"])[0] == "fail"


def test_every_cva6_golden_passes_its_check():
    config = json.loads(
        (Path(__file__).parents[1] / "benchmarks/cva6-cv32.json").read_text())
    for question in config["questions"]:
        status, reason = score_answer(
            "ANSWER: " + question["golden"], question["check"])
        assert status == "pass", f"{question['id']}: {reason}"


def test_claude_usage_includes_helpers_and_cache_tokens():
    events = [{
        "type": "result",
        "num_turns": 3,
        "result": "ANSWER: yes",
        "modelUsage": {
            "main": {"inputTokens": 10, "cacheReadInputTokens": 20,
                     "cacheCreationInputTokens": 30, "outputTokens": 4},
            "helper": {"inputTokens": 1, "cacheReadInputTokens": 2,
                       "cacheCreationInputTokens": 3, "outputTokens": 5},
        },
    }]
    usage = _usage_from_claude(events)
    assert usage["input_tokens"] == 66
    assert usage["output_tokens"] == 9
    assert set(usage["model_usage"]) == {"main", "helper"}


def test_codex_cached_input_is_not_double_counted():
    events = [{"type": "turn.completed", "usage": {
        "input_tokens": 100, "cached_input_tokens": 80,
        "output_tokens": 20}}]
    usage = _usage_from_codex(events)
    assert usage["input_tokens"] == 100
    assert usage["cached_input_tokens"] == 80
    assert usage["output_tokens"] == 20


def test_summary_records_requested_and_observed_models(tmp_path):
    metadata = {
        "design": {"label": "D"},
        "fingerprint": "abc",
        "agents": {"anthropic:requested": "Claude Code 1.2.3"},
        "effort": "high",
    }
    result = {
        "provider": "anthropic",
        "model": "requested",
        "arm": "source",
        "score": "pass",
        "usage": {
            "input_tokens": 10,
            "output_tokens": 2,
            "model_usage": {"resolved-main": {}, "helper": {}},
        },
        "tool_calls": 1,
        "wall_seconds": 2.5,
    }
    write_summary(tmp_path, metadata, [result])
    summary = (tmp_path / "summary.md").read_text()
    assert "Requested model" in summary
    assert "Models observed" in summary
    assert "`requested`" in summary
    assert "`resolved-main`" in summary
    assert "`helper`" in summary
    assert "Claude Code 1.2.3" in summary


def test_historical_token_totals_include_every_reported_model():
    history = json.loads(
        (Path(__file__).parents[1] /
         "benchmarks/historical-cva6-20260628.json").read_text())
    for arm in history["arms"].values():
        input_total = sum(
            usage["ordinary_input_tokens"] +
            usage["cache_creation_input_tokens"] +
            usage["cache_read_input_tokens"]
            for usage in arm["models"].values())
        output_total = sum(
            usage["output_tokens"] for usage in arm["models"].values())
        assert input_total == arm["all_model_input_processed"]
        assert output_total == arm["all_model_output_tokens"]


def test_extract_answer_accepts_markdown_emphasis():
    assert extract_answer("work\n**ANSWER:** 2") == "2"
    assert extract_answer("**ANSWER**: yes") == "yes"
    assert extract_answer("**ANSWER: 2**") == "2"
    assert extract_answer("The ANSWER: is inline, not a marker") is None


MISTRAL_SPEC = AgentSpec("mistral", "ministral-example")
needs_tomllib = pytest.mark.skipif(
    tomllib is None, reason="tomllib requires Python 3.11+")


@needs_tomllib
def test_vibe_scope_config_exposes_only_naja_scope_tools():
    text = vibe_config_toml(MISTRAL_SPEC, "scope", "http://127.0.0.1:8765/mcp",
                            MistralSettings(input_price=0.2, output_price=0.2))
    config = tomllib.loads(text)
    assert config["enabled_tools"] == VIBE_SCOPE_ENABLED
    assert all(name.startswith("naja_scope_") for name in config["enabled_tools"])
    assert "naja_scope_load_systemverilog" not in config["enabled_tools"]
    assert config["enable_telemetry"] is False
    assert config["enable_update_checks"] is False
    assert config["enable_subagents"] is False
    assert config["outside_workdir"] == "deny"
    assert config["mcp_servers"] == [{
        "name": "naja_scope", "transport": "streamable-http",
        "url": "http://127.0.0.1:8765/mcp", "startup_timeout_sec": 60,
        "tool_timeout_sec": 300}]
    assert set(config["tools"]) == set(VIBE_SCOPE_ENABLED)
    assert {entry["permission"] for entry in config["tools"].values()} == {"always"}
    assert config["models"][0]["name"] == "ministral-example"
    assert config["providers"][0]["api_key_env_var"] == "MISTRAL_API_KEY"
    assert config["providers"][0]["backend"] == "mistral"


@needs_tomllib
def test_vibe_source_config_gets_read_only_source_tools_and_no_mcp():
    config = tomllib.loads(vibe_config_toml(
        MISTRAL_SPEC, "source", None, MistralSettings()))
    assert config["enabled_tools"] == ["bash", "read_file", "grep"]
    assert config["enable_mcp"] is False
    assert "mcp_servers" not in config
    assert "write_file" not in config["tools"]


@needs_tomllib
def test_vibe_local_endpoint_uses_generic_backend():
    settings = MistralSettings(api_base="http://127.0.0.1:8080/v1",
                               api_key_env="LOCAL_KEY")
    config = tomllib.loads(vibe_config_toml(
        MISTRAL_SPEC, "source", None, settings))
    assert config["providers"][0]["backend"] == "generic"
    assert config["providers"][0]["api_base"] == "http://127.0.0.1:8080/v1"


def test_mistral_command_is_headless_isolated_and_bounded(tmp_path):
    command = _mistral_command(
        "/bin/vibe", MISTRAL_SPEC, "scope", "PROMPT", tmp_path,
        tmp_path / "src", "http://127.0.0.1:8765/mcp", 24, 900,
        MistralSettings())
    assert command[:3] == ["/bin/vibe", "-p", "PROMPT"]
    for flag, value in [("--output", "streaming"), ("--max-turns", "24"),
                        ("--time-limit", "900")]:
        assert command[command.index(flag) + 1] == value
    assert "--auto-approve" not in command
    assert command[command.index("--workdir") + 1] == str(tmp_path / "work")
    home = Path(agent_env(MISTRAL_SPEC, tmp_path)["VIBE_HOME"])
    assert (home / "config.toml").is_file()
    assert agent_env(AgentSpec("openai", "x"), tmp_path) == {}


def test_vibe_usage_and_answer_come_from_export_and_stream():
    usage = _usage_from_vibe({
        "usage": {"input_tokens": 100, "output_tokens": 7,
                  "cached_input_tokens": 60},
        "cost_usd": 0.01, "steps": 4, "stop_reason": None,
        "outcome": "finished", "vibe_version": "3.1.2"})
    assert usage["input_tokens"] == 100
    assert usage["cached_input_tokens"] == 60
    assert usage["turns"] == 4
    assert usage["terminal_reason"] == "finished"
    events = [
        {"type": "message", "role": "assistant",
         "content": [{"type": "text", "text": "ANSWER: early"}]},
        {"type": "effect", "title": "mcp_naja_scope.find"},
        {"type": "message", "role": "assistant",
         "content": [{"type": "text", "text": "ANSWER: final"}]},
    ]
    assert _vibe_answer(events) == "ANSWER: final"


def _completion(*parts):
    return {"type": "action_result", "payload": {"result": {"result": {
        "parts": [dict(part, type="tool_call") for part in parts]}}}}


def _tool(call):
    return {"type": "action_intent",
            "payload": {"kind": "tool", "request": {"call": call}}}


def test_vibe_tool_calls_include_typescript_mcp_calls_and_fetch():
    journal = [
        _completion({"name": "run_typescript", "arguments_json": json.dumps(
            {"code": "await fetch('https://example.com')"})}),
        _tool({"group_name": "mcp_naja_scope", "tool_name": "get_drivers",
               "type": "provided"}),
        _completion({"name": "read_file", "arguments_json": "{}"}),
        _tool({"name": "file_system.read_file", "type": "runtime_builtin"}),
    ]
    calls = _vibe_tool_calls(journal)
    assert calls["model"] == ["run_typescript", "read_file"]
    assert calls["runtime"] == [
        "fetch", "mcp_naja_scope.get_drivers", "file_system.read_file"]


def test_vibe_scope_isolation_counts_denied_attempts():
    clean = {"model": ["search_tool_functions", "run_typescript"],
             "runtime": ["mcp_naja_scope.get_drivers"]}
    assert vibe_compliance_warnings("scope", clean) == []
    denied = {"model": ["read_file"], "runtime": ["file_system.read_file"]}
    warnings = vibe_compliance_warnings("scope", denied)
    assert "scope arm used forbidden tool file_system.read_file" in warnings
    assert vibe_compliance_warnings(
        "scope", {"model": [], "runtime": ["fetch"]})


def test_vibe_source_isolation_rejects_mcp_writes_and_network():
    ok = {"model": ["bash"], "runtime": ["file_system.bash",
                                         "file_system.read_file"]}
    assert vibe_compliance_warnings("source", ok) == []
    assert vibe_compliance_warnings(
        "source", {"model": [], "runtime": ["mcp_naja_scope.find"]})
    assert vibe_compliance_warnings(
        "source", {"model": ["write_file"], "runtime": []})
    assert vibe_compliance_warnings(
        "source", {"model": [], "runtime": ["fetch"]})


def test_saved_artifacts_never_keep_the_api_key(tmp_path, monkeypatch):
    monkeypatch.setenv("BENCH_TEST_KEY", "sk-secret-value-1234")
    path = tmp_path / "trace.jsonl"
    path.write_text('{"auth": "Bearer sk-secret-value-1234"}')
    redact_secret_files([path, tmp_path / "missing"], "BENCH_TEST_KEY")
    assert "sk-secret" not in path.read_text()
    assert "[REDACTED]" in path.read_text()
