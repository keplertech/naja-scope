# Changelog

## 0.2.1

- Require najaeda >=0.8.4 and naja-schematic >=0.4.0,<0.5 for the optional schematic extra.
- Refresh CVA6 demos to a validated upstream main revision, with separate RV32/RV64 snapshot and hierarchy regressions.
- Review CORE-V-MCU lowering changes and strengthen register, memory and clock checks.
- Cache pip downloads across CI runs, including failed demo jobs.
- Refresh repository and PyPI documentation.

## 0.2.0

- **Breaking for MCP clients:** all hierarchical paths and search patterns
  now use arrays of exact names; string paths are rejected. Bus selections
  use a separate `bit` field. Results return array paths, and cone subtree
  groups are lists of records. Schematic net/trace targets use `{path, bit}`
  records. See [migration examples](docs/paths.md).
