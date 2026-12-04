# SPDX-FileCopyrightText: 2026 Nir (maliknir)
# SPDX-License-Identifier: Apache-2.0

"""Link VM disks to storage containers, tolerating differences between API versions.

Order: container UUID (case-insensitive) -> container name -> NDFS path (v2) -> Prism Element
virtual_disks map (authoritative, collected per cluster). The result is cached in
``inv["container_vms"]`` / ``inv["container_prov"]`` and summarised in the source info, so a
missing link shows up as a number instead of silently giving "0 VMs".
"""

from __future__ import annotations

from collections import Counter, defaultdict


def link_disks_to_containers(inv: dict) -> None:
    by_uuid = {(c["uuid"] or "").lower(): c for c in inv["containers"]}
    by_name = {}
    for c in inv["containers"]:
        by_name.setdefault((c.get("cluster_name", ""), (c["name"] or "").lower()), c)
        by_name.setdefault(("*", (c["name"] or "").lower()), c)

    how = Counter()
    total = 0
    ctr_vms: dict[str, set] = defaultdict(set)
    ctr_prov: dict[str, int] = defaultdict(int)
    linked_vms = set()
    for vm in inv["vms"]:
        for d in vm["disks"]:
            if d.get("is_vg"):
                continue
            total += 1
            c = by_uuid.get((d.get("container_uuid") or "").lower())
            if c:
                how["uuid"] += 1
            if not c and d.get("container_name"):
                n = d["container_name"].lower()
                c = by_name.get((vm["cluster_name"], n)) or by_name.get(("*", n))
                if c:
                    how["name"] += 1
            if not c and d.get("ndfs_path"):
                n = d["ndfs_path"].strip("/").split("/")[0].lower()
                c = by_name.get((vm["cluster_name"], n)) or by_name.get(("*", n))
                if c:
                    how["path"] += 1
            if c:
                d["container_uuid"], d["container_name"] = c["uuid"], c["name"]
                ctr_vms[c["uuid"]].add(vm["uuid"])
                ctr_prov[c["uuid"]] += d.get("size_bytes") or 0
                linked_vms.add(vm["uuid"])
            else:
                how["unlinked"] += 1

    # Prism Element's own vDisk list fills whatever the VM payloads could not
    pe_links = 0
    vm_by_uuid = {vm["uuid"].lower(): vm for vm in inv["vms"]}
    for vm_uuid, ctr_uuid, size in inv.get("vdisk_map") or []:
        c = by_uuid.get(ctr_uuid)
        vm = vm_by_uuid.get(vm_uuid)
        if not c or not vm:
            continue
        if vm["uuid"] not in ctr_vms[c["uuid"]]:
            pe_links += 1
        ctr_vms[c["uuid"]].add(vm["uuid"])
        if vm["uuid"] not in linked_vms:
            ctr_prov[c["uuid"]] += size or 0
    if pe_links:
        how["prism element"] = pe_links

    inv["container_vms"] = {k: sorted(v) for k, v in ctr_vms.items()}
    inv["container_prov"] = dict(ctr_prov)
    parts = ", ".join(f"{k} {v}" for k, v in how.items() if v)
    inv["source"]["disk_container_links"] = f"{total - how['unlinked']}/{total} vDisks linked ({parts or 'none'})"


def derive_policy_membership(inv: dict) -> None:
    """EC protection policies select VMs by category. When the VM payload doesn't name its policy
    (v3, older v4), a VM carrying one of a policy's categories is protected by it."""
    rules = []
    for p in inv.get("protection_policies") or []:
        for c in p.get("categories") or []:
            k, _, v = c.partition(":")
            if k and v:
                rules.append((k, v, p["name"]))
    if not rules:
        return
    for vm in inv["vms"]:
        if vm.get("protection_policy"):
            continue
        for k, v, name in rules:
            if v in (vm["categories"].get(k) or []):
                vm["protection_policy"] = name
                if vm.get("protection_type") in ("", None, "UNPROTECTED"):
                    vm["protection_type"] = "RULE_PROTECTED"
                break
