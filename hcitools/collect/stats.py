# SPDX-FileCopyrightText: 2026 Nir (maliknir)
# SPDX-License-Identifier: Apache-2.0

"""Live usage stats from the v3 groups API (available on every Prism Central).

These are point-in-time values, the same kind of "quick stats" RVTools shows on
vHost (CPU usage %, Memory usage %) and vCPU/vMemory (overall / consumed).
"""

from __future__ import annotations

from ..client import PrismClient
from .common import ppm_to_pct, record_error, to_float, to_int

VM_ATTRS = [
    "vm_name",
    "hypervisor_cpu_usage_ppm",
    "memory_usage_ppm",
    "controller_user_bytes",
    "controller_num_iops",
    "controller_io_bandwidth_kBps",
    "controller_avg_io_latency_usecs",
]
HOST_ATTRS = ["host_name", "hypervisor_cpu_usage_ppm", "hypervisor_memory_usage_ppm"]
CONTAINER_ATTRS = [
    "container_name",
    "storage.capacity_bytes",
    "storage.usage_bytes",
    "storage.free_bytes",
    "storage.user_capacity_bytes",
    "storage.user_usage_bytes",
    "storage.user_free_bytes",
]
CLUSTER_ATTRS = ["cluster_name", "storage.capacity_bytes", "storage.usage_bytes",
                 "hypervisor_cpu_usage_ppm", "hypervisor_memory_usage_ppm"]


def attach_stats(client: PrismClient, inv: dict) -> None:
    client.progress("Live stats (groups API)")
    try:
        vm_stats = client.groups("mh_vm", VM_ATTRS)
        for vm in inv["vms"]:
            s = vm_stats.get(vm["uuid"])
            if not s:
                continue
            vm["stats"] = {
                "cpu_pct": ppm_to_pct(s.get("hypervisor_cpu_usage_ppm")),
                "mem_pct": ppm_to_pct(s.get("memory_usage_ppm")),
                "used_bytes": to_int(s.get("controller_user_bytes")),
                "iops": to_int(s.get("controller_num_iops")),
                "bw_kbps": to_int(s.get("controller_io_bandwidth_kBps")),
                "latency_us": to_int(s.get("controller_avg_io_latency_usecs")),
            }
    except Exception as exc:  # noqa: BLE001
        record_error(inv, "stats: VMs", exc)

    try:
        host_stats = client.groups("host", HOST_ATTRS)
        for h in inv["hosts"]:
            s = host_stats.get(h["uuid"])
            if s:
                h["cpu_usage_pct"] = ppm_to_pct(s.get("hypervisor_cpu_usage_ppm"))
                h["mem_usage_pct"] = ppm_to_pct(s.get("hypervisor_memory_usage_ppm"))
    except Exception as exc:  # noqa: BLE001
        record_error(inv, "stats: hosts", exc)

    try:
        ctr_stats = client.groups("storage_container", CONTAINER_ATTRS)
        for c in inv["containers"]:
            s = ctr_stats.get(c["uuid"])
            if not s:
                continue
            cap = to_float(s.get("storage.user_capacity_bytes") or s.get("storage.capacity_bytes"))
            used = to_float(s.get("storage.user_usage_bytes") or s.get("storage.usage_bytes"))
            free = to_float(s.get("storage.user_free_bytes") or s.get("storage.free_bytes"))
            if cap is not None:
                c["capacity_bytes"] = int(cap)
            if used is not None:
                c["used_bytes"] = int(used)
            if free is not None:
                c["free_bytes"] = int(free)
            elif cap is not None and used is not None:
                c["free_bytes"] = int(cap - used)
    except Exception as exc:  # noqa: BLE001
        record_error(inv, "stats: storage containers", exc)

    try:
        cl_stats = client.groups("cluster", CLUSTER_ATTRS)
        for c in inv["clusters"]:
            s = cl_stats.get(c["uuid"])
            if s:
                c["storage_capacity_bytes"] = to_int(s.get("storage.capacity_bytes"))
                c["storage_used_bytes"] = to_int(s.get("storage.usage_bytes"))
                c["cpu_usage_pct"] = ppm_to_pct(s.get("hypervisor_cpu_usage_ppm"))
                c["mem_usage_pct"] = ppm_to_pct(s.get("hypervisor_memory_usage_ppm"))
    except Exception as exc:  # noqa: BLE001
        record_error(inv, "stats: clusters", exc)


def enrich_from_v3(client: PrismClient, inv: dict) -> None:
    """Project and owner live in v3 VM metadata; v4 only exposes owner extIds."""
    try:
        meta = {}
        for e in client.v3_list("vm", length=500, label="VM metadata (v3)"):
            md = e.get("metadata") or {}
            meta[md.get("uuid")] = md
        for vm in inv["vms"]:
            md = meta.get(vm["uuid"])
            if not md:
                continue
            vm["project"] = vm["project"] or (md.get("project_reference") or {}).get("name", "")
            vm["owner"] = vm["owner"] or (md.get("owner_reference") or {}).get("name", "")
    except Exception as exc:  # noqa: BLE001
        record_error(inv, "v3 enrichment (project/owner)", exc)
