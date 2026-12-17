---
title: Provision a host to run Aiko Services 24 hours a day
description: The sequence that turns a new host — a cloud instance or a
  physical edge computer — into one that runs the ProcessManager, its
  Actors and an application; the network rules an edge computer needs;
  and the de-clone step a copy must not skip
type: how-to
audience: [project-lead, developers, ai-coding-agents]
status: work-in-progress
ste: adapted
source:
  - scripts/host_declone.sh
  - scripts/respawn.sh
  - src/aiko_services/main/daemon_supervisor/ReadMe.md
  - src/aiko_services/actors/power_manager/ReadMe.md
related: [../concepts/process_manager, ../concepts/dashboard_plugin]
last_updated: 2026-12-03
---

# Provision a host to run Aiko Services 24 hours a day

This document is the order in which a host is built, the reason for each
step, and the check that proves each step worked. It is written from
hosts that run it. Every host is built from the repositories, not copied,
has an identity of its own, and runs the ProcessManager as its one
service. The last sections list what a backup must hold and what a host
is, as data, for a port to a declarative system such as NixOS.

A deployment has its own names, addresses and keys. **None of them are
in this document**, because this repository is public. Keep them in a
private runbook that cites this document's step numbers.

## Kinds of host

One sequence builds every kind of host. The kind decides which steps
apply, not their order.

| Kind | Example | Steps |
|---|---|---|
| Developer's computer | A laptop | 4 to 7; usually no hardware and no service |
| Home or office server | A small always-on computer | 1 to 8 |
| Edge single-board computer | A Raspberry Pi on a vehicle | **All.** This document is written from this case |
| Cloud instance | A virtual host at a provider | 1, 2, 5 to 8. No bus, no panel; the provider makes the identity |

Two things are the same for every kind. The host has an identity that no
other host has. And the ProcessManager is the one thing the operating
system starts: everything else is an entry in its definition.

## Build each host; do not copy one

Build each new host with this procedure, from `master` and from the
application's main branch. Do not copy the storage of a running host.

- A built host has the current code and no identity of another host.
- Each defect found during a build becomes a step in this document, so
  the next build does not meet it.
- A copy carries the old host's identity, keys, queue and local changes.
  Step 1 removes the identity. Nothing removes the rest.

A copy is correct in one case only: to reuse storage that already holds
a built host, under a new host name. Step 1 is then mandatory.

## Before the first boot

| Item | Value |
|---|---|
| Operating system | Raspberry Pi OS Lite, 64-bit, Debian 13 (trixie) |
| Board | Raspberry Pi 4 Model B or Raspberry Pi 5. Every step applies to both |
| Storage | A USB SSD: faster, and longer-lived, than a memory card |
| Accounts | One account for the application, one for development |
| Imager settings | Host name, SSH, the Wi-Fi country, and a Wi-Fi network to reach the host on |

A Raspberry Pi 5 that boots from USB needs `usb_max_current_enable=1` in
`/boot/firmware/config.txt`. Put it in a `[pi5]` section: a Raspberry
Pi 4 ignores that section, so one `config.txt` serves both boards.

**Attach one bootable disk only.** With a second bootable disk attached,
the board can start from the other disk at the next restart. The host
then has another identity, other accounts and other network profiles,
and nothing on the console says so. Before each change to a host,
confirm the root file system: `findmnt -n -o SOURCE /`.

## 1. De-clone, before the host meets a network

**Do this first on any host copied from another host's storage.** A copy
carries the original's identity, and two hosts with one identity cannot
share a network.

```bash
sudo scripts/host_declone.sh --show        # changes nothing
sudo scripts/host_declone.sh --confirm
sudo reboot
```

A copy keeps four per-host values: `/etc/machine-id`, the SSH host keys,
`/var/lib/NetworkManager/secret_key`, and the D-Bus machine id (usually a
link to the first). NetworkManager derives the stable IPv6 interface
identifier from the machine id and the secret key. Two copies therefore
take the same address, mDNS conflicts, and the host names exchange
places.

Shared SSH host keys are a security defect, not an inconvenience. Every
copy answers as the same host, `known_hosts` cannot distinguish them,
and a substituted host raises no warning.

**Changing the host name does not de-clone.** The host name is what an
operator sees; these four values are what the network sees.

*Proved by:* `--show` reports values that no other host has, and the
host answers to its own name while a sibling runs.

## 2. Names and the network

### 2.1 Names

- The host name.
- The access point SSID, where the host serves one. Name it after the
  host, so that an operator beside the machine knows which one it is.
- The entry in the inventory that records which host went where.

### 2.2 Interface names

