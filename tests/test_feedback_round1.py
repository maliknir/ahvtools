# SPDX-FileCopyrightText: 2026 Nir (maliknir)
# SPDX-License-Identifier: Apache-2.0

"""Regression tests for the first tester's feedback (v1.2.0):

1. vSnapshot says whether a snapshot is an EC recovery point or a PD snapshot
2. vSnapshot shows the owning VM's name (v4 list responses may omit vmRecoveryPoints)
3. vSnapshot shows how much space deleting a snapshot would reclaim (PD snapshots)
4. vSubnet distinguishes basic from advanced (Flow Virtual Networking) subnets
5. vContainer counts the VMs on each container
"""

import json
import re
import threading

import pytest
from openpyxl import load_workbook

from ahvtools.cli import main
from ahvtools.collect.common import empty_inventory, new_vm
from ahvtools.collect.linking import derive_policy_membership, link_disks_to_containers
from ahvtools.mock import make_server


@pytest.fixture(scope="module", params=["v4", "v3"])
def pc(request):
    srv = make_server(port=0, api=request.param, num_vms=80, num_clusters=3)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield request.param, f"127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def _export(server, tmp_path, *extra):
    rc = main(["-s", server, "-u", "admin", "-p", "nutanix/4u", "-NoVerifySSL", "-d", str(tmp_path),
               "-f", "x.xlsx", "-quiet", *extra])
    assert rc == 0
    wb = load_workbook(tmp_path / "x.xlsx", read_only=True)
    out = {}
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        out[ws.title] = [dict(zip(rows[0], r)) for r in rows[1:]] if rows else []
    return out


def test_snapshot_type_vm_name_and_reclaimable(pc, tmp_path):
    api, server = pc
    t = _export(server, tmp_path)
    snaps = t["vSnapshot"]
    kinds = {r["Snapshot type"] for r in snaps}
    assert {"Recovery point (EC)", "PD snapshot"} <= kinds
    assert all(r["VM"] for r in snaps), "every snapshot row names its VM"
    pd = [r for r in snaps if r["Snapshot type"] == "PD snapshot"]
    assert pd and all(isinstance(r["Reclaimable MiB"], int) for r in pd)
    assert all(r["Protection domain / policy"] for r in pd)
    assert all(r["Reclaimable MiB"] is None for r in snaps if r["Snapshot type"] == "Recovery point (EC)")
    pds = [r for r in t["vProtection"] if r["Type"].startswith("Protection domain")]
    assert pds and all(r["Snapshot exclusive usage MiB"] for r in pds)
    # PD-protected VMs must not be reported as unprotected
    pd_vms = {r["VM"] for r in pd}
    unprotected = {r["Name"] for r in t["vHealth"] if r["Message type"] == "Unprotected VM"}
    assert not (pd_vms & unprotected)


def test_subnet_basic_vs_advanced(pc, tmp_path):
    api, server = pc
    subs = {r["Subnet"]: r for r in _export(server, tmp_path)["vSubnet"]}
    assert subs["vpc-tenant-a-app"]["Networking"] == "Advanced (Flow Virtual Networking)"
    if api == "v4":  # v3 has no explicit flag for advanced VLAN subnets
        assert subs["fvn-external"]["Networking"] == "Advanced (Flow Virtual Networking)"
        assert subs["prod-web"]["Networking"] == "Basic"


def test_container_vm_counts(pc, tmp_path):
    api, server = pc
    t = _export(server, tmp_path)
    ctrs = [r for r in t["vContainer"] if not r["System container"]]
    assert sum(r["# VMs"] for r in ctrs) > 0
    assert all(r["# VMs"] > 0 for r in ctrs if r["Name"].startswith("default-container"))
    assert "linked" in t["vSource"][0]["vDisk to container links"]


def test_no_pe_switch(pc, tmp_path):
    api, server = pc
    t = _export(server, tmp_path, "-NoPE")
    assert not [r for r in t["vSnapshot"] if r["Snapshot type"] == "PD snapshot"]


def test_diagnostics_are_redacted(pc, tmp_path):
    api, server = pc
    _export(server, tmp_path, "-Diagnostics")
    f = next(tmp_path.glob("AHVTools_diagnostics_*.json"))
    txt = f.read_text()
    d = json.loads(txt)
    assert d["samples"] and d["counts"]["vms"] == 80
    for pat in (r"\b10\.\d+\.\d+\.\d+\b", r"NTNX-[A-Z]", r"[0-9a-f]{8}-[0-9a-f]{4}-", r"nutanix/4u", r"\bweb-\d\d\b"):
        assert not re.search(pat, txt), f"leaked {pat}"


# ---------------------------------------------------------------- linking units
def _inv():
    inv = empty_inventory()
    inv["containers"] = [{"uuid": "AAAA-1", "name": "Default", "cluster_name": "c1"},
                         {"uuid": "bbbb-2", "name": "data", "cluster_name": "c1"}]
    vm = new_vm()
    vm.update(uuid="vm1", name="a", cluster_name="c1")
    vm["disks"] = [{"container_uuid": "aaaa-1", "size_bytes": 10, "is_vg": False},          # case differs
                   {"container_uuid": "", "container_name": "DATA", "size_bytes": 5, "is_vg": False},  # name only
                   {"container_uuid": "", "ndfs_path": "/default/.acropolis/vmdisk/x", "size_bytes": 1, "is_vg": False}]
    vm2 = new_vm()
    vm2.update(uuid="vm2", name="b", cluster_name="c1")
    vm2["disks"] = [{"container_uuid": "", "size_bytes": 7, "is_vg": False}]  # no info at all in VM payload
    inv["vms"] = [vm, vm2]
    inv["vdisk_map"] = [("vm2", "bbbb-2", 7)]  # ...but Prism Element knows
    return inv


def test_linking_fallbacks():
    inv = _inv()
    link_disks_to_containers(inv)
    assert inv["container_vms"]["AAAA-1"] == ["vm1"]
    assert sorted(inv["container_vms"]["bbbb-2"]) == ["vm1", "vm2"]
    assert "uuid 1" in inv["source"]["disk_container_links"] and "prism element 1" in inv["source"]["disk_container_links"]


def test_policy_membership_from_categories():
    inv = empty_inventory()
    inv["protection_policies"] = [{"name": "Gold", "categories": ["Env:Prod"]}]
    a, b = new_vm(), new_vm()
    a["categories"] = {"Env": ["Prod"]}
    b["categories"] = {"Env": ["Dev"]}
    inv["vms"] = [a, b]
    derive_policy_membership(inv)
    assert a["protection_policy"] == "Gold" and a["protection_type"] == "RULE_PROTECTED"
    assert b["protection_policy"] == ""


def test_old_snapshot_findings_identify_the_snapshot(pc, tmp_path):
    """Round 2: policy recovery points are unnamed - findings must still say which VM and which RP (by ID)."""
    api, server = pc
    t = _export(server, tmp_path)
    old = [r for r in t["vHealth"] if r["Message type"] == "Old snapshot"]
    assert old
    for r in old:
        assert "''" not in r["Message"] and "(ID " in r["Message"]
        assert r["Name"] and not r["Name"].startswith("(unknown")
    # grouped: at most one finding per VM and snapshot type
    keys = [(r["Name"], r["Message"].split(" older than")[0].split(" ", 1)[1]) for r in old]
    assert len(keys) == len(set(keys))
    ids = {r["Snapshot ID"] for r in t["vSnapshot"]}
    assert any(i and i in r["Message"] for r in old for i in ids)  # IDs match vSnapshot
