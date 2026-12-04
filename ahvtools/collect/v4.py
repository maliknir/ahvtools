# SPDX-FileCopyrightText: 2026 Nir (maliknir)
# SPDX-License-Identifier: Apache-2.0

"""Collector for Prism Central v4 REST APIs (pc.2024.3 and later).

Field access is deliberately defensive (g() with several candidate paths) because
v4 namespaces evolve between minor versions (e.g. VM NICs moved from
backingInfo/networkInfo to nicBackingInfo/nicNetworkInfo in vmm v4.1).
"""

from __future__ import annotations

from ..client import PrismClient
from .common import (attach_vm, empty_inventory, g, ip_of, is_system_container, new_snapshot, new_vm, parse_time,
                     record_error, to_int)

CL = "/api/clustermgmt/v4.0/config"
NET = "/api/networking/v4.0/config"
VMM = "/api/vmm/v4.0"
PRISM = "/api/prism/v4.0/config"
VOL = "/api/volumes/v4.0/config"
DP = "/api/dataprotection/v4.0/config"
POL = "/api/datapolicies/v4.0/config"

PER_ENTITY_CALL_LIMIT = 300  # avoid thousands of follow-up calls on huge estates


def probe(client: PrismClient) -> bool:
    client.get(f"{CL}/clusters", params={"$limit": 1})
    return True


def _step(inv: dict, name: str, fn) -> None:
    try:
        fn()
    except Exception as exc:  # noqa: BLE001 - one failing endpoint must not kill the export
        record_error(inv, name, exc)