Enable stable ("predictable") interface names: on-board Ethernet is
`end0`, on-board Wi-Fi is `wlan0`, and a USB Wi-Fi adapter is
`wlx<MAC>`. A person can then tell the adapters apart. The kernel names
(`eth0`, `wlan0`, `wlan1`) follow the order of discovery, so with two
Wi-Fi adapters `wlan0` and `wlan1` can exchange places between restarts.

```bash
sudo raspi-config nonint do_net_names 0    # Menu: Advanced Options > Network Interface Names
sudo reboot
```

### 2.3 Connection profiles

**Bind each NetworkManager profile to a stable interface name, not to a
MAC address.** With stable names (2.2), an on-board adapter has the same
name on every board, and a USB Wi-Fi adapter matches the pattern `wlx*`.
The storage then moves to another board, or a USB adapter is replaced,
with no network change. A MAC address binding survives neither: after
such a move no profile matches, and the host has no network, the access
point included. A name binding needs stable names; with kernel names
two Wi-Fi adapters can exchange `wlan0` and `wlan1`.

```bash
sudo nmcli con add type wifi con-name <access point> ifname wlan0 ...
sudo nmcli con add type ethernet con-name <camera network> ifname end0 ...
sudo nmcli con add type wifi con-name <uplink> ssid <ssid> \
  ifname "" match.interface-name "wlx*" ...      # any USB Wi-Fi adapter
```

To rebind an existing profile that carries a MAC address:

```bash
sudo nmcli con modify <profile> 802-11-wireless.mac-address "" \
  connection.interface-name wlan0                # 802-3-ethernet.mac-address, end0 for Ethernet
sudo nmcli con modify <uplink> 802-11-wireless.mac-address "" \
  connection.interface-name "" match.interface-name "wlx*"
```

The changes apply at the next activation, so a live session is not
dropped.

**Stop NetworkManager making a DHCP-client profile for each Ethernet
port** ("Wired connection 1"). It competes with a profile that serves
the port:

```bash
printf '[main]\nno-auto-default=*\n' | \
  sudo tee /etc/NetworkManager/conf.d/no-auto-default.conf
```

### 2.4 Networks the host serves

A profile with `ipv4.method shared` gives the interface a fixed address
and runs a DHCP server (`dnsmasq`) on it. An edge computer typically
serves two such networks: an access point for people beside the machine,
and a camera network on Ethernet.

- **A served network must never face a router.** Connected to a home or
  site network, its DHCP server gives other computers wrong addresses,
  and the host gets none from the router.
- **Fix the access point channel** (`wifi.band bg wifi.channel 1`; 6 and
  11 also suit). In automatic mode the host can select channel 12 or 13,
  which some clients cannot use.
- **Reserve device addresses in `/etc/NetworkManager/dnsmasq-shared.d/`.**
  Every shared profile's DHCP server reads the files there. A wildcard
  on a vendor prefix gives a device the same address on every host,
  without a per-device entry, when a network holds one device of that
  vendor:

  ```
  dhcp-host=<vendor prefix>:*:*:*,<address>
  ```

### 2.5 File modes

The development account's umask can be `0077`. A file made with
`sudo tee` is then readable by root only. NetworkManager runs as root,
so the file works, but a person cannot read it to check it. Give each
configuration file that holds no secret mode 644:

```bash
sudo chmod 644 /etc/NetworkManager/conf.d/*.conf /etc/NetworkManager/dnsmasq-shared.d/*
```

Profiles in `/etc/NetworkManager/system-connections/` stay mode 600:
they hold passphrases.

### 2.6 Changing the network of a remote host

**Make each change over a path that the change does not affect,** and
test the new path before a restart depends on it. Change a Wi-Fi uplink
over Ethernet or the access point; change Ethernet over the uplink. A
laptop that joins the host's own access point usually loses its internet
access, and with it any tool that needs one.

*Proved by:* after a restart, `nmcli -t dev` shows each profile on its
adapter; `ip route` shows one default route, through the uplink;
`/usr/sbin/iw dev wlan0 info` shows the access point's SSID and channel;
the DHCP log (`journalctl -b | grep DHCPACK`) shows each device at its
reserved address.

## 3. The hardware

For a host with the power management module and a panel:

```
/boot/firmware/config.txt   dtparam=i2c_arm=on
                            dtparam=i2c_arm_baudrate=400000
/etc/modules                i2c-dev
```

The account needs the `i2c`, `gpio`, `spi`, `dialout` and `video` groups.
Install `i2c-tools` for diagnosis.

