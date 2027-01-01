# Connecting an MCP client

## Claude Code and other stdio clients

```sh
claude mcp add naja-scope -- uvx --from "naja-scope[schematic]" naja-scope
```

This needs [uv](https://docs.astral.sh/uv/) and no install step. Alternatives:

```sh
# light install, without schematics
claude mcp add naja-scope -- uvx naja-scope
# after pip install "naja-scope[schematic]" (or naja-scope, without schematics)
claude mcp add naja-scope -- naja-scope-mcp
```

### Claude Code plugin

Instead of `claude mcp add`, you can install the plugin. It sets up the same
server, with schematics, and adds a short skill on when and how to use it. It
also needs uv.

```sh
claude plugin install naja-scope --marketplace keplertech/naja-scope
```

Choose the plugin or `claude mcp add`, not both. To switch to the plugin, first
run `claude mcp remove naja-scope`.

### Other stdio clients

Add it to any MCP client's config:

```json
{
  "mcpServers": {
    "naja-scope": {
      "command": "uvx",
      "args": ["--from", "naja-scope[schematic]", "naja-scope"]
    }
  }
}
```

(With a pip install, use `"command": "naja-scope-mcp"` and no `args`.)

Then just ask your assistant to load a design and start exploring:

> *"Load my UART design from `rtl/uart.sv` with top `uart_top`, then show me
> everything that drives `tx_o`."*

The agent loads the design once and answers follow-up questions instantly — no
re-reading source, no giant pastes.

## ChatGPT

ChatGPT connects to MCP servers over an **HTTP endpoint** (custom connectors /
Developer mode), so run naja-scope as an HTTP server instead of stdio:

```sh
naja-scope-mcp --transport streamable-http --host 127.0.0.1 --port 8000
```

This serves MCP at `http://<host>:8000/mcp`. Because ChatGPT reaches the server
over the network, expose that URL where ChatGPT can see it — e.g. a public
tunnel for a local run:

```sh
# example: a tunnel to your local server (ngrok, cloudflared, …)
ngrok http 8000        # -> https://<something>.ngrok.app  →  add /mcp
```

Then in ChatGPT, open **Settings → Connectors** (enable Developer mode if
needed), **add a custom connector**, and paste the server URL
(`https://<your-host>/mcp`). Once connected, ask it to load a design and explore
exactly as above. (ChatGPT's connector UI evolves; the constant is: it needs an
HTTPS MCP URL, which `--transport streamable-http` provides.)

> ⚠️ The HTTP server has no built-in auth — only expose it over a trusted tunnel,
> and prefer short-lived tunnels for local experiments.