def collect(client: PrismClient) -> dict:
    inv = empty_inventory()
    inv["source"]["api"] = "v4"
    lookups: dict[str, dict] = {"clusters": {}, "hosts": {}, "containers": {}, "subnets": {},
                                "images": {}, "categories": {}, "policies": {}, "vswitches": {}}

    # -------------------------------------------------------------- clusters
    def clusters():
        for c in client.v4_list(f"{CL}/clusters", label="Clusters"):
            functions = g(c, "config.clusterFunction", default=[]) or []
            if "PRISM_CENTRAL" in functions:
                inv["source"]["pc_name"] = c.get("name", "")
                inv["source"]["pc_uuid"] = c.get("extId", "")
                inv["source"]["pc_version"] = g(c, "config.buildInfo.version", default="")
                continue
            nodes = g(c, "nodes.nodeList", default=[]) or []
            cl = {
                "uuid": c.get("extId", ""),
                "name": c.get("name", ""),
                "version": g(c, "config.buildInfo.version", default=""),
                "full_version": g(c, "config.buildInfo.fullVersion", default=""),
                "hypervisors": ", ".join(g(c, "config.hypervisorTypes", default=[]) or []),
                "num_nodes": g(c, "nodes.numberOfNodes", default=len(nodes)),
                "rf": g(c, "config.redundancyFactor"),
                "ft_current": g(c, "config.faultToleranceState.currentMaxFaultTolerance"),
                "ft_desired": g(c, "config.faultToleranceState.desiredMaxFaultTolerance"),
                "domain_awareness": g(c, "config.faultToleranceState.domainAwarenessLevel", default=""),
                "timezone": g(c, "config.timezone", default=""),
                "is_lts": g(c, "config.isLts"),
                "arch": g(c, "config.clusterArch", default=""),
                "external_ip": ip_of(g(c, "network.externalAddress")),
                "dns": [ip_of(x) for x in (g(c, "network.nameServerIpList", default=[]) or [])],
                "ntp": [ip_of(x) for x in (g(c, "network.ntpServerIpList", default=[]) or [])],
                "vm_count": g(c, "vmCount"),
                "operation_mode": g(c, "config.operationMode", default=""),
            }
            inv["clusters"].append(cl)
            lookups["clusters"][cl["uuid"]] = cl
    _step(inv, "clusters", clusters)

    # ----------------------------------------------------------------- hosts
    def hosts():
        for h in client.v4_list(f"{CL}/hosts", label="Hosts"):
            cl_uuid = g(h, "cluster.uuid", "cluster.extId", "clusterExtId", default="")
            host = {
                "uuid": h.get("extId", ""),
                "name": h.get("hostName", ""),
                "cluster_uuid": cl_uuid,
                "cluster_name": g(h, "cluster.name", default=lookups["clusters"].get(cl_uuid, {}).get("name", "")),
                "host_type": h.get("hostType", ""),
                "hypervisor_ip": ip_of(g(h, "hypervisor.externalAddress")),
                "cvm_ip": ip_of(g(h, "controllerVm.externalAddress", "controllerVm.backplaneAddress")),
                "ipmi_ip": ip_of(g(h, "ipmi.ip")),
                "hypervisor_version": g(h, "hypervisor.fullName", default=""),
                "hypervisor_type": g(h, "hypervisor.type", default=""),
                "hypervisor_state": g(h, "hypervisor.state", default=""),
                "num_vms": g(h, "hypervisor.numberOfVms"),
                "block_model": h.get("blockModel", ""),
                "block_serial": h.get("blockSerial", ""),
                "node_serial": g(h, "nodeSerial", "serialNumber", "hardwareSerial", default=""),
                "cpu_model": h.get("cpuModel", ""),
                "sockets": to_int(h.get("numberOfCpuSockets"), 0),
                "cores": to_int(h.get("numberOfCpuCores"), 0),
                "threads": to_int(h.get("numberOfCpuThreads"), 0),
                "cpu_hz": to_int(g(h, "cpuFrequencyHz"), 0),
                "cpu_capacity_hz": to_int(g(h, "cpuCapacityHz"), 0),
                "memory_bytes": to_int(h.get("memorySizeBytes"), 0),
                "maintenance": g(h, "maintenanceState", default=""),
                "node_status": g(h, "nodeStatus", default=""),
                "degraded": g(h, "isDegraded"),
                "secure_booted": g(h, "isSecureBooted"),
                "boot_time": parse_time(g(h, "bootTimeUsecs")),
                "bios_version": g(h, "biosVersion", "bios.version", default=""),
                "bmc_version": g(h, "bmcVersion", "bmc.version", default=""),
                "gpus": [g(x, "name", "model", default=str(x)) for x in (g(h, "hostGpus", "gpuList", default=[]) or [])],
                "cpu_usage_pct": None, "mem_usage_pct": None,
            }
            inv["hosts"].append(host)
            lookups["hosts"][host["uuid"]] = host
    _step(inv, "hosts", hosts)

    # ------------------------------------------------------ storage containers
    def containers():
        for s in client.v4_list(f"{CL}/storage-containers", label="Storage containers"):
            cl_uuid = s.get("clusterExtId", "")
            ctr = {
                "uuid": s.get("containerExtId") or s.get("extId", ""),
                "name": s.get("name", ""),
                "cluster_uuid": cl_uuid,
                "cluster_name": s.get("clusterName") or lookups["clusters"].get(cl_uuid, {}).get("name", ""),
                "rf": s.get("replicationFactor"),
                "compression": s.get("isCompressionEnabled"),
                "compression_delay": s.get("compressionDelaySecs"),
                "dedup_cache": s.get("cacheDeduplication", ""),
                "dedup_disk": s.get("onDiskDedup", ""),
                "ec": s.get("erasureCode", ""),
                "encrypted": s.get("isEncrypted"),
                "internal": bool(s.get("isInternal")) or is_system_container(s.get("name", "")),
                "max_capacity": to_int(s.get("maxCapacityBytes")),
                "reserved": to_int(s.get("logicalExplicitReservedCapacityBytes")),
                "advertised": to_int(s.get("logicalAdvertisedCapacityBytes")),
                "capacity_bytes": None, "used_bytes": None, "free_bytes": None,
            }
            inv["containers"].append(ctr)
            lookups["containers"][ctr["uuid"]] = ctr
    _step(inv, "storage containers", containers)

    # ----------------------------------------------------------- networking
    def vswitches():
        for v in client.v4_list(f"{NET}/virtual-switches", label="Virtual switches"):
            hosts_ = []
            cl_names = []
            for c in v.get("clusters") or []:
                cl_names.append(lookups["clusters"].get(c.get("extId"), {}).get("name", c.get("extId", "")))
                for h in c.get("hosts") or []:
                    hosts_.append({
                        "host_uuid": h.get("extId", ""),
                        "host_name": lookups["hosts"].get(h.get("extId"), {}).get("name", h.get("extId", "")),
                        "nics": h.get("hostNics") or [],
                    })
            sw = {
                "uuid": v.get("extId", ""), "name": v.get("name", ""), "description": v.get("description", ""),
                "is_default": v.get("isDefault"), "mtu": v.get("mtu"), "bond_mode": v.get("bondMode", ""),
                "clusters": cl_names, "hosts": hosts_,
            }
            inv["vswitches"].append(sw)
            lookups["vswitches"][sw["uuid"]] = sw
    _step(inv, "virtual switches", vswitches)

    def subnets():
        vpc_names = {}
        try:
            vpc_names = {v.get("extId"): v.get("name", "") for v in client.v4_list(f"{NET}/vpcs", label="VPCs")}
        except Exception as exc:  # noqa: BLE001 - VPCs only exist with Flow Virtual Networking
            if "404" not in str(exc):
                record_error(inv, "VPCs", exc)
        for s in client.v4_list(f"{NET}/subnets", label="Subnets"):
            ipc = (s.get("ipConfig") or [{}])[0] or {}
            v4c = ipc.get("ipv4") or {}
            cidr = ""
            if g(v4c, "ipSubnet.ip.value"):
                cidr = f"{g(v4c, 'ipSubnet.ip.value')}/{g(v4c, 'ipSubnet.prefixLength', default='')}"
            pools = ", ".join(
                f"{ip_of(p.get('startIp'))}-{ip_of(p.get('endIp'))}" for p in (v4c.get("poolList") or [])
            )
            cl_uuid = g(s, "clusterReference", "clusterReference.extId", default="")
            if isinstance(cl_uuid, dict):
                cl_uuid = cl_uuid.get("extId", "")
            vs_uuid = g(s, "virtualSwitchReference", default="")
            if isinstance(vs_uuid, dict):
                vs_uuid = vs_uuid.get("extId", "")
            sn = {
                "uuid": s.get("extId", ""), "name": s.get("name", ""), "type": s.get("subnetType", ""),
                "vlan": s.get("networkId"), "cluster_uuid": cl_uuid,
                "cluster_name": s.get("clusterName") or lookups["clusters"].get(cl_uuid, {}).get("name", ""),
                "vswitch": lookups["vswitches"].get(vs_uuid, {}).get("name", s.get("virtualSwitchName", "") or ""),
                "vpc": g(s, "vpc.name", default="") or vpc_names.get(g(s, "vpcReference", default=""), "")
                       or (g(s, "vpcReference", default="") or ""),
                "cidr": cidr, "gateway": ip_of(v4c.get("defaultGatewayIp")),
                "ipam": bool(cidr), "pools": pools,
                "dhcp_server": ip_of(v4c.get("dhcpServerAddress")),
                "external": s.get("isExternal"), "nat": s.get("isNatEnabled"),
                # overlay (VPC) subnets are always Flow Virtual Networking; VLAN subnets say so explicitly
                "advanced": True if s.get("subnetType") == "OVERLAY" else s.get("isAdvancedNetworking"),
            }
            inv["subnets"].append(sn)
            lookups["subnets"][sn["uuid"]] = sn
    _step(inv, "subnets", subnets)

    def host_nics():
        hosts_list = inv["hosts"][: PER_ENTITY_CALL_LIMIT]
        for h in client.iter_progress(hosts_list, "Host NICs"):
            path = f"{CL}/clusters/{h['cluster_uuid']}/hosts/{h['uuid']}/host-nics"
            try:
                nics = client.v4_list(path)
            except Exception as exc:  # noqa: BLE001
                record_error(inv, f"host NICs {h['name']}", exc)
                continue
            for n in nics:
                inv["host_nics"].append({
                    "host_uuid": h["uuid"], "host_name": h["name"], "cluster_name": h["cluster_name"],
                    "uuid": n.get("extId", ""), "name": n.get("name", ""),
                    "mac": n.get("macAddress", ""),
                    "speed_kbps": to_int(g(n, "linkSpeedInKbps", "linkSpeedKbps")),
                    "status": g(n, "interfaceStatus", "linkStatus", "isLinkUp", default=""),
                    "ip": ip_of(n.get("ipv4Addresses")),
                    "driver": g(n, "driverVersion", default=""),
                    "firmware": g(n, "firmwareVersion", default=""),
                    "switch_id": g(n, "switchDeviceId", "switchMacAddress", "attachedSwitchInterfaceList.0.switchId", default=""),
                    "switch_port": g(n, "switchPortId", "attachedSwitchInterfaceList.0.port", default=""),
                    "vswitch": "",
                })
        # map NIC -> virtual switch through the vswitch host uplink lists
        for sw in inv["vswitches"]:
            for hh in sw["hosts"]:
                for nic_ref in hh["nics"]:
                    for n in inv["host_nics"]:
                        if n["host_uuid"] == hh["host_uuid"] and nic_ref in (n["uuid"], n["name"]):
                            n["vswitch"] = sw["name"]
    _step(inv, "host NICs", host_nics)

    # ------------------------------------------------------------ categories
    def categories():
        for c in client.v4_list(f"{PRISM}/categories", label="Categories"):
            cat = {"uuid": c.get("extId", ""), "key": c.get("key", ""), "value": c.get("value", ""),
                   "type": c.get("type", ""), "description": c.get("description", "")}
            inv["categories"].append(cat)
            lookups["categories"][cat["uuid"]] = cat
    _step(inv, "categories", categories)

    # ---------------------------------------------------------------- images
    def images():
        for i in client.v4_list(f"{VMM}/content/images", label="Images"):
            img = {
                "uuid": i.get("extId", ""), "name": i.get("name", ""), "type": i.get("type", ""),
                "size_bytes": to_int(i.get("sizeBytes")), "description": i.get("description", ""),
                "created": parse_time(i.get("createTime")), "updated": parse_time(i.get("lastUpdateTime")),
                "source": g(i, "source.url", default="") or "",
                "clusters": [lookups["clusters"].get(x, {}).get("name", x)
                             for x in (i.get("clusterLocationExtIds") or [])],
            }
            inv["images"].append(img)
            lookups["images"][img["uuid"]] = img
    _step(inv, "images", images)

    # ------------------------------------------------------ protection policies
    def policies():
        for p in client.v4_list(f"{POL}/protection-policies", label="Protection policies"):
            rpos = sorted({g(r, "schedule.recoveryPointObjectiveTimeSeconds")
                           for r in (p.get("replicationConfigurations") or [])
                           if g(r, "schedule.recoveryPointObjectiveTimeSeconds") is not None})
            pol = {
                "uuid": p.get("extId", ""), "name": p.get("name", ""), "description": p.get("description", ""),
                "categories": [lookups["categories"].get(c, {}).get("key", "") + ":" +
                               lookups["categories"].get(c, {}).get("value", c)
                               for c in (p.get("categoryIds") or [])],
                "rpo_seconds": rpos,
                "locations": [g(l, "label", "domainManagerExtId", default="")
                              for l in (p.get("replicationLocations") or [])],
            }
            inv["protection_policies"].append(pol)
            lookups["policies"][pol["uuid"]] = pol
    _step(inv, "protection policies", policies)

    # ------------------------------------------------------------------ VMs
    def vms():
        for v in client.v4_list(f"{VMM}/ahv/config/vms", label="VMs"):
            inv["vms"].append(_parse_vm(v, lookups))
    _step(inv, "VMs", vms)

    # -------------------------------------------------------- volume groups
    def volume_groups():
        vgs = client.v4_list(f"{VOL}/volume-groups", label="Volume groups")
        vm_names = {vm["uuid"]: vm["name"] for vm in inv["vms"]}
        for idx, v in enumerate(vgs):
            cl_uuid = g(v, "clusterReference", default="")
            if isinstance(cl_uuid, dict):
                cl_uuid = cl_uuid.get("extId", "")
            vg = {
                "uuid": v.get("extId", ""), "name": v.get("name", ""), "description": v.get("description", ""),
                "cluster_name": lookups["clusters"].get(cl_uuid, {}).get("name", cl_uuid),
                "sharing": v.get("sharingStatus", ""), "target": g(v, "targetName", "iscsiTargetName", default=""),
                "usage_type": v.get("usageType", ""), "hidden": v.get("isHidden", False),
                "disk_count": None, "size_bytes": None, "attachments": [],
            }
            if idx < PER_ENTITY_CALL_LIMIT and vg["uuid"]:
                try:
                    disks = client.v4_list(f"{VOL}/volume-groups/{vg['uuid']}/disks")
                    vg["disk_count"] = len(disks)
                    vg["size_bytes"] = sum(to_int(d.get("diskSizeBytes"), 0) for d in disks)
                except Exception as exc:  # noqa: BLE001
                    record_error(inv, f"volume group disks {vg['name']}", exc)
                try:
                    att = client.v4_list(f"{VOL}/volume-groups/{vg['uuid']}/vm-attachments")
                    vg["attachments"] = [vm_names.get(a.get("extId"), a.get("extId", "")) for a in att]
                except Exception as exc:  # noqa: BLE001
                    record_error(inv, f"volume group attachments {vg['name']}", exc)
            inv["volume_groups"].append(vg)
    _step(inv, "volume groups", volume_groups)

    # ------------------------------------------------------ recovery points
    def recovery_points():
        vm_lookup = {vm["uuid"]: vm for vm in inv["vms"]}
        rps = client.v4_list(f"{DP}/recovery-points", label="Recovery points")

        def has_vms(r):
            return any((v or {}).get("vmExtId") for v in (r.get("vmRecoveryPoints") or []))

        missing = [r for r in rps if not has_vms(r)]
        if missing:
            # Some PC versions omit vmRecoveryPoints from list responses, which left the VM column empty.
            # 1st choice: v3 vm_recovery_points (one row per VM, includes the VM name).
            try:
                from .v3 import parse_v3_vm_rp
                v3rows = [parse_v3_vm_rp(x, vm_lookup) for x in
                          client.v3_list("vm_recovery_point", length=250, label="Recovery points (per VM, v3)")]
                if v3rows or not rps:
                    inv["recovery_points"].extend(v3rows)
                    return
            except Exception as exc:  # noqa: BLE001
                record_error(inv, "recovery points (v3 per-VM fallback)", exc)
            # 2nd choice: fetch each recovery point individually (bounded)
            for r in client.iter_progress(missing[:PER_ENTITY_CALL_LIMIT], "Recovery point details"):
                try:
                    full = client.get(f"{DP}/recovery-points/{r.get('extId')}").get("data") or {}
                    r["vmRecoveryPoints"] = full.get("vmRecoveryPoints") or []
                except Exception as exc:  # noqa: BLE001
                    record_error(inv, f"recovery point {r.get('name')}", exc)
                    break
        for r in rps:
            vm_rps = [v for v in (r.get("vmRecoveryPoints") or []) if v] or [{}]
            for vrp in vm_rps:
                vm_uuid = vrp.get("vmExtId", "")
                row = new_snapshot(
                    uuid=r.get("extId", ""), name=r.get("name", ""), kind="Recovery point (EC)",
                    vm_uuid=vm_uuid, created=parse_time(r.get("creationTime")),
                    expires=parse_time(r.get("expirationTime")),
                    type=r.get("recoveryPointType", ""), status=r.get("status", ""),
                    location=g(r, "locationReferences.0.locationExtId", default="") or "",
                    snapshot_id=r.get("extId", ""), vms_in_snapshot=len(r.get("vmRecoveryPoints") or []) or None,
                )
                inv["recovery_points"].append(attach_vm(row, vm_lookup.get(vm_uuid)))
    _step(inv, "recovery points", recovery_points)

    return inv