**Leave SPI off.** The power management module reads its dock line on
GPIO 7, which is also SPI0 chip-select 1. With `dtparam=spi=on` the SPI
driver claims GPIO 7 as an output, the power manager logs `No input
lines: 'GPIO busy'`, and it treats the host as docked for ever: no
undocked deadline starts and the host never shuts itself down. Some
images and `raspi-config` enable SPI. Disable it, then restart:

```bash
sudo raspi-config nonint do_spi 1           # 1 is off.  Menu: Interface Options > SPI
grep -n spi /boot/firmware/config.txt       # no "dtparam=spi=on"
```

**Use `i2cdetect -r` on a bus that devices already use.** The default
probe writes, and a write to a panel at its own address can corrupt the
display. `-r` reads instead.

**`i2cdetect`, `iw` and `rfkill` are in `/usr/sbin`.** A command sent
over `ssh` without a terminal has no `sbin` on its `PATH`, and reports
"command not found" on a host where the package is installed. Give the
absolute path, or use a login shell:

```bash
ssh <host> '/usr/sbin/i2cdetect -y -r 1'
ssh <host> 'bash -lc "i2cdetect -y -r 1"'
```

Read `dpkg -L <package>` before concluding that a package is missing.

A probe can answer at addresses the deployment does not expect: an
add-on board can carry an unprogrammed ID EEPROM, which reads as all
`0xff`. Record every address a host answers at, so that the next host
can be compared with it.

*Proved by:* `i2cdetect -y -r 1` answers at each address the deployment
expects. For the module and panel used here: the panel, two current
monitors and a battery pack temperature sensor. `pinctrl get 7` shows an
input (`ip`), not an output, and the power manager's log has no `No
input lines`.

## 4. Aiko Services

```bash
git clone <this repository> ~/aiko_services
cd ~/aiko_services && git switch master
python3 -m venv --system-site-packages ~/venvs/venv_3.13
~/venvs/venv_3.13/bin/pip install -e "$HOME/aiko_services[server,video]"
```

Add the extra for each camera the host uses: `depthai` for a Luxonis
camera, `ids_peak` for an IDS camera. The IDS camera also needs the
vendor's native SDK, a separate installation.

**`--system-site-packages` is necessary.** The hardware Actors import
packages that the operating system supplies: `smbus2`, `gpiozero`,
`spidev`, `lgpio` and `gi`.

**The `video` extra's OpenCV wheel is necessary.** It hides the system
`python3-opencv`, which on a Raspberry Pi 4 encodes H.264 in software at
166 ms for each 1080p frame. The wheel uses the hardware encoder.

**The SSD1306 panel needs `luma.oled` and `luma.core`,** which are not
declared dependencies. `actors/display/outputs.py` imports them only
where they are used, so a host without the panel does not need them.

**A host runs `master`.** A host left on a topic branch cannot be
reasoned about. Before moving a host off a branch, confirm that the
branch holds nothing `master` lacks:

```bash
git merge-base --is-ancestor HEAD origin/master && echo "nothing is lost"
```

Record the exact versions, so that the next host can be compared:

```bash
~/venvs/venv_3.13/bin/pip list --local --format=freeze > ~/pip_freeze.txt
```

*Proved by:* `aiko_power_manager sample --device mock` prints a reading,
and `aiko_dashboard --help` prints its options.

## 5. The power manager

The power manager has three artifacts: a unit that asserts the power
hold at boot and sounds `booted`; a shutdown hook, the only thing that
releases the hold; and a `sudoers` grant of two exact commands, with
absolute paths and no wildcard. Each is rendered on the host, not copied,
and installed one at a time, so that each is read before it is written.

```bash
aiko_power_manager render unit                   # each writes nothing
aiko_power_manager render hook
aiko_power_manager render grant --account <account>

# The shutdown directory is not on a stock installation, and "install
# hook" does not make it: a directory under /usr/lib belongs to the
# distribution.  Give it mode 755: under root's umask the Actor's account
# cannot search it, the hook reads as missing, and the host quiesces.
sudo install -d -m 755 /usr/lib/systemd/system-shutdown

sudo aiko_power_manager install unit
sudo aiko_power_manager install hook
sudo aiko_power_manager install grant --account <account>

# "install unit" does not enable the unit; the hold asserts at the next
# boot, once the unit is enabled
sudo systemctl daemon-reload
sudo systemctl enable aiko_power_hold

