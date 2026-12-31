# Hierarchical paths

Paths are JSON arrays of exact names. The top name is optional and `[]` denotes
the top. Use names as returned by the tools. Verilog's source escape delimiter
and trailing whitespace are omitted by the frontend, so source `\d_in[0] `
has the name `d_in[0]`.

```json
{"path": ["top", "u_core", "d_in"], "bit": 0, "kind": "term"}
```

A returned descriptor's `path`, `bit`, and `kind` identify the object in
`resolve`. Pass an integer for one bit, an inclusive string such as `"7:4"`
for a range, or null for the whole signal. Ranges return flat bounds as
`bit_range: [high, low]`. Join these bounds with `:` to repeat the selection.
For a scalar literally named `d_in[0]`, use `["u_core", "d_in[0]"]` and omit
`bit`. `["a.b"]` and `["a", "b"]` identify different instance occurrences.
Names containing `/`, `$`, brackets, or spaces remain single elements.
VHDL generate labels containing dots likewise occupy one element.

Anonymous instances use `#<id>` segments. A final term or net segment can
also be `#<id>`, looked up on the containing instance's model by id:

```json
{"path": ["top", "#0", "#0"], "kind": "term"}
{"path": ["top", "#0", "#1"], "kind": "term", "bit": 1}
{"path": ["top", "#42"], "kind": "net"}
```

Use the separate `bit` field for buses; `#1[1]` is a literal name. An unnamed
bus without a bit is an explicit error. Literal names take precedence over id
segments. Returned anonymous segments gain additional `#` prefixes if needed
to avoid a literal name collision. Unknown ids report the failing element.
Display labels `<pin #id>`, `<net #id>`, and `<#id>` are never parsed as paths.

Missing names report the original zero-based element index, its value,
the exact parent path, and close names visible at that level. When no name is
close, the message ends with a call to try instead:

| Failed element | Suggested call |
| --- | --- |
| A name | `find(pattern=["**", "*name*"])`, with glob characters escaped |
| An `#<id>` segment | `get_hierarchy(path=<parent path>)`, since ids are local to one parent |
| Anything below a leaf | `find(pattern=[<parent path>, "*"])`, which lists the leaf's pins |

## Packed members and bit attribution

With `load_systemverilog(intent=True)`, signal queries can use a packed member
suffix in the final path element, for example `["top", "req_o.a.be"]`.
Exact names take precedence. Omit `bit` to query the whole member. A `bit` or
range on a member uses zero-based offsets from its least significant end.
In responses, `bit` and `label` still use the flat signal identity and
`field` and `field_bit` give the deepest verified member and its LSB-relative
offset. Frontier cell pin annotations appear in `pin_details`.

The raw naja intent API exposes immediate packed struct member offsets.
Nested package typedefs can be resolved through the same AST when one user
database is loaded. Module-local and anonymous nested types and packed array
elements need a recursive type export from najaeda. Bits without a verified
member have no field annotation. Cold snapshots have no retained AST.

`trace_cone(..., attribute_bits=True)` adds `seed_bits` to listed frontier
entries and `bit_attribution.by_seed_bit` to the result. A reference such as
`["ports", 2]` points to the third port entry. `["flops", 1, 0]` points to
the first pin in the second flop entry. A scalar seed uses null as its bit.
The map includes up to 2,000 pairs on the listed frontier. `pair_total`
counts all distinct pairs, including entries omitted by `max_frontier`.
`pair_count` counts returned pairs and `truncated` indicates omissions.
Node counts and counts by node kind sum the individual seed-bit cones.

## Drawing a fan-in cone

A `trace_cone` fan-in result that reaches at least one endpoint includes
`next_step`, the call that draws the same cone:

```json
{"tool": "export_schematic",
 "arguments": {"traces": [{"path": ["top", "u_core", "D"], "bit": "3:0"}]}}
```

Add a `file` ending in `.svg` or `.png`. Schematic targets are pins and ports,
so the cone of a net lists the pins that drive it. The field is absent when
naja-schematic 0.10.0 or newer is not installed, when the target exceeds the
200-bit export limit, or when the field would reach 300 characters.

## Search

`find` takes an array of per-element case-sensitive fnmatch patterns.
`*` and `?` never cross hierarchy levels. A dedicated `"**"` element matches
zero or more levels. For example:

```json
{"pattern": ["**", "*state*"], "kind": "net"}
{"pattern": ["top", "u_*", "data*"], "kind": "port"}
```

Use fnmatch bracket escaping for literal pattern metacharacters, e.g.
`"d_in[[]0]"` matches the literal name `d_in[0]`. Exact `resolve` needs no
such escaping. Regex-like text is treated as a glob; `$` is literal.

To find instances by source model, pass `model_pattern`. It uses the same
case-sensitive glob syntax on one model name. With `exact_model=true`, the
glob matches the elaborated name, including any parameterization suffix.
Combining `model_pattern` and `pattern` requires both to match. The optional
`scope` is a literal instance path and limits results to its descendants.
Name patterns are still relative to the design top, with the top name optional.
Omit `pattern` to match all instance names. Use `leaf=true` to select leaves or
`leaf=false` to select instances with contents.

