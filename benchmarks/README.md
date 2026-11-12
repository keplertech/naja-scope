# Reproducible agent comparison

This harness compares **agent + naja-scope** with **the same agent + source
search/read tools**. It supports repeatable OpenAI Codex, Anthropic Claude
Code and Mistral Vibe model entries and records enough context to audit each
run. The Mistral entry drives either the Mistral API or any OpenAI-compatible
server, such as a local llama.cpp `llama-server`.

The figures currently shown in the project README came from an older,
single-model experiment. They are historical preliminary results, not output
from this harness. Publish new headline figures only after running this protocol
from a pinned, clean source revision with multiple repetitions.

## Fairness contract

For every requested model, both arms receive the identical question, exact
design label, source revision, top, file list, configuration, and elaboration
environment. Every question starts a fresh non-persistent agent session. Runs
are arranged in adjacent per-model/per-question arm pairs; which arm goes first
is randomized from the recorded seed.

The source arm is intentionally strong. It gets the entire source checkout and
may use `rg`/`grep`, file reads, `find`, `git`, `awk`/`sed`, shell pipelines, and
read-only scripts. The prompt tells it to follow the file list, includes,
defines, package imports, generate conditions, and parameter propagation. The
default Claude limit is 24 turns, rather than the old experiment's 12. A
15-minute wall timeout applies to either arm by default.

The source arm may not call naja-scope or substitute another elaborator,
synthesizer, simulator, or netlist database: that would test two structural
databases rather than “source analysis.” It may use a generated artifact only
when metadata proves the artifact came from the exact revision and
configuration under test. When source does not determine a post-elaboration
fact, the best answer is to identify that limitation instead of guessing.

The scope arm gets only the preloaded naja-scope MCP tools. With Claude Code,
this is enforced by the CLI tool allowlist. Codex currently runs in a
read-only sandbox and is instructed to use only the MCP server; any shell tool
event makes the result invalid. Full event traces are retained for audit.

Mistral Vibe (3.x) always shows the model the same seven top-level tools
(`search_tool_functions`, `run_typescript`, `read_file`, `write_file`, `edit`,
`bash`, `skill`); the names cannot be removed. Each run therefore gets a fresh
`VIBE_HOME` whose `enabled_tools` lists exactly the eleven read-only naja-scope
tools that Claude's scope arm gets (`naja_scope_<tool>`), each with
`permission = "always"`, so the runtime denies every builtin. `--auto-approve`
is never used because it would bypass that ceiling. The scope arm is invalid if
the session journal shows *any* file, shell, skill or web call, **including an
attempt the runtime denied**, or a `run_typescript` program that calls the
runtime's global `fetch`. The source arm gets `bash`, `read_file` and `grep`
(Vibe has no separate glob tool; `find` covers it), no MCP server, and is
invalid on any MCP, write/edit or network call. Telemetry, update checks,
connectors, subagents, background processes and project context are disabled,
and file/shell tools are denied outside the working directory.

Vibe's reasoning `--effort` does not apply (models run with `thinking =
"off"`), and Vibe exposes no sampling seed, so the seed only orders runs, as
for the other providers. `--max-turns` bounds Vibe's assistant turns exactly as
it bounds Claude Code's.

This CVA6 bank is deliberately a **post-elaboration challenge set**, not a
representative sample of all RTL questions. Report results using that name; do
not generalize its accuracy gap to ordinary source-local work.

## Run it

Prerequisites are a clean CVA6 checkout, a working local naja-scope/najaeda
installation, and the provider CLIs whose models you want to test. Model IDs
are passed verbatim to the corresponding CLI.

First validate the matrix without loading CVA6 or spending model credits:

```bash
python benchmarks/run_comparison.py \
  --config benchmarks/cva6-cv32.json \
  --source-root /path/to/cva6 \
  --agent anthropic:<claude-model-a> \
  --agent anthropic:<claude-model-b> \
  --agent openai:<openai-model-a> \
  --agent openai:<openai-model-b> \
  --repetitions 3 \
  --dry-run
```

For a Mistral model, pass its exact API model ID and its published price (USD
per million tokens) so Vibe can report cost. `--dry-run` also prints the
generated Vibe configuration of each arm:

```bash
python benchmarks/run_comparison.py \
  --config benchmarks/cva6-cv32.json \
  --source-root /path/to/cva6 \
  --agent mistral:ministral-14b-2512 \
  --mistral-input-price 0.2 --mistral-output-price 0.2 \
  --repetitions 3 --dry-run
```

The key is read from `MISTRAL_API_KEY` (`--mistral-api-key-env` changes the
variable) and is never written to results; every saved artifact is scrubbed of
its value. To run a local open-weights model instead, start `llama-server` with
`--jinja` and pass `--mistral-api-base http://127.0.0.1:8080/v1` and the model
name the server reports.

Before a real Mistral run, the runner makes one single-token request and
records which model ID the endpoint actually served. It refuses to continue if
that differs from the requested ID (`--allow-model-alias` records and
continues). This matters because Mistral retires models by aliasing their IDs:
in November 2026 `labs-devstral-small-2512` (Devstral Small 2) silently
answered as `mistral-medium-3-5`.

Then remove `--dry-run` to execute it. A real run starts one warm design server
and reuses that exact session for every scope-arm question. The included bank
pins CVA6 commit `e6473dd61f43168c86260052aecbd8143f36a8b3`; the runner refuses a
different revision or a dirty tree. Its structural goldens depend on how
najaeda lowers the design; `golden_elaborator` and `bank_history` in the
config record the version they were verified against and every change. Re-check
them after a najaeda upgrade before publishing a comparison. `--allow-dirty` exists for local
development and records that state in the results.

Use repeatable `--agent` arguments to compare as many installed models as
needed, for example two Anthropic models and two OpenAI models. To extend a
series in a later invocation, pass `--start-repetition N` with a new `--seed`. Each model is
always compared with itself across both arms; cross-provider token counts are
shown but should not be treated as directly equivalent.

## What is recorded

Each timestamped result directory contains:

- the expanded design config, design and harness revisions/dirty state,
  configuration fingerprint, provider, requested model ID, CLI executable and
  version, Python/naja-scope/najaeda/MCP versions, effort, budgets, and random
  seed;
- a full JSONL agent trace and final-answer file for every run (for Vibe, the
  streamed events plus the complete session journal and its `export.json`
  with token usage, cost, stop reason and the effective configuration);
- all provider-reported model usage, including Claude helper-model/cache usage;
- extracted tool calls and any isolation violation;
- deterministic pass/fail checks, with answers that cannot be machine-scored
  marked for review rather than silently counted as failures (the `ANSWER:`
  marker is also recognized inside Markdown emphasis, such as `**ANSWER:**`,
  for every provider); and
- `summary.md`/`summary.json`, split by provider, requested model, and arm.

The primary comparison is paired accuracy and resource use **within the same
model**. Run at least three repetitions and manually adjudicate every `review`
or `invalid` item before publishing aggregate numbers.
