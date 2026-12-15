# SPDX-License-Identifier: Apache-2.0
"""Design session: one design per server process.

Owns the loaded netlist, the lazily built source index, and the directories
used to resolve relative source paths. This is the structural provider; the
optional intent provider plugs in next to it without touching tool handlers.
"""

from __future__ import annotations

import os
from typing import List, Optional, Union

from najaeda import naja

from . import loader, snl
from .errors import NoDesignError, ScopeError
from .runtime import design_mutation, serialized

_SIDECAR_META = "naja_scope_session.json"


class Session:
    """Structural provider: live SNL + source index + load metadata.

    The optional `IntentProvider` sits next to this structural provider:
    `self.intent`, a thin client over naja's in-engine
    SNL↔slang link. The link is warm-only (a slang Compilation is never
    serializable — see intent.py), so `intent_available` is True only after a
    SystemVerilog load with `keep_ast_link`; a cold snapshot load has none until
    a warm (re)load via `load_intent`.
    """

    def __init__(self):
        self.source_dirs: List[str] = []
        self.loaded_files: List[str] = []
        # Inputs captured at elaboration so load_intent can re-elaborate the
        # SAME design with the AST link (a snapshot does not carry the flist).
        self.load_spec: dict = {}
        from . import intent as intent_mod
        self.intent = intent_mod.IntentProvider(self)

    # -- lifecycle -----------------------------------------------------------

    @design_mutation
    def reset(self):
        loader.reset_universe()
        self.__init__()

    def has_top(self) -> bool:
        return snl.has_top()

    def require_top(self) -> "snl.InstNode":
        if not self.has_top():
            raise NoDesignError()
        return snl.top_node()

    def _record_sources(self, files: List[str]):
        self.loaded_files.extend(files)
        for f in files:
            d = os.path.dirname(os.path.abspath(f))
            if d not in self.source_dirs:
                self.source_dirs.append(d)
        cwd = os.getcwd()
        if cwd not in self.source_dirs:
            self.source_dirs.append(cwd)

    @design_mutation
    def load_systemverilog(self, files: List[str], flist: Optional[str] = None,
                           top: Optional[str] = None,
                           keep_assigns: bool = True,
                           keep_ast_link: bool = False,
                           defines: Optional[List[str]] = None,
                           allow_unknown_designs: bool = False,
                           blackbox_multi_writer_memories: bool = False,
                           default_timescale: Optional[str] = None) -> "snl.InstNode":
        if self.has_top():
            # One design per session: a new elaboration replaces the loaded
            # one. Loading into the same top DB and default library fails in
            # najaeda ("No top design was found"), and the old sources, load
            # spec and intent link would describe the wrong design. Check the
            # inputs first, as load_intent does, so a mistyped path does not
            # cost the design the session already holds.
            missing = [p for p in [*(files or []), *([flist] if flist else [])]
                       if not os.path.isfile(p)]
            if missing:
                raise ScopeError("load_systemverilog: source files are missing, "
                                 f"the loaded design is kept: {missing[:5]}")
            self.reset()
        loader.load_systemverilog(files, flist=flist, top=top,
                                  keep_assigns=keep_assigns,
                                  keep_ast_link=keep_ast_link,
                                  defines=defines,
                                  allow_unknown_designs=allow_unknown_designs,
                                  blackbox_multi_writer_memories=blackbox_multi_writer_memories,
                                  default_timescale=default_timescale)
        self._record_sources(files)
        if flist:
            self._record_sources([flist])
        self.load_spec = {"files": list(files or []), "flist": flist,
                          "top": top, "defines": defines,
                          "allow_unknown_designs": allow_unknown_designs,
                          "blackbox_multi_writer_memories": blackbox_multi_writer_memories,
                          "default_timescale": default_timescale}
        return snl.top_node()

    @design_mutation
    def load_verilog(self, files: List[str], keep_assigns: bool = True,
                     allow_unknown_designs: bool = False,
                     yosys_source_attributes: bool = False) -> "snl.InstNode":
        loader.load_verilog(files, keep_assigns=keep_assigns,
                            allow_unknown_designs=allow_unknown_designs,
                            yosys_source_attributes=yosys_source_attributes)
        self._record_sources(files)
        self.load_spec = {"files": list(files or []), "flist": None,
                          "top": None}
        return snl.top_node()

    @design_mutation
    def load_vhdl(self, file: Union[str, List[str]], top: Optional[str] = None,
                  keep_ast_link: bool = False, library: Optional[str] = None):
        design = loader.load_vhdl(file, top=top, keep_ast_link=keep_ast_link,
                                  library=library)
        self._record_sources([file] if isinstance(file, str) else list(file))
        self.load_spec = {"language": "vhdl", "files": list(self.loaded_files),
                          "top": top, "library": library}
        return snl.top_node() if design is not None else None

    # -- intent layer --------------------------------------------------------

    @design_mutation
    def load_intent(self, flist: Optional[str] = None,
                    files: Optional[List[str]] = None,
                    top: Optional[str] = None,
                    env: Optional[dict] = None) -> "intent.IntentProvider":
        """Make the warm intent layer available. If a load already retained the
        AST link, this is a no-op. Otherwise (loaded without intent,
        or a cold snapshot) it re-elaborates the SAME design WITH the link, from
        the inputs captured at load (a snapshot does not carry them, so a cold
        session must have the flist/files in load_spec or pass them here).

        Re-elaboration is cheap (~12s cva6-small / ~29s cva6-full). The exact
        relink-without-re-elaboration tier is not yet implemented.
        """
        if naja.intentAvailable():
            return self.intent
        spec = self.load_spec or {}
        files = files if files is not None else spec.get("files")
        flist = flist if flist is not None else spec.get("flist")
        top = top if top is not None else spec.get("top")
        defines = spec.get("defines")
        allow_unknown_designs = spec.get("allow_unknown_designs", False)
        blackbox_multi_writer_memories = spec.get(
            "blackbox_multi_writer_memories", False)
        default_timescale = spec.get("default_timescale")
        if not files and not flist:
            raise ScopeError(
                "load_intent needs a flist or files to elaborate the intent "
                "layer (warm load); a cold snapshot does not carry them — pass "
                "flist=/files=. Cold relink-without-re-elaboration is deferred.")
        if spec.get("language") == "vhdl" and flist:
            raise ScopeError("load_intent takes files=, not flist=, for a "
                             "VHDL session.")
        # Re-elaboration destroys the universe first: a moved source must not
        # cost the design the session already holds.
        missing = [p for p in [*(files or []), *([flist] if flist else [])]
                   if not os.path.isfile(p)]
        if missing:
            raise ScopeError("load_intent cannot re-elaborate, source files "
                             f"are missing: {missing[:5]}")
        if env:
            for k, v in env.items():
                os.environ[k] = v
        if spec.get("language") == "vhdl":
            # One batch: units resolve in any order, however they were first
            # loaded call by call.
            loader.reset_universe()
            self.__init__()
            self.load_vhdl(files, top=top, keep_ast_link=True,
                           library=spec.get("library"))
            return self.intent
        # A fresh elaboration WITH the AST link, replacing the current universe.
        loader.reset_universe()
        self.__init__()
        self.load_systemverilog(files or [], flist=flist, top=top,
                                keep_ast_link=True, defines=defines,
                                allow_unknown_designs=allow_unknown_designs,
                                blackbox_multi_writer_memories=blackbox_multi_writer_memories,
                                default_timescale=default_timescale)
        return self.intent

    @property
    def intent_available(self) -> bool:
        return bool(naja.intentAvailable())

    # -- source resolution ---------------------------------------------------

    def find_source_file(self, path: str) -> Optional[str]:
        """Resolve a (possibly relative) sv_src_file path against known dirs."""
        if os.path.isabs(path):
            return path if os.path.isfile(path) else None
        for d in self.source_dirs:
            candidate = os.path.join(d, path)
            if os.path.isfile(candidate):
                return candidate
        return path if os.path.isfile(path) else None

    # -- snapshots ------------------------------------------------------------

    @serialized
    def save_snapshot(self, directory: str) -> dict:
        self.require_top()
        loader.dump_naja_if(directory)
        import json
        with open(os.path.join(directory, _SIDECAR_META), "w",
                  encoding="utf-8") as f:
            json.dump({"source_dirs": self.source_dirs,
                       "loaded_files": self.loaded_files,
                       # Persist the elaboration inputs so the warm-only intent
                       # layer can be re-elaborated after a cold snapshot reload
                       # without re-specifying the flist (a Compilation never
                       # serializes — see intent.py).
                       "load_spec": self.load_spec}, f)
        return {"path": directory}

    @design_mutation
    def load_snapshot(self, directory: str) -> "snl.InstNode":
        if not os.path.isdir(directory):
            raise ScopeError(f"Snapshot directory not found: {directory}")
        loader.load_naja_if(directory)
        meta_path = os.path.join(directory, _SIDECAR_META)
        if os.path.isfile(meta_path):
            import json
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            self.source_dirs = meta.get("source_dirs", [])
            self.loaded_files = meta.get("loaded_files", [])
            self.load_spec = meta.get("load_spec", {}) or {}
        return self.require_top()


SESSION = Session()
