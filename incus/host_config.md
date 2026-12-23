# Prepare an Ubuntu host for the Incus lab

Run these commands in Bash on the **Ubuntu host**. This guide sets up Incus, a storage pool, and an IPv4 bridge for the [PostgreSQL VM](postgresql.md). All VMs on the bridge share the same UFW rules. **If your Incus lab is already running, start at step 3.**

| Working lab setting | Value |
| --- | --- |
| Bridge and gateway | `incusbr0` at `10.21.118.1/24` |
| Source range for firewall rules | `10.21.118.0/24` |
| Example static guest | `10.21.118.100` |
| Host interface used to reach the internet | `wlo1` on this host. Step 3 detects yours. |

## 1. Install Incus and VM support

On Ubuntu 26.04 LTS, install the Ubuntu archive packages and check that the host exposes KVM:

```bash
sudo apt update
sudo apt install incus qemu-system ufw
ls -l /dev/kvm
```

If `/dev/kvm` is missing, check hardware virtualization in the host firmware. If Ubuntu is itself a VM, the outer hypervisor must expose nested virtualization. [Incus installation on Ubuntu](https://linuxcontainers.org/incus/docs/main/installing/)

To manage Incus as your regular login user, run:

```bash
sudo usermod -aG incus-admin "$USER"
```

Log out and back in. Run `incus version` and check for both a client version and a server version. Membership in `incus-admin` gives the user root-equivalent control of the host through Incus.

## 2. Initialize a new host once

Run `ip -4 route` and check that `10.21.118.0/24` is free on your LAN and VPN. If it overlaps, choose a different private subnet and change both the bridge address and the DHCP range below. On an existing installation, inspect `incus network show incusbr0`, `incus storage list`, and `incus profile show default` before proceeding to step 3.

On a fresh installation, this preseed creates a directory-backed pool, enables IPv4 forwarding and NAT on the bridge, and gives new instances a root disk and NIC through the default profile. Dynamic leases use `.150` through `.249`, leaving addresses such as `.100` available for static guests.

```bash
sudo install -d /opt/incus/storage-pools
incus admin init --preseed <<'YAML'
config: {}
storage_pools:
  - name: default
    driver: dir
    config:
      source: /opt/incus/storage-pools/default
networks:
  - name: incusbr0
    type: bridge
    config:
      ipv4.address: 10.21.118.1/24
      ipv4.routing: "true"
      ipv4.nat: "true"
      ipv4.dhcp: "true"
      ipv4.dhcp.ranges: 10.21.118.150-10.21.118.249
      ipv6.address: none
profiles:
  - name: default
    devices:
      root:
        type: disk
        path: /
        pool: default
      eth0:
        type: nic
        name: eth0
        network: incusbr0
YAML
```

Check the result with `incus storage list`, `incus network show incusbr0`, and `incus profile show default`. The bridge supplies DNS at its own IPv4 address. [Incus initialization](https://linuxcontainers.org/incus/docs/main/howto/initialize/) · [Managed bridge settings](https://linuxcontainers.org/incus/docs/main/reference/network_bridge/)

## 3. Identify the lab subnet and uplink

Run these commands in the same shell you will use for step 4:

```bash
BRIDGE=incusbr0
BRIDGE_CIDR=$(incus network get "$BRIDGE" ipv4.address)
GATEWAY=${BRIDGE_CIDR%/*}
LAB_NET=$(ip -4 route show dev "$BRIDGE" proto kernel scope link | awk '$1 ~ /\// {print $1; exit}')
UPLINK=$(ip -4 route get 1.1.1.1 | awk '{for (i=1; i<NF; i++) if ($i=="dev") {print $(i+1); exit}}')
printf 'Bridge=%s  Gateway=%s  Lab subnet=%s  Uplink=%s\n' "$BRIDGE" "$GATEWAY" "$LAB_NET" "$UPLINK"
```

For the working lab, expect `incusbr0`, `10.21.118.1`, `10.21.118.0/24`, and `wlo1`. Verify all four values before adding rules. If the uplink changes when you connect a VPN or switch to Ethernet, review the interface used by the forwarding rules.

## 4. Allow lab DNS and package downloads through UFW

**DNS ends at the host.** Permit every guest on the lab subnet to query the bridge gateway over UDP and TCP port 53:

```bash
sudo ufw allow in on "$BRIDGE" from "$LAB_NET" to "$GATEWAY" port 53 proto udp
sudo ufw allow in on "$BRIDGE" from "$LAB_NET" to "$GATEWAY" port 53 proto tcp
```

**Package downloads pass through the host.** Allow the subnet’s HTTP and HTTPS connections from the bridge to the uplink. These are the forwarding rules that let APT reach the Ubuntu mirrors and the PostgreSQL repository:

```bash
sudo ufw route allow in on "$BRIDGE" out on "$UPLINK" from "$LAB_NET" to any port 80 proto tcp
sudo ufw route allow in on "$BRIDGE" out on "$UPLINK" from "$LAB_NET" to any port 443 proto tcp
```

**For guests using DHCP**, allow DHCP requests to the host on the bridge. A new guest can send its first request from `0.0.0.0` to the broadcast address before it has a lease, so this rule uses the bridge and DHCP client/server ports to set its scope:

```bash
sudo ufw allow in on "$BRIDGE" from 0.0.0.0/0 port 68 to 0.0.0.0/0 port 67 proto udp
```

If your guests synchronize their clocks with external NTP servers, also allow outbound NTP from the lab subnet:

```bash
sudo ufw route allow in on "$BRIDGE" out on "$UPLINK" from "$LAB_NET" to any port 123 proto udp
```

Check `sudo ufw status verbose`. Rules take effect as you add them when UFW is active. On a fresh host with inactive UFW, preserve any required host access first. For example, if you administer it over SSH, allow your actual SSH port from your management network before running `sudo ufw enable`. Then run `sudo ufw status numbered` and look for the subnet-wide DNS and forwarding rules. [Incus firewall guidance](https://linuxcontainers.org/incus/docs/main/howto/network_bridge_firewalld/) · [UFW rule syntax](https://manpages.ubuntu.com/manpages/noble/en/man8/ufw.8.html)

## 5. Verify from a guest

Create a VM using the [PostgreSQL guide](postgresql.md), or use an existing running Ubuntu VM. Set its name on the host. After first-boot provisioning finishes, run:

```bash
VM=pg-lab
incus exec "$VM" -- ip -4 route
incus exec "$VM" -- getent ahostsv4 security.ubuntu.com
incus exec "$VM" -- apt-get -o Acquire::ForceIPv4=true -o APT::Update::Error-Mode=any update
```

Expect a default route via the bridge gateway, one or more IPv4 results for the mirror, and a successful APT index refresh. Ping alone tests ICMP. The APT command tests the TCP traffic the lab actually needs.

If a check fails, run `sudo journalctl -k -g 'UFW BLOCK' --since '10 minutes ago'` on the host. A block with `IN=incusbr0`, an empty `OUT=`, and `DPT=53` points to the host DNS rules. A block with `IN=incusbr0`, `OUT=wlo1` (or your uplink), and `DPT=80` or `443` points to the forwarding rules.
