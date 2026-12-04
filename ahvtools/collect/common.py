# SPDX-FileCopyrightText: 2026 Nir (maliknir)
# SPDX-License-Identifier: Apache-2.0

"""Shared helpers and the normalized inventory model.

Every collector (v4, v3, v2) produces the same structure so the tab builders,
health checks and exporters never need to know which API the data came from.
"""

from __future__ import annotations

import datetime as dt
from typing import Any


def g(d: Any, *paths: str, default: Any = None) -> Any:
    """Return the first non-None value found at any of the dotted paths."""
    for path in paths:
        cur = d
        ok = True
        for part in path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
                cur = cur[int(part)]
            else:
                ok = False
                break
        if ok and cur is not None:
            return cur
    return default


def ip_of(obj: Any) -> str:
    """Extract an IPv4 string from the v4 {"ipv4": {"value": ...}} shapes."""
    if obj is None:
        return ""
    if isinstance(obj, str):
        return obj
    if isinstance(obj, list):
        return ", ".join(filter(None, (ip_of(o) for o in obj)))
    v = g(obj, "ipv4.value", "value", "ip", "ipv6.value", "fqdn.value", default="") or ""
    return ip_of(v) if isinstance(v, dict) else str(v)


def to_int(v: Any, default: int | None = None) -> int | None:
    try:
        if v is None or v == "":
            return default
        return int(float(v))
    except (TypeError, ValueError):
        return default


def to_float(v: Any, default: float | None = None) -> float | None:
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def parse_time(v: Any) -> dt.datetime | None:
    """Parse ISO strings and epoch seconds/ms/usecs into naive UTC datetimes."""
    if v in (None, "", 0):
        return None
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
        n = float(v)
        if n > 1e17:
            n /= 1e9  # nanoseconds
        elif n > 1e14:
            n /= 1e6  # microseconds
        elif n > 1e11:
            n /= 1e3  # milliseconds
        try:
            return dt.datetime.fromtimestamp(n, dt.timezone.utc).replace(tzinfo=None)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(v).strip().replace("Z", "+00:00")
    try:
        t = dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if t.tzinfo:
        t = t.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return t


def ppm_to_pct(v: Any) -> float | None:
    f = to_float(v)
    return None if f is None or f < 0 else round(f / 10000.0, 1)


def empty_inventory() -> dict:
    return {
        "source": {},
        "clusters": [],
        "hosts": [],
        "vms": [],
        "containers": [],
        "subnets": [],
        "vswitches": [],
        "host_nics": [],
        "images": [],
        "volume_groups": [],
        "recovery_points": [],
        "protection_policies": [],
        "categories": [],
        "protection_domains": [],
        "vdisk_map": [],          # (vm_uuid, container_uuid, size) from Prism Element virtual_disks
        "errors": [],
    }


def new_vm() -> dict:
    return {
        "uuid": "", "name": "", "description": "", "power_state": "",
        "cluster_uuid": "", "cluster_name": "", "host_uuid": "", "host_name": "",
        "sockets": 0, "cores_per_socket": 1, "threads_per_core": 1, "vcpus": 0,
        "memory_bytes": 0, "machine_type": "", "boot_type": "", "vtpm": False,
        "cpu_passthrough": False, "hard_pinning": False, "mem_overcommit": False,
        "vnuma_nodes": None, "gpus": [], "disks": [], "cdroms": [], "nics": [],
        "ngt": {"installed": False, "enabled": False, "version": "", "available_version": "",
                "reachable": None, "iso_mounted": False, "guest_os": "", "capabilities": [],
                "vss": None},
        "categories": {}, "project": "", "owner": "",
        "created": None, "updated": None,
        "protection_type": "", "protection_policy": "",
        "is_agent_vm": False, "bios_uuid": "", "is_template": False,
        "stats": {},
    }


SYSTEM_CONTAINERS = {"nutanixmanagementshare", "selfservicecontainer", "ntnx_pc_ctr"}


def is_system_container(name: str) -> bool:
    n = (name or "").lower()
    return n in SYSTEM_CONTAINERS or n.startswith("ntnx_") or n.startswith("nutanix_")


def record_error(inv: dict, step: str, exc: Exception) -> None:
    inv["errors"].append({"step": step, "error": str(exc)})


def new_snapshot(**kw) -> dict:
    """One vSnapshot row. kind: 'Recovery point (EC)' | 'PD snapshot' | 'VM snapshot'."""
    row = {"uuid": "", "name": "", "kind": "", "group": "", "vm_uuid": "", "vm_name": "", "power_state": "",
           "cluster_name": "", "host_name": "", "created": None, "expires": None, "type": "", "status": "",
           "location": "", "reclaimable_bytes": None, "size_bytes": None, "snapshot_id": "", "vms_in_snapshot": None}
    row.update(kw)
    return row


def attach_vm(row: dict, vm: dict | None) -> dict:
    if vm:
        row["vm_name"] = row.get("vm_name") or vm.get("name", "")
        row["power_state"] = vm.get("power_state", "")
        row["cluster_name"] = row.get("cluster_name") or vm.get("cluster_name", "")
        row["host_name"] = vm.get("host_name", "")
    return row
