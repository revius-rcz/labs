# Run PostgreSQL in an Ubuntu VM with Incus

This lab creates an Ubuntu 26.04 LTS virtual machine with a static IPv4 address, installs PostgreSQL 19, and creates a database named `lab`. Run the commands in Bash on your **Ubuntu host**. Commands starting with `incus exec` run the rest of the line inside the VM.

## 1. Check the initialized host

```bash
incus version
ls -l /dev/kvm
incus profile show default
incus remote list
```

Check that Incus reports a server version, `/dev/kvm` exists, and the current remote is `local`. Under `devices` in the default profile, look for a disk with `path: /` and a network device with `type: nic`. The examples assume the lab’s default profile has one VirtIO NIC named `eth0` on the managed `incusbr0` bridge. The bridge needs an IPv4 gateway. The guest needs working DNS and outbound access to the Ubuntu package mirrors and `apt.postgresql.org`. The VM will use 2 vCPUs, 2 GiB of RAM, and the profile's root disk.

If `/dev/kvm` is missing, check hardware virtualization on the host. If the host is itself a VM, enable nested virtualization in the outer hypervisor. If you installed the Ubuntu archive version of Incus and QEMU is missing, install the VM dependency with `sudo apt install qemu-system`. [Incus installation on Ubuntu](https://linuxcontainers.org/incus/docs/main/installing/)

## 2. Find the Ubuntu cloud image

```bash
incus image info images:ubuntu/26.04/cloud --vm
```

This queries the remote image catalog. Look for the Ubuntu Resolute (26.04) cloud image for your architecture. An empty local `incus image list` is expected on a new installation. Incus downloads and caches the image when you launch the first VM. The `/cloud` variant includes cloud-init, which reads your setup instructions on first boot. [Incus image catalog](https://images.linuxcontainers.org/) · [Incus cloud-init guide](https://linuxcontainers.org/incus/docs/main/cloud-init/)

If `images` was missing from the remote list in step 1, add it and repeat the lookup.

```bash
incus remote add images https://images.linuxcontainers.org --protocol=simplestreams
```

## 3. Choose the VM name and IPv4 address

Use the [provisioning file](postgres-vm.yaml) from this directory. If you already have the original `/opt/incus/postgres-vm.yaml` containing the CPU, RAM, and PostgreSQL cloud-init settings, you can reuse it. Run the following in the host directory containing that file.

```bash
incus network get incusbr0 ipv4.address
incus network list-leases incusbr0
incus network list-allocations
```

Choose a free host address from the subnet reported by the first command. Check it against the Incus listings and any manually assigned addresses. For example, on a bridge at `10.50.0.1/24` you could use `10.50.0.20` if it is free. Replace the example below with an address on **your** bridge. Choose an unused instance name.

```bash
VM=pg-lab-static
PG_IP=10.50.0.20

BRIDGE_CIDR=$(incus network get incusbr0 ipv4.address)
GATEWAY=${BRIDGE_CIDR%/*}
PREFIX=${BRIDGE_CIDR#*/}
DNS_IP=$GATEWAY
```

For that example, Bash splits `10.50.0.1/24` into gateway `10.50.0.1` and prefix length `24`. The managed bridge normally supplies DNS. Set `DNS_IP` to another reachable IPv4 resolver if your network uses one.

## 4. Launch directly with Incus

In the same Bash session, run this command. The newlines inside the double quotes are part of the cloud-init network YAML.

```bash
incus launch images:ubuntu/26.04/cloud "$VM" --vm \
  -d "eth0,ipv4.address=$PG_IP" \
  -c "cloud-init.network-config=version: 2
ethernets:
  enp5s0:
    dhcp4: false
    addresses: [$PG_IP/$PREFIX]
    routes:
      - to: default
        via: $GATEWAY
    nameservers:
      addresses: [$DNS_IP]" < postgres-vm.yaml
```

`-d` registers the chosen address on the profile’s `eth0` device. `-c` passes the static network configuration to Ubuntu before first boot. In this VM, Ubuntu sees the NIC as `enp5s0`. Change that key if your guest uses a different name. The guest applies the IP, route, and DNS directly, so it can start networking without a DHCP lease. The input file supplies the PostgreSQL setup shared by every VM. [Incus cloud-init networking](https://linuxcontainers.org/incus/docs/main/cloud-init/)

Once the guest agent is available, check that the address, route, and DNS work, then wait for provisioning:

```bash
incus exec "$VM" -- ip -br -4 addr
incus exec "$VM" -- ip -4 route
incus exec "$VM" -- getent ahostsv4 archive.ubuntu.com
incus exec "$VM" -- cloud-init status --wait
```

Expect the selected address on the guest NIC, a `default via` route through your bridge IP, and IPv4 results for the mirror. If the guest agent is still starting, retry the checks after a few seconds. Continue when cloud-init returns `status: done` with exit code zero.

## 5. Verify PostgreSQL and connect

```bash
incus exec "$VM" -- grep '^PRETTY_NAME=' /etc/os-release
incus exec "$VM" -- pg_lsclusters
incus exec "$VM" -- runuser -u postgres -- psql -X -d lab \
  -c 'SELECT current_database(), current_user, version();'
```

The OS name should show Ubuntu 26.04 LTS (possibly with a point release). The cluster list should show version `19`, cluster `main`, and status `online`. The query should return one row with database `lab`, user `postgres`, and the installed PostgreSQL 19.x version. This tests a database connection over the guest's Unix socket. The static address gives the VM a predictable network identity. PostgreSQL keeps its default local access settings. Ubuntu's local peer authentication lets the guest's `postgres` operating-system user connect as the matching database role. [Ubuntu PostgreSQL guide](https://ubuntu.com/server/docs/how-to/databases/install-postgresql/)

To enter an interactive SQL session from the host, run the following command. Type `\q` at the `lab=#` prompt to exit.

```bash
incus exec "$VM" -- runuser -u postgres -- psql -X -d lab
```

## 6. Repeat the build or resume an existing VM

In the same host shell, set another name and free IP. On the example subnet:

```bash
VM=pg-lab-02
PG_IP=10.50.0.21
```

Rerun the `incus launch` block in step 4, then repeat its status checks and the SQL query in step 5. The second VM starts with its own empty `lab` database. The Ubuntu release and PostgreSQL major version are fixed in the recipe. Image builds and package patch versions can advance between launches.

To pause and later resume the **original** lab with its data, run `incus stop pg-lab-static` and later `incus start pg-lab-static`. Cloud-init provisions each fresh instance once. To try an edited YAML file, launch a new instance with it.

## Remove an existing VM

Deleting the VM permanently removes its root disk, the PostgreSQL data stored on it, and its Incus snapshots. To remove the existing `pg-lab`, run on the host:

```bash
VM=pg-lab
incus stop "$VM"
incus delete "$VM"
```

If it is already stopped, run only the delete command. [Incus instance deletion](https://linuxcontainers.org/incus/docs/main/howto/instances_manage/#delete-an-instance)

## If provisioning fails

Use the name of the affected VM in `VM`. If it fails to boot, inspect the Incus log with `incus info "$VM" --show-log`. If it boots but the database check fails, inspect the guest.

```bash
incus exec "$VM" -- cloud-init status --long
incus exec "$VM" -- tail -n 80 /var/log/cloud-init-output.log
incus exec "$VM" -- ip route
incus exec "$VM" -- journalctl -u postgresql@19-main -b --no-pager
```

For package download errors, check the guest's default route and DNS resolution for the mirror named in the cloud-init log. After correcting the network or recipe, repeat the build with a fresh name so you can compare it with the failed instance.
