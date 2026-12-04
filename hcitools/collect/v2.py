# SPDX-FileCopyrightText: 2026 Nir (maliknir)
# SPDX-License-Identifier: Apache-2.0

"""Collector for a standalone Prism Element (v2.0 REST API, no Prism Central)."""

from __future__ import annotations

from ..client import PrismClient
from .common import attach_vm, new_snapshot, empty_inventory, is_system_container, g, new_vm, parse_time, ppm_to_pct, record_error, to_int

V1 = "/PrismGateway/services/rest/v1"
V2 = "/PrismGateway/services/rest/v2.0"


def probe(client: PrismClient) -> bool:
    client.get(f"{V2}/cluster/")
    return True


def _step(inv, name, fn):
    try:
        fn()
    except Exception as exc:  # noqa: BLE001
        record_error(inv, name, exc)


def collect(client: PrismClient) -> dict:
    inv = empty_inventory()
    inv["source"]["api"] = "v2 (Prism Element)"
    lk: dict[str, dict] = {"hosts": {}, "containers": {}, "networks": {}, "images": {}}
    cluster: dict = {}

    def get_cluster():
        c = client.get(f"{V2}/cluster/")
        cluster.update({
            "uuid": c.get("uuid", ""), "name": c.get("name", ""), "version": c.get("version", ""),
            "full_version": c.get("full_version", ""),
            "hypervisors": ", ".join(c.get("hypervisor_types") or []),
            "num_nodes": c.get("num_nodes"), "rf": c.get("cluster_redundancy_state", {}).get(
                "current_redundancy_factor") if isinstance(c.get("cluster_redundancy_state"), dict) else None,
            "ft_current": g(c, "fault_tolerance_domain_type", default=None),
            "ft_desired": None, "domain_awareness": c.get("fault_tolerance_domain_type", ""),
            "timezone": c.get("timezone", ""), "is_lts": c.get("is_lts"), "arch": c.get("cluster_arch", ""),
            "external_ip": c.get("cluster_external_ipaddress", ""),
            "dns": c.get("name_servers") or [], "ntp": c.get("ntp_servers") or [],
            "vm_count": None, "operation_mode": c.get("operation_mode", ""),
            "storage_capacity_bytes": to_int(g(c, "usage_stats.storage.capacity_bytes")),
            "storage_used_bytes": to_int(g(c, "usage_stats.storage.usage_bytes")),
            "cpu_usage_pct": ppm_to_pct(g(c, "stats.hypervisor_cpu_usage_ppm")),
            "mem_usage_pct": ppm_to_pct(g(c, "stats.hypervisor_memory_usage_ppm")),
        })
        inv["clusters"].append(cluster)
        inv["source"]["pc_name"] = cluster["name"]
        inv["source"]["pc_uuid"] = cluster["uuid"]
        inv["source"]["pc_version"] = cluster["version"]
    _step(inv, "cluster", get_cluster)

    def hosts():
        for h in client.v2_list("/hosts/", label="Hosts"):
            host = {
                "uuid": h.get("uuid", ""), "name": h.get("name", ""),
                "cluster_uuid": cluster.get("uuid", ""), "cluster_name": cluster.get("name", ""),
                "host_type": "HYPER_CONVERGED" if not h.get("is_compute_only") else "COMPUTE_ONLY",
                "hypervisor_ip": h.get("hypervisor_address", ""), "cvm_ip": h.get("service_vmexternal_ip", ""),
                "ipmi_ip": h.get("ipmi_address", ""), "hypervisor_version": h.get("hypervisor_full_name", ""),
                "hypervisor_type": h.get("hypervisor_type", ""), "hypervisor_state": h.get("state", ""),
                "num_vms": h.get("num_vms"), "block_model": h.get("block_model_name", ""),
                "block_serial": h.get("block_serial", ""), "node_serial": h.get("serial", ""),
                "cpu_model": h.get("cpu_model", ""), "sockets": to_int(h.get("num_cpu_sockets"), 0),
                "cores": to_int(h.get("num_cpu_cores"), 0), "threads": to_int(h.get("num_cpu_threads"), 0),
                "cpu_hz": to_int(h.get("cpu_frequency_in_hz"), 0), "cpu_capacity_hz": to_int(h.get("cpu_capacity_in_hz"), 0),
                "memory_bytes": to_int(h.get("memory_capacity_in_bytes"), 0),
                "maintenance": "MAINTENANCE" if h.get("host_maintenance_mode_reached") else "",
                "node_status": h.get("state", ""), "degraded": h.get("is_degraded"), "secure_booted": h.get("is_secure_booted"),
                "boot_time": parse_time(h.get("boot_time_in_usecs")), "bios_version": h.get("bios_version", ""),
                "bmc_version": h.get("bmc_version", ""),
                "gpus": [x.get("name", "") for x in (h.get("host_gpus") or []) if isinstance(x, dict)],
                "cpu_usage_pct": ppm_to_pct(g(h, "stats.hypervisor_cpu_usage_ppm")),
                "mem_usage_pct": ppm_to_pct(g(h, "stats.hypervisor_memory_usage_ppm")),
            }
            inv["hosts"].append(host)
            lk["hosts"][host["uuid"]] = host
            try:
                for n in client.get(f"{V2}/hosts/{host['uuid']}/host_nics") or []:
                    inv["host_nics"].append({
                        "host_uuid": host["uuid"], "host_name": host["name"], "cluster_name": host["cluster_name"],
                        "uuid": n.get("uuid", n.get("name", "")), "name": n.get("name", ""),
                        "mac": n.get("mac_address", ""), "speed_kbps": to_int(n.get("link_speed_in_kbps")),
                        "status": "UP" if n.get("link_detected") else "DOWN", "ip": "",
                        "driver": n.get("driver_version", ""), "firmware": n.get("firmware_version", ""),
                        "switch_id": "", "switch_port": "", "vswitch": "",
                    })
            except Exception as exc:  # noqa: BLE001
                record_error(inv, f"host NICs {host['name']}", exc)
    _step(inv, "hosts", hosts)

    def containers():
        for s in client.v2_list("/storage_containers/", label="Storage containers"):
            us = s.get("usage_stats") or {}
            ctr = {
                "uuid": s.get("storage_container_uuid", ""), "name": s.get("name", ""),
                "cluster_uuid": cluster.get("uuid", ""), "cluster_name": cluster.get("name", ""),
                "rf": s.get("replication_factor"), "compression": s.get("compression_enabled"),
                "compression_delay": s.get("compression_delay_in_secs"),
                "dedup_cache": s.get("finger_print_on_write", ""), "dedup_disk": s.get("on_disk_dedup", ""),
                "ec": s.get("erasure_code", ""), "encrypted": s.get("enable_software_encryption"),
                "internal": is_system_container(s.get("name", "")), "max_capacity": to_int(s.get("max_capacity")),
                "reserved": to_int(s.get("total_explicit_reserved_capacity")),
                "advertised": to_int(s.get("advertised_capacity")),
                "capacity_bytes": to_int(us.get("storage.user_capacity_bytes") or us.get("storage.capacity_bytes")),
                "used_bytes": to_int(us.get("storage.user_usage_bytes") or us.get("storage.usage_bytes")),
                "free_bytes": to_int(us.get("storage.user_free_bytes") or us.get("storage.free_bytes")),
            }
            inv["containers"].append(ctr)
            lk["containers"][ctr["uuid"]] = ctr
    _step(inv, "storage containers", containers)

    def networks():
        for n in client.v2_list("/networks/", label="Networks"):
            ipc = n.get("ip_config") or {}
            sn = {
                "uuid": n.get("uuid", ""), "name": n.get("name", ""), "type": "VLAN", "vlan": n.get("vlan_id"),
                "cluster_uuid": cluster.get("uuid", ""), "cluster_name": cluster.get("name", ""),
                "vswitch": n.get("vswitch_name", ""), "vpc": "",
                "cidr": f"{ipc['network_address']}/{ipc.get('prefix_length', '')}" if ipc.get("network_address") else "",
                "gateway": ipc.get("default_gateway", ""), "ipam": bool(ipc.get("network_address")),
                "pools": ", ".join(p.get("range", "") for p in (ipc.get("pool") or [])),
                "dhcp_server": ipc.get("dhcp_server_address", ""), "external": None, "nat": None,
                "advanced": False,  # Prism Element networks are always basic VLAN networks
            }
            inv["subnets"].append(sn)
            lk["networks"][sn["uuid"]] = sn
    _step(inv, "networks", networks)

    def images():
        for i in client.v2_list("/images/", label="Images"):
            img = {
                "uuid": i.get("uuid", ""), "name": i.get("name", ""), "type": i.get("image_type", ""),
                "size_bytes": to_int(i.get("vm_disk_size")), "description": i.get("annotation", "") or "",
                "created": parse_time(i.get("created_time_in_usecs")),
                "updated": parse_time(i.get("updated_time_in_usecs")), "source": "",
                "clusters": [cluster.get("name", "")], "vmdisk_uuid": i.get("vm_disk_id", ""),
            }
            inv["images"].append(img)
            lk["images"][img["vmdisk_uuid"]] = img
    _step(inv, "images", images)

    def vms():
        params = {"include_vm_disk_config": "true", "include_vm_nic_config": "true"}
        for v in client.v2_list("/vms/", params=params, label="VMs"):
            inv["vms"].append(_parse_vm(v, cluster, lk))
    _step(inv, "VMs", vms)

    def vm_stats():
        stats = {}
        for v in client.get(f"{V1}/vms/").get("entities") or []:
            stats[v.get("uuid")] = v
        for vm in inv["vms"]:
            s = stats.get(vm["uuid"])
            if not s:
                continue
            st = s.get("stats") or {}
            vm["stats"] = {
                "cpu_pct": ppm_to_pct(st.get("hypervisor_cpu_usage_ppm")),
                "mem_pct": ppm_to_pct(st.get("memory_usage_ppm") or st.get("guest.memory_usage_ppm")),
                "used_bytes": to_int(st.get("controller_user_bytes")),
                "iops": to_int(st.get("controller_num_iops")),
                "bw_kbps": to_int(st.get("controller_io_bandwidth_kBps")),
                "latency_us": to_int(st.get("controller_avg_io_latency_usecs")),
            }
            ngt = s.get("nutanixGuestTools") or {}
            if ngt:
                vm["ngt"].update({
                    "installed": bool(ngt.get("installedVersion")), "enabled": bool(ngt.get("enabled")),
                    "version": ngt.get("installedVersion", "") or "",
                    "available_version": ngt.get("availableVersion", "") or "",
                    "reachable": ngt.get("communicationLinkActive"),
                    "iso_mounted": ngt.get("toolsMounted", False),
                    "guest_os": ngt.get("guestOsVersion", "") or "",
                    "capabilities": ngt.get("applications") and list(ngt["applications"].keys()) or [],
                })
            if not vm["ngt"]["guest_os"]:
                vm["ngt"]["guest_os"] = s.get("guestOperatingSystem", "") or ""
    _step(inv, "VM stats (v1)", vm_stats)

    def volume_groups():
        vm_names = {vm["uuid"]: vm["name"] for vm in inv["vms"]}
        for v in client.v2_list("/volume_groups/", label="Volume groups"):
            disks = v.get("disk_list") or []
            inv["volume_groups"].append({
                "uuid": v.get("uuid", ""), "name": v.get("name", ""), "description": v.get("description", "") or "",
                "cluster_name": cluster.get("name", ""), "sharing": "SHARED" if v.get("is_shared") else "NOT_SHARED",
                "target": v.get("iscsi_target", ""), "usage_type": "", "hidden": False,
                "disk_count": len(disks), "size_bytes": sum(to_int(d.get("vmdisk_size_bytes"), 0) for d in disks),
                "attachments": [vm_names.get(a.get("vm_uuid"), a.get("iscsi_initiator_name", ""))
                                for a in (v.get("attachment_list") or [])],
            })
    _step(inv, "volume groups", volume_groups)

    def snapshots():
        vm_lookup = {vm["uuid"]: vm for vm in inv["vms"]}
        for s in client.v2_list("/snapshots/", label="VM snapshots"):
            vm_uuid = s.get("vm_uuid", "")
            row = new_snapshot(
                uuid=s.get("uuid", ""), name=s.get("snapshot_name", ""), kind="VM snapshot",
                vm_uuid=vm_uuid, cluster_name=cluster.get("name", ""), created=parse_time(s.get("created_time")),
                type="CRASH_CONSISTENT", status="COMPLETE", location="local", snapshot_id=s.get("uuid", ""),
                vms_in_snapshot=1,
            )
            inv["recovery_points"].append(attach_vm(row, vm_lookup.get(vm_uuid)))

    def pe_data():
        from .pe import collect_cluster
        vm_by_uuid = {vm["uuid"].lower(): vm for vm in inv["vms"]}
        vm_by_name = {(vm["cluster_name"], vm["name"]): vm for vm in inv["vms"]}
        collect_cluster(lambda path, params=None: client.get(f"{V2}{path}", params=params),
                        cluster, inv, vm_by_uuid, vm_by_name)
    _step(inv, "snapshots", snapshots)
    _step(inv, "protection domains", pe_data)
    return inv


