# SPDX-License-Identifier: Apache-2.0
"""The Claude Code plugin is consistent and its skill matches the server."""
import ast
import asyncio
import json
import re
from pathlib import Path

from naja_scope import server

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "naja-scope"
SKILL = PLUGIN / "skills" / "inspect-hardware-design" / "SKILL.md"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_names_match():
    marketplace = read_json(ROOT / ".claude-plugin" / "marketplace.json")
    manifest = read_json(PLUGIN / ".claude-plugin" / "plugin.json")
    assert marketplace["name"] == "keplertech"
    [entry] = marketplace["plugins"]
    assert entry["name"] == manifest["name"] == "naja-scope"
    assert (ROOT / entry["source"]).resolve() == PLUGIN


def test_mcp_server_command():
    assert read_json(PLUGIN / ".mcp.json")["mcpServers"] == {
        "naja-scope": {"command": "uvx",
                       "args": ["--from", "naja-scope[schematic]", "naja-scope"]}}


def test_skill_names_existing_tools_and_arguments():
    text = SKILL.read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 60
    assert f"\nname: {SKILL.parent.name}\n" in text
    schemas = {t.name: t.inputSchema for t in asyncio.run(server.mcp.list_tools())}
    arguments = {a for s in schemas.values() for a in s.get("properties", {})}
    # Names the skill quotes that are result fields, not tools.
    fields = {"parameters", "origins", "truncated", "next_cursor", "seed_status", "note"}
    tools = set()
    for code in re.findall(r"`([^`\n]+)`", text):
        if re.fullmatch(r"[a-z_]+", code):
            if code not in fields:
                tools.add(code)
        elif re.match(r"[a-z_]+\(", code):
            call = ast.parse(code, mode="eval").body
            tools.add(call.func.id)
            schema = schemas[call.func.id]
            given = {k.arg for k in call.keywords}
            assert not call.args, code
            assert given <= set(schema["properties"]), code
            assert set(schema.get("required", [])) <= given, code
        elif re.match(r"[a-z_]+=", code):
            assert code.split("=")[0] in arguments, code
    assert {"status", "find", "get_drivers", "trace_cone", "export_schematic"} <= tools
    assert tools <= set(schemas)


def test_license_matches_repository():
    assert (PLUGIN / "LICENSE").read_text(encoding="utf-8") == (
        ROOT / "LICENSE").read_text(encoding="utf-8")