def _ref(x) -> str:
    if isinstance(x, dict):
        return x.get("extId", "") or ""
    return x or ""


def _parse_vm(v: dict, lk: dict) -> dict:
    vm = new_vm()
    vm["uuid"] = v.get("extId", "")
    vm["name"] = v.get("name", "")
    vm["description"] = v.get("description", "") or ""
    vm["power_state"] = v.get("powerState", "")
    vm["cluster_uuid"] = _ref(v.get("cluster"))
    vm["cluster_name"] = lk["clusters"].get(vm["cluster_uuid"], {}).get("name", "")
    vm["host_uuid"] = _ref(v.get("host"))
    vm["host_name"] = lk["hosts"].get(vm["host_uuid"], {}).get("name", "")
    vm["sockets"] = to_int(v.get("numSockets"), 1)
    vm["cores_per_socket"] = to_int(v.get("numCoresPerSocket"), 1)
    vm["threads_per_core"] = to_int(v.get("numThreadsPerCore"), 1)
    vm["vcpus"] = vm["sockets"] * vm["cores_per_socket"] * vm["threads_per_core"]
    vm["memory_bytes"] = to_int(v.get("memorySizeBytes"), 0)
    vm["machine_type"] = v.get("machineType", "")
    boot = v.get("bootConfig") or {}
    btype = str(boot.get("$objectType", ""))
    if "Uefi" in btype:
        vm["boot_type"] = "SECURE_BOOT" if boot.get("isSecureBootEnabled") else "UEFI"
    elif "Legacy" in btype:
        vm["boot_type"] = "LEGACY"
    vm["vtpm"] = bool(g(v, "vtpmConfig.isVtpmEnabled", default=False))
    vm["cpu_passthrough"] = bool(v.get("isCpuPassthroughEnabled", False))
    vm["hard_pinning"] = bool(v.get("isVcpuHardPinningEnabled", False))
    vm["mem_overcommit"] = bool(v.get("isMemoryOvercommitEnabled", False))
    vm["vnuma_nodes"] = g(v, "vnumaConfig.numVnumaNodes")
    vm["is_agent_vm"] = bool(v.get("isAgentVm", False))
    vm["bios_uuid"] = v.get("biosUuid", "") or ""
    vm["created"] = parse_time(v.get("createTime"))
    vm["updated"] = parse_time(v.get("updateTime"))
    vm["protection_type"] = v.get("protectionType", "") or ""
    pol_id = g(v, "protectionPolicyState.policy.extId", default="")
    vm["protection_policy"] = lk["policies"].get(pol_id, {}).get("name", pol_id)
    vm["owner"] = g(v, "ownershipInfo.owner.name", default="") or ""

    for c in v.get("categories") or []:
        cat = lk["categories"].get(_ref(c))
        if cat:
            vm["categories"].setdefault(cat["key"], []).append(cat["value"])

    gt = v.get("guestTools") or {}
    vm["ngt"] = {
        "installed": bool(gt.get("isInstalled", bool(gt.get("version")))),
        "enabled": bool(gt.get("isEnabled", False)),
        "version": gt.get("version", "") or "",
        "available_version": gt.get("availableVersion", "") or "",
        "reachable": gt.get("isReachable"),
        "iso_mounted": bool(gt.get("isIsoInserted", False)),
        "guest_os": gt.get("guestOsVersion", "") or "",
        "capabilities": gt.get("capabilities") or [],
        "vss": gt.get("isVssSnapshotCapable"),
    }

    for d in v.get("disks") or []:
        bi = d.get("backingInfo") or {}
        obj = str(bi.get("$objectType", ""))
        ctr_id = _ref(bi.get("storageContainer"))
        img_id = g(bi, "dataSource.reference.imageExtId", default="")
        vm["disks"].append({
            "uuid": d.get("extId", ""),
            "bus": g(d, "diskAddress.busType", default=""),
            "index": g(d, "diskAddress.index"),
            "size_bytes": to_int(bi.get("diskSizeBytes"), 0),
            "container_uuid": ctr_id,
            "container_name": lk["containers"].get(ctr_id, {}).get("name", ""),
            "image_name": lk["images"].get(img_id, {}).get("name", "") if img_id else "",
            "vg_uuid": bi.get("volumeGroupExtId", "") if "VolumeGroup" in obj else "",
            "is_vg": "VolumeGroup" in obj,
        })

    for cd in v.get("cdRoms") or []:
        bi = cd.get("backingInfo") or {}
        img_id = g(bi, "dataSource.reference.imageExtId", default="")
        vm["cdroms"].append({
            "bus": g(cd, "diskAddress.busType", default="IDE"),
            "index": g(cd, "diskAddress.index"),
            "size_bytes": to_int(bi.get("diskSizeBytes"), 0),
            "image_name": lk["images"].get(img_id, {}).get("name", "") if img_id else "",
            "iso_type": cd.get("isoType", "") or "",
            "empty": not bi or not to_int(bi.get("diskSizeBytes"), 0),
        })

    for n in v.get("nics") or []:
        bi = n.get("nicBackingInfo") or n.get("backingInfo") or {}
        ni = n.get("nicNetworkInfo") or n.get("networkInfo") or {}
        sub_id = _ref(ni.get("subnet"))
        sub = lk["subnets"].get(sub_id, {})
        ips = []
        if g(ni, "ipv4Config.ipAddress.value"):
            ips.append(g(ni, "ipv4Config.ipAddress.value"))
        for sec in g(ni, "ipv4Config.secondaryIpAddressList", default=[]) or []:
            ips.append(ip_of(sec))
        for learned in g(ni, "ipv4Info.learnedIpAddresses", default=[]) or []:
            ip = ip_of(learned)
            if ip and ip not in ips:
                ips.append(ip)
        vm["nics"].append({
            "uuid": n.get("extId", ""),
            "mac": bi.get("macAddress", ""),
            "model": bi.get("model", ""),
            "connected": bi.get("isConnected", True),
            "nic_type": ni.get("nicType", ""),
            "vlan_mode": ni.get("vlanMode", ""),
            "subnet_uuid": sub_id,
            "subnet_name": sub.get("name", ""),
            "vlan": sub.get("vlan"),
            "vswitch": sub.get("vswitch", ""),
            "ips": ips,
            "requested_ip": g(ni, "ipv4Config.ipAddress.value", default=""),
        })

    for gp in v.get("gpus") or []:
        vm["gpus"].append({"mode": gp.get("mode", ""), "vendor": gp.get("vendor", ""),
                           "name": gp.get("name", ""), "device_id": gp.get("deviceId", "")})
    return vm