aiko_power_manager verify
```

`render grant` requires `--account`. Under `sudo` the invoking account is
root, and a grant to root grants nothing to the account that needs it.

**The hook matters most.** Without it the host keeps its own power on
after it stops, and the battery pack goes flat unobserved.

*Proved by:* `verify` reports all three present; `systemctl is-enabled
aiko_power_hold` reports `enabled`; `pinctrl get 5` shows the hold
asserted after a restart.

## 6. The ProcessManager

One definition file for each host, named after the host, and one
service:

```bash
aiko_supervisor render --name <host> --user <account> \
  --working_directory /home/<account> --mqtt_host localhost \
  --after network-online.target --after mosquitto.service \
  --environment "PATH=/home/<account>/venvs/venv_3.13/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
  --executable /home/<account>/venvs/venv_3.13/bin/aiko_process \
  /home/<account>/<host>_supervisor.json
```

Then run the same command with `install` in place of `render`, as root.

Two options are easy to omit, and each costs an hour to find:

- **`--working_directory`**: a definition entry with a relative command
  resolves against it.
- **`--environment PATH=...`**: systemd's `PATH` does not include the
  virtual environment. A command it cannot find is logged as a warning,
  and nothing else.

Keep one variant of the definition for each mode the host runs in, and
a symbolic link that selects one. Every host of a deployment has the
same four variants:

| Variant | Entries that run | Use |
|---|---|---|
| `_none` | The Registrar, the power manager | **While a host is built**, and to stop capture |
| `_forward` | `_none`, the Display, the link to the receiver, the forwarder | Send the queue; capture nothing |
| `_prod` | `_forward`, the camera Pipeline | Production |
| `_local` | `_prod`, with a receiver on the host in place of the link | A bench or boot test of the full chain. Nothing goes to the production receiver, and the host's storage fills |

```bash
ln -sfn <host>_supervisor.json_none ~/<host>_supervisor.json
```

The ProcessManager does not restart a process that exits (see
[ProcessManager](../concepts/process_manager.md)). Each entry that must
keep running wraps its command in `scripts/respawn.sh`, which starts the
command again 10 s after it exits, and sends it `SIGTERM` when the
ProcessManager stops the entry:

```json
"command": ["/home/<account>/aiko_services/scripts/respawn.sh", "10",
            "/home/<account>/venvs/venv_3.13/bin/aiko_registrar"]
```

*Proved by:* `systemctl is-enabled` and `is-active`; `aiko_process list`
shows the entries.

## 7. The application

The application's own repository, branch and configuration. Give the
host the code before this step: a host that cannot reach the repository
cannot complete it.

### 7.1 Give the host the history, not a key

Where the application repository is private, **a host that leaves the
building must not hold a key to it.** A key on a mobile host travels with
the host, and a key lost unnoticed cannot be revoked for one host alone.
Carry the history instead, from a computer that has access:

```bash
# On the computer with the clone
git bundle create /tmp/application.bundle --all
scp /tmp/application.bundle <account>@<host>:~/

