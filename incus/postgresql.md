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

## 3. Get the template and choose an address

Use the repository’s [YAML template](postgres-vm.yaml.in) and [Python launcher](launch-pg-vm.py) together. In a checkout, run the examples from the `incus/` directory. If you have been working in `/opt/incus`, download both files there:

```bash
cd /opt/incus
base=https://raw.githubusercontent.com/revius-rcz/labs/main/incus
curl -fSLO "$base/postgres-vm.yaml.in"
curl -fSLO "$base/launch-pg-vm.py"
```

Find the bridge’s actual gateway and the addresses already in use:

```bash
incus network get incusbr0 ipv4.address
incus network get incusbr0 ipv4.dhcp.ranges
incus network list-leases incusbr0
incus network list-allocations
```

For example, if the first command returns `10.50.0.1/24`, the gateway is `10.50.0.1` and you could choose `10.50.0.20` **if it is free**. Use an address in your own bridge subnet. Account for manually assigned addresses as well as Incus allocations. If you manage a separate dynamic DHCP pool, choose from your static range.

## 4. Launch with a static IPv4 address

Choose a **new name** so the original `pg-lab` remains available for diagnosis. Replace the example address with the one you selected above.

```bash
VM=pg-lab-static
PG_IP=10.50.0.20
python3 launch-pg-vm.py "$VM" "$PG_IP"
```

The two arguments are the VM name and its IPv4 address. The launcher reads the gateway and prefix from `incusbr0`, checks for an existing lease, renders the YAML, and passes it to Incus before first boot. The template registers the address on the Incus NIC and configures the same address, default route, and DNS server inside Ubuntu. The guest uses the address directly, even if it never receives a DHCP offer. Its single VirtIO NIC is matched by driver, so the configuration applies to `enp5s0`. [Incus cloud-init networking](https://linuxcontainers.org/incus/docs/main/cloud-init/)

By default, the guest uses the bridge gateway for DNS. To use a different reachable resolver, add `--dns <resolver-ip>` to the launch command. A static IP still needs a working route to the package mirrors and a resolver that answers queries. Ubuntu installs PostgreSQL 19 from the PostgreSQL project’s APT repository. [PostgreSQL packages for Ubuntu](https://www.postgresql.org/download/linux/ubuntu/)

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

To provision a second VM, reuse the same files with another name and another free address from your subnet. Continuing the example above:

```bash
VM=pg-lab-02
PG_IP=10.50.0.21
python3 launch-pg-vm.py "$VM" "$PG_IP"
```

Repeat the status check in step 4 and the SQL query in step 5. The second VM starts with its own empty `lab` database. The Ubuntu release and PostgreSQL major version are fixed in the recipe. Image builds and package patch versions can advance between launches.

To pause and later resume the **original** lab with its data, run `incus stop pg-lab-static` and later `incus start pg-lab-static`. Cloud-init provisions each fresh instance once. To try an edited YAML file, launch a new instance with it.

## If provisioning fails

Use the name of the affected VM in `VM`. If it fails to boot, inspect the Incus log with `incus info "$VM" --show-log`. If it boots but the database check fails, inspect the guest.

```bash
incus exec "$VM" -- cloud-init status --long
incus exec "$VM" -- tail -n 80 /var/log/cloud-init-output.log
incus exec "$VM" -- ip route
incus exec "$VM" -- journalctl -u postgresql@19-main -b --no-pager
```

For package download errors, check the guest's default route and DNS resolution for the mirror named in the cloud-init log. After correcting the network or recipe, repeat the build with a fresh name so you can compare it with the failed instance.
