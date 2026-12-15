# SPDX-License-Identifier: Apache-2.0
"""Packed member offsets from the retained SystemVerilog AST."""

import re
from functools import lru_cache

from najaeda import naja

from . import snl

_PACKAGE_TYPE = re.compile(r"([a-zA-Z_$][\w$]*)::([a-zA-Z_$][\w$]*)", re.ASCII)


def _struct(record, width):
    if record and record.get("canonical_kind") == "packed_struct":
        layout = record["struct"]
        if layout["width"] == width:
            return layout["fields"]
    return ()


class PackedFields:
    """Query-local cache, so no type records outlive the loaded AST."""

    def __init__(self):
        # Package lookup is global to the latest linked DB. A name alone
        # cannot establish identity if another user DB also has a link.
        self._single_db = None
        self._layout = lru_cache(maxsize=256)(_layout)
        self._package_type = lru_cache(maxsize=256)(naja.intentPackageMember)

    def _package_fields(self, member_type, width):
        # Slang explicitly qualifies package typedefs. Resolve that name in
        # the AST; the display spellings of anonymous/local types are opaque.
        match = _PACKAGE_TYPE.fullmatch(member_type)
        if match:
            if self._single_db is None:
                self._single_db = len(list(naja.NLUniverse.get().getUserDBs())) == 1
            if self._single_db:
                return _struct(self._package_type(*match.groups()), width)
        return ()

    def annotations(self, obj):
        if obj is None or not naja.intentAvailable():
            return {}
        is_bit = isinstance(obj, (naja.SNLBusTermBit, naja.SNLBusNetBit))
        if not is_bit and snl.is_bus(obj):
            return {}
        fields = self._layout(obj.getBus() if is_bit else obj)
        offset = obj.getBit() if is_bit else 0
        path = []
        while fields:
            member = next((f for f in fields if f["lsb"] <= offset <= f["msb"]), None)
            if member is None:
                break
            path.append(member["name"])
            offset -= member["lsb"]
            fields = self._package_fields(member["type"], member["msb"] - member["lsb"] + 1)
        return {"field": ".".join(path), "field_bit": offset} if path else {}

    def span(self, obj, path):
        if not naja.intentAvailable():
            return None
        fields = self._layout(obj)
        base = 0
        width = snl.obj_width(obj)
        for name in path.split("."):
            member = next((f for f in fields if f["name"] == name), None)
            if member is None:
                return None
            base += member["lsb"]
            width = member["msb"] - member["lsb"] + 1
            fields = self._package_fields(member["type"], width)
        return base, width


def _layout(obj):
    width = snl.obj_width(obj)
    if snl.is_bus(obj) and (obj.getMSB(), obj.getLSB()) != (width - 1, 0):
        return ()
    return _struct(naja.intentTypeOf(obj), width)
