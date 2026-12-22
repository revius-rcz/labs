# Incus cheat sheet

Run `incus` commands on your Ubuntu **host**. The examples use `pg-lab`, an example VM name. Substitute the name you created, such as `pg-lab-static` from the [PostgreSQL provisioning guide](postgresql.md).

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

The [provisioning file](postgres-vm.yaml) holds settings shared by every VM. The host shell supplies the per-VM name and address to `incus launch`.

| Setting | Who uses it | What it does |
| --- | --- | --- |
| `config.limits.cpu`, `config.limits.memory` | Incus | Allocate 2 virtual CPUs and 2 GiB of RAM. The root disk and NIC come from the default profile. |
| `config.cloud-init.user-data` | cloud-init | Read the indented `#cloud-config` text on first boot. The YAML pipe preserves line breaks. |
| `package_update` and `packages` | cloud-init | Refresh APT and install the CA certificates and PostgreSQL repository setup helper. |
| `runcmd` | Guest shell as root | Enable the PostgreSQL repository, install PostgreSQL 19, start the service, and run `createdb lab` as the Linux user `postgres`. |

For a fresh VM, set `VM` to its name and `PG_IP` to a free IPv4 address on the bridge. The launch command uses the same address twice. The device option `-d "eth0,ipv4.address=$PG_IP"` registers it with Incus. The `cloud-init.network-config` option applies it to Ubuntu’s `enp5s0` with the subnet prefix, gateway, and DNS server. Follow the [direct launch example](postgresql.md#4-launch-directly-with-incus).

## Delete an existing VM

Deleting the VM permanently removes its root disk, the PostgreSQL data stored on it, and its Incus snapshots. To remove the existing `pg-lab`, run on the host:

```bash
VM=pg-lab
incus stop "$VM"
incus delete "$VM"
```

If it is already stopped, run only the delete command. [Incus instance deletion](https://linuxcontainers.org/incus/docs/main/howto/instances_manage/#delete-an-instance)
