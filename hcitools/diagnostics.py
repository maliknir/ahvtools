# SPDX-FileCopyrightText: 2026 Nir (maliknir)
# SPDX-License-Identifier: Apache-2.0

"""Redacted diagnostics: the *shape* of the raw API responses, safe to post in a GitHub issue.

Real Prism Central versions differ in field names; this file lets a tester send exactly what
their PC returned without leaking anything identifying:
  * every string becomes "<str:N>" (its length) - except enum-like values (ON, VLAN, UEFI ...),
    "$objectType" values and version numbers, which carry no identity but explain behaviour;
  * UUIDs become stable hashes ("uuid:1a2b3c4d"), so links between objects stay checkable
    (e.g. does a VM disk's container ID match any container?) without revealing the IDs;
  * lists are cut to the first 2 items; numbers and booleans are kept.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from . import TOOL_NAME, __version__

UUID_RE = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
ENUM_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,40}$")
VERSION_RE = re.compile(r"^(pc\.|AHV |el\d|v)?\d+(\.\d+){1,4}([.-][\w.-]{0,20})?$")
IP_RE = re.compile(r"\b\d{1,3}(\.\d{1,3}){3}\b")
KEEP_KEYS = {"$objectType", "kind", "api_version", "type", "subnetType", "powerState", "power_state",
             "machineType", "busType", "adapter_type", "device_type", "model", "nicType", "recoveryPointType",
             "status", "state", "hypervisorTypes", "clusterFunction", "service_list"}


def _h(s: str) -> str:
    return "uuid:" + hashlib.sha256(s.lower().encode()).hexdigest()[:8]


def redact(obj: Any, key: str = "") -> Any:
    if isinstance(obj, dict):
        return {k: redact(v, k) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v, key) for v in obj[:2]] + ([f"<+{len(obj) - 2} more>"] if len(obj) > 2 else [])
    if isinstance(obj, str):
        if UUID_RE.fullmatch(obj) or UUID_RE.fullmatch(obj.split("::")[-1]):
            return _h(obj.split("::")[-1])
        if UUID_RE.search(obj):  # e.g. a path: keep only the hashed IDs it contains
            return f"<str:{len(obj)} " + " ".join(_h(m) for m in UUID_RE.findall(obj)) + ">"
        if IP_RE.search(obj) or (":" in obj and re.fullmatch(r"[0-9a-fA-F:]{6,}", obj)):
            return "<ip>"  # checked before versions: 10.1.2.3 looks like a version number
        if key in KEEP_KEYS or key.startswith("$") or ENUM_RE.fullmatch(obj) or VERSION_RE.fullmatch(obj):
            return obj
        return f"<str:{len(obj)}>"
    return obj


def build(client, inv: dict) -> dict:
    src = inv.get("source", {})
    counts = {k: len(v) for k, v in inv.items() if isinstance(v, list)}
    return {
        "tool": f"{TOOL_NAME} {__version__}",
        "generated_utc": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "api": src.get("api"), "prism_version": src.get("pc_version"),
        "pe_access": [IP_RE.sub("<ip>", p.split(": ", 1)[-1]) for p in (src.get("pe_access") or "").split("; ") if p],
        "disk_container_links": src.get("disk_container_links"),
        "counts": counts,
        "warnings": [{"step": redact(e["step"]), "error": UUID_RE.sub(lambda m: _h(m.group(0)), e["error"])[:300]}
                     for e in inv.get("errors", [])],
        "api_calls": client.calls,
        "samples": {k: redact(v) for k, v in sorted(client.samples.items())},
    }


def write(client, inv: dict, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(build(client, inv), indent=1, default=str))
    return path
