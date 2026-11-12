# Open-weights agent on the CVA6 post-elaboration challenge set

**Setup measured:** Mistral Vibe 3.1.2 driving **Ministral 3 14B** (`ministral-14b-2512`,
Apache 2.0 open weights), with and without naja-scope, on the CVA6 challenge
set in [`benchmarks/`](../../benchmarks/). A Claude Sonnet 5.5 run through the
same harness is included as a reference point. Run date: 2026-11-12.

> **What this is and is not.** The CVA6 bank is a *post-elaboration challenge
> set*: 16 questions chosen because their answers depend on the elaborated
> design (uniquified modules, flattened register counts, cross-hierarchy
> cones, resolved parameters). It is not a general RTL benchmark, and its
> accuracy gaps should not be generalized to ordinary source-local questions.
>
> **Where the accuracy comes from.** All benchmark accuracy below was measured
> with the open weights **served by the Mistral API**. The laptop run in
> [Offline feasibility check](#offline-feasibility-check-not-a-benchmark) is a
> separate, three-question feasibility check, not a benchmark result.

## Why Ministral 3 14B and not Devstral Small 2

The plan was Devstral Small 2 (`Devstral-Small-2-24B-Instruct-2512`). Mistral
deprecated its API model `labs-devstral-small-2512` on 2026-02-27 and retired
it on 2026-03-31. On 2026-11-12 the ID was absent from `/v1/models`, yet
requests to it (and to `devstral-small-latest`) still succeeded, answering as
`mistral-medium-3-5`, a 128B model under a modified MIT license. Running under
that ID would have measured a different, non-laptop-sized model.

Ministral 3 14B was chosen because it is Apache 2.0 open weights, is still
served by Mistral under its own ID, and has an official 4-bit GGUF (8.24 GB)
that runs on the 16 GB laptop used for the offline check, so the API benchmark
and the offline check use the same model. The harness now records which model
the endpoint actually served before every run and refuses to continue on a
mismatch; all runs here were served as `ministral-14b-2512`.

## Versions

| Component | Version |
|---|---|
| Benchmark model | `ministral-14b-2512` (Mistral API), Vibe `thinking = "off"`, default temperature 0.2 |
| Reference model | `claude-sonnet-5-5`, Claude Code 2.1.322, `--effort high` |
| Mistral Vibe | 3.1.2 (Python 3.13 tool install) |
| naja-scope | 0.1.24 (this repository) |
| najaeda | 0.7.35 |
| mcp (Python SDK) | 1.30.0 |
| llama.cpp (offline check) | 0.9.0, build 12110, commit `cd959bae9`, Homebrew, Metal |
| Offline weights | `mistralai/Ministral-3-14B-Instruct-2512-GGUF` @ `74fac473`, `Q4_K_M`, sha256 `824e0f33…8cc613` |
| Design | CVA6 `e6473dd61f43168c86260052aecbd8143f36a8b3`, `cv32a6_imac_sv32`, clean checkout with pinned submodules |
| Machine | MacBook M1 (2020), 16 GB, macOS 27.0.1 |

## Protocol

The harness and its fairness contract are in
[`benchmarks/README.md`](../../benchmarks/README.md). In short: 16 questions ×
2 arms × 3 repetitions, fresh session per run, identical prompt and design
context, 24-turn limit, 900 s wall limit, randomized arm order per question
(seeds 1 and 2). The scope arm queries one warm naja-scope server that loaded
CVA6 once (15–46 s); the source arm gets the full checkout with `bash`,
`read_file` and `grep`.

Bank changes made for this run (recorded in `benchmarks/cva6-cv32.json`):
re-verified against najaeda 0.7.35, two structural goldens moved
(ex_stage_i sequential groups 92 → 106, whole core 808 → 499) and the serdiv
full-adder question was dropped because its primitives no longer exist after
lowering. No results from the previous bank existed.

Environment note: an earlier start of repetition 1 was aborted because a
Docker Desktop VM held 16 GB and the warm server was being swapped; Docker was
quit and repetition 1 was rerun. The aborted directory is kept but not used.

## Results

Accuracy is the share of the 16 questions answered correctly in each
repetition; the table gives the mean over repetitions and the per-repetition
counts. "On merit" applies the hand adjudication below; "strict" additionally
counts every attempted (even runtime-denied) file read in the scope arm as
invalid, which is the harness rule.

| Model | Arm | Correct per repetition | Mean (on merit) | Mean (strict) | Std. dev. |
|---|---|---|---:|---:|---:|
| Ministral 3 14B | naja-scope | 8, 9, 9 of 16 | **54.2%** | 41.7% (4, 8, 8) | 3.6 pts |
| Ministral 3 14B | source | 8, 7, 8 of 16 | **47.9%** | 47.9% | 3.6 pts |
| Claude Sonnet 5.5 (reference) | naja-scope | 16/16, 12/12, 11/12 | 97.2% | 97.2% | 4.8 pts |
| Claude Sonnet 5.5 (reference) | source | 13/16, 10/12, 8/12 | 77.1% | 77.1% | 9.1 pts |

For Ministral 3 14B in Vibe the scope and source arms are close, and which one
is ahead depends on how the denied reads are counted. The Claude reference
shows a large gap on the same bank and server. The Claude series is
incomplete: 16 runs (8 question pairs in repetitions 2–3) stopped immediately
on a Claude Code subscription usage limit and are excluded; its repetitions 2
and 3 therefore cover 12 questions each, and it should be read as indicative.

### Resource use (means per run)

| Model | Arm | Turns (mean / median) | Input tokens | Output tokens | Tool calls | Wall s (mean / median) | Total cost |
|---|---|---:|---:|---:|---:|---:|---:|
| Ministral 3 14B | naja-scope | 13.9 / 14 | 64,150 | 396 | 12.5 | 216 / 31 | $0.62 |
| Ministral 3 14B | source | 8.5 / 6 | 227,220 | 1,116 | 7.0 | 36 / 21 | $2.19 |
| Claude Sonnet 5.5 | naja-scope | 3.8 / 3 | 49,568 | 828 | 2.8 | 10 / 7 | $1.46 |
| Claude Sonnet 5.5 | source | 9.8 / 5.5 | 267,478 | 3,772 | 10.7 | 33 / 16 | $6.03 |

Input tokens include cached input. Tool calls count naja-scope calls for the
scope arm (for Vibe, calls made from inside `run_typescript`) and shell/file
calls for the source arm; Claude and Vibe count turns differently, so turns
are comparable within a model, not across models. The Ministral scope mean
wall time is dominated by fifteen runs that ran until the 900 s or 24-turn
limit; its median is 31 s.

**Mistral API cost.** 96 runs used 13.99M input and 72.6K output tokens. At
the published $0.20 per million tokens (input and output) this is **$2.81**,
which is what Vibe reported. Vibe bills cached input (5.6M tokens) at the full
input price, so the amount charged can only be equal or lower; the figure
from the Mistral console was not retrieved for this report.

### Per question (correct / completed runs)

| Question | Ministral scope | Ministral source | Sonnet scope | Sonnet source |
|---|---:|---:|---:|---:|
| top-submodules | 2/3 | 3/3 | 3/3 | 3/3 |
| commit-no-regs | 2/3 | 2/3 | 3/3 | 3/3 |
| ex-seq-count | 3/3 | 0/3 | 2/2 | 0/2 |
| core-seq-count | 3/3 | 0/3 | 1/2 | 0/2 |
| uniquify-mux | 0/3 | 0/3 | 3/3 | 1/3 |
| noc-driver | 2/3 | 0/3 | 1/1 | 1/1 |
| div-state-driver | 3/3 | 0/3 | 3/3 | 0/3 |
| div-state-width | 2/3 | 3/3 | 2/2 | 2/2 |
| ptw-source | 0/3 | 3/3 | 3/3 | 3/3 |
| reset-polarity | 2/3 | 3/3 | 3/3 | 3/3 |
| ptw-fsm-states | 0/3 | 3/3 | 2/2 | 2/2 |
| privlvl-enum | 3/3 | 3/3 | 2/2 | 2/2 |
| plen-param | 0/3 | 0/3 | 3/3 | 3/3 |
| csr-counter-width | 1/3 | 0/3 | 3/3 | 3/3 |
| loadbuf-id-bits | 0/3 | 3/3 | 2/2 | 2/2 |
| div-cone-crosshier | 3/3 | 0/3 | 3/3 | 3/3 |

The pattern for Ministral is consistent: with naja-scope it answers the
elaborated-structure questions (register counts, the divider's driving
primitive, the cross-hierarchy cone) that its source arm never gets, and it
loses source-level questions (PTW location, FSM states, parameters) that its
source arm answers by `grep`.

## Adjudication

Every `review` and `invalid` item, and every deterministic result found to be
a scorer error, was judged by hand from the session journal. The verdicts and
reasons are in [`data/adjudication-ministral-14b.json`](data/adjudication-ministral-14b.json)
(29 items) and [`data/adjudication-claude-sonnet-5-5.json`](data/adjudication-claude-sonnet-5-5.json)
(25 items, 16 of them usage-limit exclusions). Summary:

- **Denied reads of the agent's own tool output (Ministral scope, 8 runs).**
  When a `run_typescript` result exceeds 16,000 characters, Vibe writes it to
  `vibe-home/.../tool-results/*.json` and tells the model to read it. In the
  scope arm `read_file` is denied, so the attempt returns nothing. Every
  attempt in the series targeted such a file; none touched the CVA6 checkout.
  Strict: invalid. On merit: judged on the final answer (4 correct, 2
  `noc-driver` answers correct under the bank's check, 2 ran out of turns or
  time). The threshold is in
  Vibe's native runtime and is not configurable; result sizes are tracked in
  [#36](https://github.com/keplertech/naja-scope/issues/36).
- **Turn or time limit without an answer (Ministral scope 13, source 4;
  Sonnet source 4).** Judged incorrect.
- **One Mistral API HTTP 520** (Ministral scope, commit-no-regs r2): counted
  as not correct in both views and reported here as an infrastructure failure.
- **Scorer false negatives (corrected to pass).** `csr-counter-width`
  answers that state 5, the expression `IS_XLEN64 ? 6 : 5` and the RV32
  condition fail the check's regex because other digits sit between "5" and
  "RV32" (1 Ministral, 3 Sonnet answers). One Sonnet `div-cone-crosshier`
  answer named `fu_data_q` in `issue_read_operands`, which is on naja-scope's
  flop frontier, but the check only accepts `csr|scoreboard|issue_stage`.
- **Answers without the `ANSWER:` marker** (`### ANSWER` headings) were
  judged on content: one correct, one wrong.
- **Source answers that describe instead of identify** (`div-state-driver`:
  "an inferred async-reset D flip-flop in serdiv.sv") were kept as incorrect
  because the question asks for the elaborated primitive.

### Failure examples

Scope arm (Ministral 3 14B):

- *No working tool call, answer from memory.* In `top-submodules` r1 the model
  called `mcp_naja_scope.get_hierarchy` as a top-level tool, which Vibe
  rejects ("unsupported top-level tool"; MCP tools must be called from
  `run_typescript`). After repeated rejections it answered "IF, ID, EX, MEM,
  WB": a textbook pipeline, not CVA6. 22 of 48 scope runs had at least one
  rejected top-level call.
- *Regex in a glob tool.* In `ptw-fsm-states` r1 it searched `.*cva6_ptw.*`,
  `.*ptw.*`, `.*state.*` with `find`, which takes globs; all returned nothing,
  each scan over CVA6's 1.3M leaves took tens of seconds, and the run hit
  900 s. 31 of 164 `find` calls were regex-style and all returned 0 matches.
- *Parameter lookups that dead-end.* In `plen-param` r2 it called
  `get_intent("riscv::PLEN", want="parameters")`, which fails although the
  default `want="auto"` returns 34; it then answered "PLEN = 32". Items 1–4 of
  [#37](https://github.com/keplertech/naja-scope/issues/37) cover these tool
  dead ends.
- *Misread output.* In `uniquify-mux` r1 it reported the internal cells of
  `hpdcache_mux` (`or_2`, `naja_mux2__w91`) as "2 variants" instead of the 20
  uniquified modules.

Source arm (Ministral 3 14B):

- *Counting from text.* For `ex-seq-count` it counted register declarations in
  a few files ("4", "11"); the elaborated subtree has 106 register groups.
- *Wrong cone.* For `div-cone-crosshier` it answered "No, state_d does not
  depend on register state outside EX" (r1, r3); the flop frontier reaches
  `csr_regfile_i`, `issue_read_operands` and the scoreboard.
- *Plausible but unverifiable.* For `noc-driver` it named `store_buffer`,
  `wt_dcache` (a cache variant not instantiated in this configuration) and
  `cva6_hpdcache_subsystem`.

## Vibe-specific observations

- Vibe 3.x exposes MCP tools only through `run_typescript` and always offers
  `read_file`, `write_file`, `edit`, `bash` and `skill` by name; the harness
  restricts what runs with `enabled_tools` and per-tool permissions. This
  integration, the 16,000-character spill and top-level call rejections cost a
  14B model turns that clients exposing MCP tools directly do not.
- Ministral regularly wrote `**ANSWER:**` in Markdown; the shared extractor
  now accepts emphasis for every provider.
- A follow-up worth running: the same model through a client that exposes the
  MCP tools as plain functions (for example the `mistralai` SDK's MCP client),
  to separate model limits from client integration costs.

## Offline feasibility check (not a benchmark)

**Purpose:** show that the same stack runs with no network on a 2020 laptop.
Three questions, one run each; not comparable to the results above.

**Setup.** The CVA6 server was stopped first. `llama-server` (Metal, all layers
on GPU, `--jinja`, 16,384-token context, q8_0 KV cache, flash attention),
`naja-scope-mcp` (streamable HTTP on localhost) and Vibe each ran under
`sandbox-exec` with a profile that denies every outbound connection except
localhost; a `curl` to `api.mistral.ai` from the sandbox failed (exit 7) and
`MISTRAL_API_KEY` was unset. Vibe used the local preset with telemetry, update
checks and connectors off, and only naja-scope tools enabled. Design:
`examples/uart.sv`, top `uart_top` (the README demo).

| Step | Question | Wall time | Result |
|---|---|---:|---|
| 0 | Load `uart.sv` with top `uart_top`, list the top's children | 256 s | Correct (`u_tx`) |
| 1 | What directly drives `uart_top.tx_o`, and is it sequential? | 84 s | Correct: `tx_o_dff` (`naja_dff`), sequential |
| 2 | What drives `uart_top.tx_busy`; combinational or sequential? | 902 s (time limit) | Correct in substance (`not_1` gate, combinational), but the model kept verifying and never wrote the final `ANSWER:` line |
| 3 | Fan-in cone of `u_tx.state_n` to flops and ports | 104 s | Correct: `state`, `u_bit_cnt.count`, `u_div_cnt.count` registers and the `tx_start` port |

**Model:** Ministral 3 14B Instruct 2512, `Q4_K_M` (8.24 GB).

**Throughput** (llama-server timings): prompt processing about 35–48
tokens/s; generation about 2.3–5.2 tokens/s. Each Vibe turn re-sends a prompt
of roughly 7,000 tokens (Vibe's system prompt and tool catalog), so a
three-or-four-turn question takes one to two minutes even when the answer is
short.

**Memory.** Peak RSS was 1.6 GB for `llama-server` (the weights are
memory-mapped into Metal buffers and are not counted in RSS), 32 MB for
naja-scope and 134 MB for Vibe. System-wide free memory, sampled every
second, fell to 4% during inference. The machine already had 14.3 GB of swap
in use before the run (other applications), so the model fits but leaves
little headroom; expect slowdowns if other large applications are open.

**Conclusion:** naja-scope, Vibe and an open-weights 14B model ran end to end
with networking denied on a 2020 M1 with 16 GB. Loading took about four
minutes, two of the three questions finished correctly in under two minutes,
and the third found the right answer but ran out of time before concluding. It is
usable for small designs and short questions, slowly. It is not a substitute
for the API-served numbers above.

## Limits

- 16 questions, 3 repetitions, one design and configuration; spreads are
  wide relative to the differences being measured for Ministral.
- The Claude reference is incomplete (16 of 96 runs excluded by a usage
  limit) and uses a different agent client; it shows what the same bank and
  server allow, not a like-for-like model comparison.
- The scope arm's accuracy depends on naja-scope's tool design; the dead ends
  in #37 and the result sizes in #36 affected these runs and are not fixed
  here.
- Structural goldens are tied to najaeda 0.7.35 lowering.

## Reproduce

```bash
python benchmarks/run_comparison.py --config benchmarks/cva6-cv32.json \
  --source-root /path/to/cva6@e6473dd --agent mistral:ministral-14b-2512 \
  --mistral-input-price 0.2 --mistral-output-price 0.2 --repetitions 3
```

Raw results (traces, journals, exports, summaries) are written to
`benchmark-results/` and are not committed.
