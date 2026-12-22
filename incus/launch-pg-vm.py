"""Launch a PostgreSQL lab VM on the local managed incusbr0 bridge."""

import argparse
from ipaddress import IPv4Address, IPv4Interface
from pathlib import Path
from string import Template
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="unused local Incus instance name")
    parser.add_argument("address", type=IPv4Address, help="unused guest IPv4 address")
    parser.add_argument("--dns", type=IPv4Address, help="DNS server (default: bridge IP)")
    args = parser.parse_args()
    if ":" in args.name or args.name.startswith("-"):
        parser.error("supply a local instance name without a remote or option prefix")

    bridge = "incusbr0"
    cidr = subprocess.check_output(
        ["incus", "network", "get", "local:" + bridge, "ipv4.address"], text=True
    ).strip()
    try:
        gateway = IPv4Interface(cidr)
    except ValueError:
        parser.error(f"{bridge} needs an IPv4 gateway and prefix, got {cidr!r}")
    subnet = gateway.network
    if args.address not in subnet or args.address in (
        gateway.ip, subnet.network_address, subnet.broadcast_address
    ):
        parser.error(f"choose a usable address in {subnet} other than gateway {gateway.ip}")

    leases = subprocess.check_output(
        ["incus", "network", "list-leases", "local:" + bridge, "-c", "i", "-f", "csv"],
        text=True,
    )
    if str(args.address) in leases.splitlines():
        parser.error(f"{args.address} already appears in the {bridge} lease list")

    template = Path(__file__).with_name("postgres-vm.yaml.in").read_text()
    config = Template(template).substitute(
        IPV4=args.address, PREFIX=subnet.prefixlen, GATEWAY=gateway.ip,
        DNS=args.dns or gateway.ip,
    )
    subprocess.run(
        ["incus", "launch", "images:ubuntu/26.04/cloud", "local:" + args.name, "--vm"],
        input=config, text=True, check=True,
    )


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