```json
{"model_pattern": "tc_sram_wrapper", "pattern": ["**", "*sram*"], "leaf": true}
```

Instance searches sort matches by `path` and return `total` across all pages.
Each instance reports its original `source_model`, elaborated `model`, and
effective `parameters` as name-to-string values. The source name comes from
najaeda's persisted `naja.source_module` attribute when available. Other
models use their existing model name.

Use an instance record's `path` with naja-scope or its top-relative numeric
`id_path` directly with naja-schematic. Kepler Formal's `set_as_boundary`
accepts pairs of `boundary_path` strings for named leaves. These paths are
top-relative and slash-separated, with literal slashes and backslashes
escaped. A path through an anonymous instance has a null `boundary_path`.

`get_model_inventory(path=None, limit=None, cursor=None)` counts descendant
instances under the top or a selected scope. Its pages contain source model
groups ordered by name, each with a total instance count and counts for its
elaborated variants. The response includes `total_models` across all pages and
`total_instances` across all groups.

The optional CVA6 acceptance test loads `cva6_example_obi` for
`summit_dammastock` and times the `tc_sram_wrapper` query. Run it against a
prepared checkout with its submodules available.

```sh
NAJA_SCOPE_CVA6_DAMMASTOCK_REPO=/path/to/cva6 \
  python -m pytest -q -s tests/test_zzz_model_search_cva6.py
```

## From source lines to paths

`find_source(file, line, end_line=None, scope=None)` is the reverse of
`get_source`. `file` can be spelled as in a `src` reference, as a path on
disk, or as a trailing part of a path such as `"rtl/uart.sv"`; a part that
fits several files is an error listing them. The source file is not read, so
line numbers are those of the loaded version.

The response gives the first `relation` that has a result:

| Relation | Matches |
| --- | --- |
| `cell` | Instances made from the lines. Only the closest source ranges are kept: the adder on a line rather than the register of the `always_ff` block around it. |
| `statement` | Cells of a continuous assignment that covers the lines. |
| `module` | Instances of a module whose definition starts there. |
| `assign` | Signals driven by plain assignments such as `assign a = b`, which make no cell. `bits` lists the driven bits of a partial assignment. |
| `declaration` | Ports and nets declared there. |

`total` counts occurrences over the searched hierarchy, and `scope` limits
the search to an instance and its descendants. A null `relation` means that
the design has objects from the file but none from these lines.

## Tool and result changes

All path-taking tools require arrays, including hierarchy, statistics,
source, connectivity, cones, and schematic focus. `get_intent(ref=...)` also
takes a list: `["u_core", "PARAM"]`, `["pkg::NAME"]`, or `["pkg"]`.
Module-card and content-hash arguments remain model names; filesystem paths
remain strings. A human display label is never an address accepted as input.

Drivers and loads retain instance descriptors for leaf endpoints, with
`kind: "instance"` and `bit: null`. `pin` and `pin_bit` identify the endpoint
pin; `queried_bit` identifies the seed bit. `term_id` supplies the pin id,
and `pin_path` plus `pin_bit` can be passed to `resolve(kind="term")` or
`get_drivers` to continue a walk. Top endpoints are term descriptors with a
separate bit field. `find` includes unnamed terms/nets with id segments and
display labels; select a bit before resolving an unnamed bus.

Cone frontier paths use the same descriptors. `root`, `object`, `port`,
subtree paths, and example paths are arrays too. Cone `by_subtree` is a list
of records with `path`, `count`, and `examples`, replacing a string-keyed
mapping. Examples use actual addressable instance names, including `#id`
for anonymous instances (additional `#` prefixes disambiguate collisions with
literal names). The adjacent `label` is the name or `<#id>` for anonymous
instances.
`output_nets` lists up to eight actual output-net display labels, preserving
register context without inventing an instance name.

```python
open_schematic(path=["top", "u_core"])
show_schematic_net(path=["top", "u_core", "D"], bit=3)
export_schematic(
    file="cone.svg",
    instances=[["top", "u_core"]],
    nets=[{"path": ["top", "u_core", "D"], "bit": 3}],
    traces=[{"path": ["top", "u_core", "Q"], "bit": 0}],
)
annotate_schematic(items=[{
    "path": ["top", "u_core"], "kind": "instance", "message": "Check reset"
}])
```

Annotations apply to instances or terms, with an optional bus bit. Term
annotations carry `term_id` and the selected `bit` to the schematic viewer;
named terms also retain `terminal` for display, with the id taking precedence.
Schematic selections return an instance descriptor with an array path. Nested targets have explicit MCP schemas for `path` and `bit`.

## Migrating clients

This is a breaking change with no string-path compatibility layer. Construct
name arrays from known hierarchy names. Do not automatically split saved
strings: their boundaries may already be ambiguous. Rediscover saved targets
through hierarchy/search tools and store their returned descriptors. Replace
recursive name patterns like `"*state*"` with `["**", "*state*"]`.