def _parse_vm(v: dict, cluster: dict, lk: dict) -> dict:
    vm = new_vm()
    vm["uuid"] = v.get("uuid", "")
    vm["name"] = v.get("name", "")
    vm["description"] = v.get("description", "") or ""
    ps = (v.get("power_state") or "").lower()
    vm["power_state"] = "ON" if ps == "on" else ("OFF" if ps == "off" else ps.upper())
    vm["cluster_uuid"] = cluster.get("uuid", "")
    vm["cluster_name"] = cluster.get("name", "")
    vm["host_uuid"] = v.get("host_uuid", "") or ""
    vm["host_name"] = lk["hosts"].get(vm["host_uuid"], {}).get("name", "")
    vm["sockets"] = to_int(v.get("num_vcpus"), 1)
    vm["cores_per_socket"] = to_int(v.get("num_cores_per_vcpu"), 1)
    vm["threads_per_core"] = to_int(v.get("num_threads_per_core"), 1) or 1
    vm["vcpus"] = vm["sockets"] * vm["cores_per_socket"] * vm["threads_per_core"]
    vm["memory_bytes"] = (to_int(v.get("memory_mb"), 0) or 0) * 1024 * 1024
    vm["machine_type"] = v.get("machine_type", "")
    boot = v.get("boot") or {}
    vm["boot_type"] = "SECURE_BOOT" if boot.get("secure_boot") else ("UEFI" if boot.get("uefi_boot") else "LEGACY")
    vm["vtpm"] = bool(g(v, "vtpm_config.is_enabled", default=False))
    vm["mem_overcommit"] = bool(v.get("memory_overcommit", False))
    vm["cpu_passthrough"] = bool(g(v, "vm_features.CPU_PASSTHROUGH", default=False))
    vm["hard_pinning"] = bool(g(v, "vm_features.VCPU_HARD_PIN", default=False))
    vm["is_agent_vm"] = bool(g(v, "vm_features.AGENT_VM", default=False))

    for d in v.get("vm_disk_info") or []:
        addr = d.get("disk_address") or {}
        size = to_int(d.get("size"), 0)
        src = g(d, "source_disk_address.vmdisk_uuid", default="")
        img_name = lk["images"].get(src, {}).get("name", "")
        if d.get("is_cdrom"):
            vm["cdroms"].append({"bus": (addr.get("device_bus") or "ide").upper(), "index": addr.get("device_index"),
                                 "size_bytes": size, "image_name": img_name, "iso_type": "",
                                 "empty": bool(d.get("is_empty")) or not size})
            continue
        ctr = d.get("storage_container_uuid", "")
        vm["disks"].append({
            "uuid": addr.get("vmdisk_uuid", ""), "bus": (addr.get("device_bus") or "").upper(),
            "index": addr.get("device_index"), "size_bytes": size, "container_uuid": ctr,
            "container_name": lk["containers"].get(ctr, {}).get("name", ""), "image_name": img_name,
            "vg_uuid": addr.get("volume_group_uuid", "") or "", "is_vg": bool(addr.get("volume_group_uuid")),
            "ndfs_path": addr.get("ndfs_filepath", "") or "",
        })

    for n in v.get("vm_nics") or []:
        net = lk["networks"].get(n.get("network_uuid", ""), {})
        ips = [ip for ip in [n.get("ip_address")] + (n.get("ip_addresses") or []) if ip]
        vm["nics"].append({
            "uuid": n.get("nic_uuid", ""), "mac": n.get("mac_address", ""), "model": n.get("model", "") or "VIRTIO",
            "connected": n.get("is_connected", True), "nic_type": "NORMAL_NIC",
            "vlan_mode": n.get("vlan_mode", ""), "subnet_uuid": n.get("network_uuid", ""),
            "subnet_name": net.get("name", ""), "vlan": net.get("vlan"), "vswitch": net.get("vswitch", ""),
            "ips": list(dict.fromkeys(ips)), "requested_ip": n.get("requested_ip_address", "") or "",
        })

    for gp in v.get("gpus_assigned") or []:
        vm["gpus"].append({"mode": gp.get("mode", ""), "vendor": gp.get("vendor", ""),
                           "name": gp.get("name", ""), "device_id": gp.get("device_id", "")})
    return vm