# On the host
git fetch ~/application.bundle "refs/heads/*:refs/remotes/source/*"
git checkout <commit>
```

A bundle is one file, and the host needs no credential. The fetch writes
`source/*` remote-tracking refs and leaves the host's own branch and
`origin` refs unchanged, so the previous state is recoverable. A cloud
instance, which is always on a network the repository answers to, uses
its own read-only credential instead.

Install the application into the same virtual environment, with
`--no-deps`, so that the versions recorded in step 4 do not change:

```bash
~/venvs/venv_3.13/bin/pip install --no-deps -e <application directory>
```

*Proved by:* `git log source/<branch>` on the host shows the commit the
deployment runs, and that commit matches the host's record.

### 7.2 One key per host for each outbound link

A link from the host to a receiver, for example an SSH tunnel, uses a
key. **Make a new key on each host**, and add each public key to the
receiver separately, so that one host can be removed without a change to
the others.

```bash
ssh-keygen -t ed25519 -N "" -C "<account>@<host>-><receiver>" \
  -f ~/.ssh/id_ed25519_<receiver>
```

Add an entry to `~/.ssh/config` that names the key, with
`IdentitiesOnly yes`. A tunnel that runs with `BatchMode=yes` does not
find a key with a non-standard name without this entry, and does not
ask: it stops, and `respawn.sh` retries every 30 s.

### 7.3 Which commit a host runs

Record the commit of every host. Read ancestry only in a clone that
**has fetched**:

```bash
git merge-base --is-ancestor <older> <newer> && echo "one line, not a fork"
```

A clone with stale remote-tracking refs reports an unfetched commit as
unreachable, which reads exactly like a fork. Hosts at different commits
on one branch are usually behind, not divergent.

Bring the branch up to date with its main line **before** a host is
updated. Every host then goes to the same commit and is tested there.

## 8. Acceptance

Run in order, and record the result for each host.

1. The identity differs from every other host.
2. After a restart, every network profile is on its adapter, and each
   served device has its reserved address (step 2).
3. The bus answers at each expected address.
4. `aiko_power_manager sample` reports the real device and a reading.
5. `aiko_power_manager verify` reports three artifacts.
6. The service is enabled and active, and lists its entries.
7. The Dashboard draws this host's pages from another computer.
8. The sounds: at boot, and for a button press.
9. **Undocked behavior, on the bench.** Remove the supply: the host
   reports itself undocked, tells the writers to stop, then stops
   itself. This check needs a person at the hardware, and it is the one
   that proves the deployment.
10. The application captures, and its queue drains.

## 9. Before the host ships

Not earlier: a host being built needs the networks of the people
building it.

- Remove every network profile the deployment does not need, including
  near-duplicates left from testing.
- Reduce the keys to those the deployment needs.
- **Empty the store and forward queue.** A host that arrives with a
  backlog uploads it the moment it reaches its network. The
  already-delivered cache is a cache, which the sweep removes; anything
  undelivered is a decision, not a clean-up.
- Confirm that the development account holds nothing that must not
  leave.

## What a backup must hold

A backup of the account directories and `/etc` is **not a whole host**.
Three locations are outside both:

| Location | Holds |
|---|---|
| `/boot/firmware` | The boot configuration, including the bus and the storage |
| `/var/spool/cron` | Scheduled jobs |
| `/usr/lib/systemd/system-shutdown` | The shutdown hook (rendered, so it costs nothing to rebuild) |

## Host inventory, for a declarative port

The steps say how a host was made. A port to a declarative system, for
example NixOS, needs **what the host is**. Record these for each host;
each row becomes one option or one module.

| Kind | What to record | Read it with |
|---|---|---|
| Board and image | The board model, the image date, the kernel | `cat /proc/device-tree/model`, `cat /etc/rpi-issue`, `uname -r` |
| Boot configuration | Each active line, and each `[section]` | `grep -v '^#' /boot/firmware/config.txt`, `cmdline.txt` |
| Kernel modules | The modules loaded at boot | `/etc/modules`, `/etc/modules-load.d/` |
| Operating system packages | The packages installed by a person | `apt-mark showmanual` |
| Python packages | The exact versions in the virtual environment | `pip list --local --format=freeze` |
| Accounts | Each account, its groups and its shell | `id <account>`, `getent passwd` |
| Privilege | Each `sudoers` grant | `/etc/sudoers.d/` |
| Device access | Each `udev` rule that is not from a package | `/etc/udev/rules.d/` |
| Services | Each unit: command, account, directory, environment, order, restart | `systemctl cat <unit>`, `systemctl show <unit>` |
| Shutdown hook | The file and its mode | `/usr/lib/systemd/system-shutdown/` |
| Scheduled jobs | Each crontab | `crontab -l`, `/var/spool/cron` |
| Interface names | Stable or kernel names | `ip -br link`, `/etc/systemd/network/` |
| Network | Each interface and its address; each profile, with its interface binding; the access point | `ip -br addr`, `nmcli con show <profile>` |
| DHCP served | NetworkManager settings and reservations | `/etc/NetworkManager/conf.d/`, `/etc/NetworkManager/dnsmasq-shared.d/` |
| Message broker | The listener and the access rules | `/etc/mosquitto/` |
| Name service | The mDNS settings | `/etc/avahi/avahi-daemon.conf` |
| Identity | The machine id, the SSH host keys, the NetworkManager secret key | `host_declone.sh --show` |
| Per-host values | The host name, the access point SSID, the MAC addresses, the camera, the outbound keys | Steps 2 and 7 |
| Code | The repository, the branch and the commit of each checkout | `git log -1` |
| Definitions | The ProcessManager definition variants, and the selected one | `readlink ~/<host>_supervisor.json` |

A port must not copy two rows from another host:

- **The identity.** A declarative system makes it at the first boot.
- **The outbound keys.** Make them on the host (step 7.2).

## Planned sections

This document covers the edge computer in full and the other kinds in
outline. Each section below is written when a host of that kind is
built, because every section so far gained a step that reading alone
had not found.

- **Cloud instance:** the provider's identity step; what a host without
  a bus or a panel reports instead.
- **Developer's computer:** the shortest path to a running
  ProcessManager, which is also a new contributor's path.
- **Actors by host:** which Actors need hardware: the Display, the power
  manager, the Recorder, the StoreForward pair.
- **Board notes:** the differences between a Raspberry Pi 4 and a
  Raspberry Pi 5 that affect a build.
- **Fleet inventory:** which host is which kind, where it is, and what
  it runs.
