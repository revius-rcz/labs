# Incus cheat sheet

Run `incus` commands on your Ubuntu **host**. The examples use `pg-lab`, the VM from the [PostgreSQL provisioning guide](postgresql.md). Substitute your instance name if it differs.

## Enter the VM

| From | Action | Command |
| --- | --- | --- |
| Host | Find your VM and check whether it is running | `incus list` |
| Host | Start a stopped VM | `incus start pg-lab` |
| Host | Open an interactive root shell inside the VM | `incus exec pg-lab -- bash -l` |
| VM shell | Check which machine and user you are working as | `hostname` and `whoami` |
| VM shell | Return to your host and leave the VM running | `exit` |

For a single command, run `incus exec pg-lab -- hostname` on the host. Everything after `--` runs inside the VM, and you get your host prompt back when the command finishes.

**For the PostgreSQL lab**, run `runuser -u postgres -- psql -d lab` from the VM’s root shell. This opens the SQL client as the guest’s Linux user `postgres`. At the `lab=#` prompt, type `\q` to return to the VM shell, then `exit` to return to the host.

## Everyday host commands

| Task | Command |
| --- | --- |
| See instance names, state, IP addresses, and type | `incus list` |
| Inspect one VM and its snapshots | `incus info pg-lab` |
| Shut down the VM cleanly | `incus stop pg-lab` |
| Reboot the VM | `incus restart pg-lab` |
| See the VM’s effective settings, including inherited devices | `incus config show pg-lab --expanded` |
| Inspect the default profile’s disk and network settings | `incus profile show default` |
| List networks or storage pools | `incus network list` or `incus storage list` |
| List locally cached images | `incus image list` |
| Look up the Ubuntu 26.04 cloud VM image on the remote | `incus image info images:ubuntu/26.04/cloud --vm` |
| Show recent Incus logs for a VM that fails to start | `incus info pg-lab --show-log` |
| Read the VM’s serial console output, even before the guest agent is ready | `incus console pg-lab --show-log` |
| Check syntax and options for a command | `incus exec --help` or `incus snapshot --help` |

## Copy files between host and VM

The VM side of a transfer is written as `instance/path`. For example, `pg-lab/tmp/notes.txt` means `/tmp/notes.txt` inside `pg-lab`.

| Direction | Example |
| --- | --- |
| Host → VM. Copy an existing local file into the guest | `incus file push ./notes.txt pg-lab/tmp/notes.txt` |
| VM → host. Save the provisioning log in the current directory | `incus file pull pg-lab/var/log/cloud-init-output.log .` |

## Take a snapshot before a lab change

For a consistent snapshot of this database VM, shut it down cleanly, snapshot it, then start it again.

```bash
incus stop pg-lab
incus snapshot create pg-lab before-change
incus start pg-lab
```

List snapshots with `incus snapshot list pg-lab`. To **discard subsequent changes**, including database writes on the VM’s root disk, stop the VM, run `incus snapshot restore pg-lab before-change`, then start it again.

## Read the provisioning YAML

This is `postgres-vm.yaml` from the [PostgreSQL guide](postgresql.md). The outer YAML configures the VM. The indented text beginning with `#cloud-config` configures Ubuntu inside it.

```yaml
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
```

| Setting | Who reads it | What it does |
| --- | --- | --- |
| `config` | Incus | Holds instance settings. In this lab the default profile supplies the root disk and network interface. |
| `limits.cpu`, `limits.memory` | Incus | Give the VM 2 virtual CPUs and 2 GiB of RAM. The quotes around `"2"` keep the Incus setting a string. |
| `cloud-init.user-data: \|` | Incus | Passes the indented lines to the guest as one string. The YAML pipe preserves line breaks. |
| `#cloud-config` | cloud-init | Identifies the guest instructions as cloud-config. Keep it as the first line of the embedded text. |
| `package_update: true`, `packages` | cloud-init | Refresh the APT index and install the listed prerequisites. `ca-certificates` supplies trusted CAs for HTTPS. `postgresql-common` supplies the repository setup helper. |
| `runcmd` | cloud-init | Runs the indented shell script as root during first-boot provisioning. The inner pipe keeps the commands together in one shell. |

The script uses `set -eu` to stop on a failed command or an unset variable. It selects a noninteractive package frontend, enables the PostgreSQL project’s APT repository, and installs the latest available PostgreSQL 19.x package.

The two `systemctl` commands refer to related units. `postgresql.service` is the parent. Enabling it with `--now` also starts clusters configured for automatic startup. `postgresql@19-main.service` runs the specific `19/main` cluster. Its explicit start is redundant with the package defaults and harmless if the cluster is already running. Finally, `runuser` runs `createdb lab` as `postgres`. [PostgreSQL package notes on systemd](https://salsa.debian.org/postgresql/postgresql-common/-/blob/257/systemd/README.systemd)

### Apply the file to a new VM

From the host directory containing `postgres-vm.yaml`, choose an unused name and run:

```bash
incus launch images:ubuntu/26.04/cloud pg-lab-02 --vm < postgres-vm.yaml
incus exec pg-lab-02 -- cloud-init status --wait
incus exec pg-lab-02 -- pg_lsclusters
```

The launch command selects the image, instance name, and VM type. The host shell’s `<` passes the YAML file to Incus before first boot. If the guest agent is still starting, retry the status command. Look for `status: done` and an `online` PostgreSQL 19 cluster named `main`.

Editing the host file affects future launches. Rebooting an existing VM keeps its data and does not replay this first-boot recipe. [Incus cloud-init documentation](https://linuxcontainers.org/incus/docs/main/cloud-init/)
