# Run PostgreSQL in an Ubuntu VM with Incus

This lab creates an Ubuntu 26.04 LTS virtual machine named `pg-lab`, installs PostgreSQL 19, and creates a database named `lab`. Run the commands in Bash on your **Ubuntu host**. Commands starting with `incus exec` run the rest of the line inside the VM.

## 1. Check the initialized host

```bash
incus version
ls -l /dev/kvm
incus profile show default
incus remote list
```

Check that Incus reports a server version, `/dev/kvm` exists, and the current remote is `local`. Under `devices` in the default profile, look for a disk with `path: /` and a network device with `type: nic`. The guest needs DHCP, DNS, and outbound access to the Ubuntu package mirrors and `apt.postgresql.org`. The VM will use 2 vCPUs, 2 GiB of RAM, and the profile's root disk.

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

## 3. Save the provisioning file

In a working directory on the host, run the following block once to create `postgres-vm.yaml`. Keep this file for future builds. Incus reads the CPU and memory settings. Ubuntu 26.04 ships PostgreSQL 18. To install 19, cloud-init uses Ubuntu’s `postgresql-common` helper to enable the PostgreSQL project’s signed APT repository. It installs the latest available `postgresql-19` package, starts the cluster, and creates `lab`. [PostgreSQL APT repository for Ubuntu](https://www.postgresql.org/download/linux/ubuntu/)

```bash
cat > postgres-vm.yaml <<'YAML'
config:
  limits.cpu: "2"
  limits.memory: 2GiB
  cloud-init.user-data: |
    #cloud-config
    package_update: true
    packages:
      - ca-certificates
      - postgresql-common
    runcmd:
      - |
        set -eu
        export DEBIAN_FRONTEND=noninteractive
        /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh -y
        apt-get install -y postgresql-19
        systemctl enable --now postgresql.service
        systemctl start postgresql@19-main.service
        runuser -u postgres -- createdb lab
YAML
```

## 4. Launch the VM and wait for provisioning

From the directory containing `postgres-vm.yaml`, choose an unused instance name and launch it.

```bash
VM=pg-lab
incus launch images:ubuntu/26.04/cloud "$VM" --vm < postgres-vm.yaml
incus list "$VM"
```

Look for `VIRTUAL-MACHINE` in the type column. A `RUNNING` VM can still be installing packages. Wait for cloud-init before connecting to PostgreSQL.

```bash
incus exec "$VM" -- cloud-init status --wait
```

If Incus reports that the guest agent is unavailable or the connection closes during the first boot, wait a few seconds and repeat the **status command**. The agent can restart the VM once while applying its configuration. Continue when cloud-init returns `status: done` with exit code zero.

## 5. Verify PostgreSQL and connect

```bash
incus exec "$VM" -- grep '^PRETTY_NAME=' /etc/os-release
incus exec "$VM" -- pg_lsclusters
incus exec "$VM" -- runuser -u postgres -- psql -X -d lab \
  -c 'SELECT current_database(), current_user, version();'
```

The OS name should show Ubuntu 26.04 LTS (possibly with a point release). The cluster list should show version `19`, cluster `main`, and status `online`. The query should return one row with database `lab`, user `postgres`, and the installed PostgreSQL 19.x version. This tests a real database connection over the guest's Unix socket. Ubuntu's local peer authentication lets the guest's `postgres` operating-system user connect as the matching database role. [Ubuntu PostgreSQL guide](https://ubuntu.com/server/docs/how-to/databases/install-postgresql/)

To enter an interactive SQL session from the host, run the following command. Type `\q` at the `lab=#` prompt to exit.

```bash
incus exec "$VM" -- runuser -u postgres -- psql -X -d lab
```

## 6. Repeat the build or resume an existing VM

To provision a second, independent database VM, use the same file and a fresh name.

```bash
VM=pg-lab-02
incus launch images:ubuntu/26.04/cloud "$VM" --vm < postgres-vm.yaml
```

Repeat the status check in step 4 and the SQL query in step 5. The second VM starts with its own empty `lab` database. The Ubuntu release and PostgreSQL major version are fixed in the recipe. Image builds and package patch versions can advance between launches.

To pause and later resume the **original** lab with its data, run `incus stop pg-lab` and later `incus start pg-lab`. Cloud-init provisions each fresh instance once. To try an edited YAML file, launch a new instance with it.

## If provisioning fails

Use the name of the affected VM in `VM`. If it fails to boot, inspect the Incus log with `incus info "$VM" --show-log`. If it boots but the database check fails, inspect the guest.

```bash
incus exec "$VM" -- cloud-init status --long
incus exec "$VM" -- tail -n 80 /var/log/cloud-init-output.log
incus exec "$VM" -- ip route
incus exec "$VM" -- journalctl -u postgresql@19-main -b --no-pager
```

For package download errors, check the guest's default route and DNS resolution for the mirror named in the cloud-init log. After correcting the network or recipe, repeat the build with a fresh name so you can compare it with the failed instance.
