# Bazzite (Fedora Atomic) installation

This page covers Bazzite 45 (KDE, `bazzite` / `bazzite-dx`, Fedora 45 Kinoite
base). The implementation is hardware-tested on the MEGABOOK T16 Pro.
Other Fedora Atomic / Universal Blue images (Aurora, Bluefin, Silverblue,
Kinoite) may be compatible but are not covered by this hardware validation.

## Hardware-validated configuration

| Component | Tested |
|---|---|
| Laptop / board | MEGABOOK T16 Pro / T16MA Pro |
| BIOS | 1.25 (2024-11-29) |
| OS | Bazzite DX 45 KDE, 45.20261217 |
| Kernel | 7.3.9-ogc1.1.fc45.x86_64 |
| ACPI / physical sensor | FTE4800 / FT9368, ID `0x9368` |
| SPI | Mode 0 with active-high CS (flags `0x04`), 1 MHz |
| libfprint | Patched 1.94.10 (fallback from host 1.94.100) |
| Secure Boot / SELinux | Enabled / enforcing |

On 19 December 2026, the maintainer confirmed successful `fprintd-enroll`,
successful verification of the enrolled finger, rejection of a different
finger, and working automatic module/service loading after reboot.

The installed kernel driver automatically selects active-high chip select for
the exact MEGABOOK T16 Pro / T16MA Pro DMI combination; the installer applies
the required SELinux file-context rule. Leave the experimental `windows_wake` and `full_duplex`
parameters at their defaults (off). Other boards keep the original
chip-select default. See [the transport investigation](ft9368-windows-probe.md)
for the evidence.

The working configuration was validated on an existing installation through
iterative builds and fixes. A clean installation from the final combined
revision, a subsequent kernel upgrade, suspend/resume and PAM/desktop login
have not yet been independently hardware-tested.

The Arch package (`packaging/arch/`) can't be used here because Bazzite is
image-based:

| Arch package does | Problem on Bazzite | What `packaging/bazzite/` does instead |
|---|---|---|
| Installs into `/usr/lib`, `/usr/src` | `/usr` is read-only (ostree) | Installs into `/usr/local` (really `/var/usrlocal`), `/var/lib`, `/etc` |
| DKMS builds `focal_spi` | No DKMS, compiler or matching `kernel-devel` on the host | Builds in a throw-away `fedora:45` **podman** container, using `kernel-devel` for the exact Bazzite kernel (taken from the Universal Blue akmods image) |
| `modprobe` from `/lib/modules` | `/lib/modules` is read-only | `fte4800-kmod.service` loads the module with `insmod` from `/var/lib/focaltech-fte4800/kmod/<kernel>/` |
| Unsigned module | Secure Boot (kernel lockdown) blocks unsigned modules | Signs the module with your own MOK key, which you enroll once |
| DKMS rebuild hook | Bazzite updates the kernel often | When the new kernel has no module, it's rebuilt automatically at boot (`fte4800-kmod-rebuild.service`) |
| `LD_LIBRARY_PATH` drop-in for fprintd | Ignored: fprintd runs confined by SELinux (`fprintd_t`), so glibc runs it in secure-execution mode | The drop-in bind-mounts the private libfprint over `/usr/lib64/libfprint-2.so.2`, only inside fprintd's own mount namespace |
| — | SELinux blocks fprintd from opening `/dev/focal_moh_spi` (labelled `device_t`) and from running the vendor engine mapped from a memfd | Ships the `fte4800` SELinux module (`packaging/bazzite/fte4800.cil`) |
| — | SELinux blocks the systemd loader from loading a `.ko` stored with generic `var_lib_t` | Persistent file context assigns only per-kernel `focal_spi.ko` files the standard `modules_object_t` label |

The system `fprintd`, `fprintd-pam` and libfprint RPMs are **not** changed.
Nothing gets layered with `rpm-ostree`.

## Requirements

* A MEGABOOK T16 Pro / T16MA Pro (verified), or another machine with ACPI
  device `FTE4800` (compatibility on Bazzite unconfirmed). Check with
  `ls /sys/bus/acpi/devices/ | grep FTE4800`.
* An internet connection during install and after kernel updates. The tool
  downloads `fedora:45`, the akmods image (for `kernel-devel`), libfprint
  from freedesktop GitLab, and the FocalTech driver CAB from the Microsoft
  Update Catalog. The CAB and the DLL are checked against the SHA-256 values
  pinned in `packaging/arch/PKGBUILD`.
* About 3 GB of free space in `/var` for container images during the build.
* `fprintd` and `fprintd-pam`, which Bazzite includes. Check with
  `rpm -q fprintd fprintd-pam`. If they're missing:
  `rpm-ostree install fprintd fprintd-pam && systemctl reboot`.

## 1. Get the source

Open Konsole on the host, not inside a distrobox:

```bash
git clone https://github.com/Oihso/focaltech-fte4800-linux-driver.git
cd focaltech-fte4800-linux-driver
```

## 2. Install

```bash
sudo bash packaging/bazzite/fte4800-bazzite install
```

The install command:

1. Checks the Secure Boot state. If Secure Boot is on, it creates a signing
   key in `/etc/focaltech-fte4800/mok/` and runs `mokutil --import`. **You'll
   be asked to choose a one-time password.**
2. Builds the patched libfprint and pulls the vendor DLL into
   `/usr/local/lib/focaltech-fte4800/`.
3. Builds and signs `focal_spi.ko` for the running kernel. If an update is
   already staged, it also builds for that kernel.
4. Installs the udev rule, the SELinux module, the systemd units and the
   fprintd drop-in, then enables `fte4800-kmod.service`.

The first run takes several minutes because of the container downloads.

### 2a. Secure Boot only: enroll the key (one time)

If the installer says the key still has to be enrolled:

1. `systemctl reboot`
2. A blue **MokManager** screen appears. Choose **Enroll MOK → Continue →
   Yes**, type the password from step 2, then **Reboot**.
3. After boot, check that the module has loaded automatically (step 3 below).

> Bazzite may already have the Universal Blue key enrolled. That's fine: your
> key is added next to it.

## 3. Check

```bash
sudo fte4800-bazzite status
```

You should see `Module loaded: yes` and a device node labelled
`fte4800_device_t`. Then request the fingerprint device from fprintd and
check the private libfprint bind mount while the daemon is active:

```bash
fprintd-list "$USER"        # should show the FTE4800 device
sudo fte4800-bazzite status # fprintd binds: private libfprint
```

After reboot, confirm that boot-time loading is healthy without manual
`insmod`:

```bash
systemctl is-enabled fte4800-kmod.service
systemctl is-active fte4800-kmod.service
sudo dmesg | grep 'focal-fte4800: ready' | tail -n 1
ls -Z "/var/lib/focaltech-fte4800/kmod/$(uname -r)/focal_spi.ko"
getenforce
mokutil --sb-state
```

On the tested MEGABOOK the readiness message shows `mode=4 speed=1000000Hz`,
the module is labeled `modules_object_t`, SELinux is enforcing, and Secure
Boot is enabled. fprintd may be inactive until requested over D-Bus.

## 4. Enroll a finger and turn on fingerprint auth

* GUI: **System Settings → Users → (your user) → Configure Fingerprint
  Authentication**.
* CLI: `fprintd-enroll` (touch the sensor repeatedly), then `fprintd-verify`.
  Check that the enrolled finger matches and a different finger does not.
  Repeat verification after reboot.

PAM: Fedora manages PAM with `authselect`. Check `authselect current`. If
`with-fingerprint` isn't listed:

```bash
sudo authselect enable-feature with-fingerprint
sudo authselect apply-changes
```

This makes fingerprint authentication available to PAM consumers such as
`sudo`, polkit and SDDM / the KDE lock screen, subject to their PAM configuration.
These login paths have not yet been hardware-validated on the MEGABOOK.
Password login still works as a fallback. As on any distro, a fingerprint
login can't unlock a password-protected KWallet.

## Updates

* **Bazzite updates (`ujust update`, automatic updates):** after you reboot
  into a new kernel, `fte4800-kmod.service` notices the module is missing and
  starts `fte4800-kmod-rebuild.service`. It needs network and a few minutes.
  After a successful rebuild and fprintd restart, verify with
  `sudo fte4800-bazzite status` and `fprintd-verify`. This mechanism is
  implemented but has not yet been tested on a later kernel on the MEGABOOK. To build
  before rebooting:

  ```bash
  sudo fte4800-bazzite build-kmod --staged
  ```

* **Driver updates:** `git pull`, then rerun
  `sudo bash packaging/bazzite/fte4800-bazzite install`.
* **Rollback (`rpm-ostree rollback`):** modules for kernels that still exist
  in a deployment are kept, so rolling back works without a rebuild.

## Configuration

`/etc/focaltech-fte4800/config` (environment variables override it):

| Setting | Default | Meaning |
|---|---|---|
| `AUTO_REBUILD` | `1` | Rebuild at boot when the kernel changed |
| `LIBFPRINT_VERSION` | `auto` | Upstream libfprint tag to patch. `auto` = the host's libfprint version, falling back to the PKGBUILD pin |
| `AKMODS_IMAGE` | `ghcr.io/ublue-os/akmods` | Where to find `kernel-devel` for Bazzite kernels |
| `KERNEL_DEVEL_RPM` | empty | Path or URL of `kernel-devel-$(uname -r).rpm`, if automatic lookup fails |
| `FEDORA_IMAGE` | `registry.fedoraproject.org/fedora:<VERSION_ID>` | Build container |

## Troubleshooting

| Symptom | Fix |
|---|---|
| `kernel-devel for <krel> is not available` | Find `kernel-devel-$(uname -r).rpm` (Bazzite/OGC kernel release assets or akmods image) and run `sudo KERNEL_DEVEL_RPM=/path/to.rpm fte4800-bazzite rebuild` |
| `insmod ... Key was rejected by service` / `Required key not available` | Key not enrolled: `sudo fte4800-bazzite mok-enroll`, reboot, finish MokManager |
| systemd `insmod ... Permission denied`, AVC `module_load` on `var_lib_t` | Apply the updated SELinux policy and relabel modules (see below). Do not disable Secure Boot or SELinux. |
| `Module loaded: NO` after update | `systemctl status fte4800-kmod-rebuild.service`, `journalctl -u fte4800-kmod-rebuild -b` |
| No `/dev/focal_moh_spi` while module is loaded | `sudo dmesg \| grep -i focal` (ACPI/GPIO probe errors) |
| `fprintd-list` shows no device | `journalctl -u fprintd -b`; `sudo fte4800-bazzite selinux-debug` |
| `FT9368 not detected` / all-zero information response | Run the [Windows-style SPI probe](ft9368-windows-probe.md) before changing kernel or libfprint settings |
| `undefined symbol` during install | Host fprintd is newer than the patched libfprint; set `LIBFPRINT_VERSION` to the host version (`rpm -q libfprint`) and rebase the patch |
| SELinux denials | `sudo fte4800-bazzite selinux-debug`. For diagnosis only, `sudo fte4800-bazzite selinux-permissive on` makes just `fprintd_t` permissive; please report the logged denials so `fte4800.cil` can be extended, then turn it `off` again |

### Repair boot-time loading on an existing installation

If the kernel module is signed and loads manually but the systemd service
gets `Permission denied`, inspect `sudo ausearch -m AVC,USER_AVC -ts recent -i`.
An AVC denying `module_load` to a file labeled `var_lib_t` is a labeling
problem, not an unenrolled signing key. From the updated checkout:

```bash
sudo semodule -i packaging/bazzite/fte4800.cil
sudo install -m0644 packaging/bazzite/fte4800.cil \
  /usr/local/src/focaltech-fte4800/packaging/bazzite/fte4800.cil
sudo restorecon -RFv /var/lib/focaltech-fte4800/kmod
ls -Z "/var/lib/focaltech-fte4800/kmod/$(uname -r)/focal_spi.ko"
```

The module should now be labeled `modules_object_t`. The policy's file-context
rule is limited to the transport module in per-kernel subdirectories and
the existing build command restores the label after each new build. No new
module-load permissions or permissive SELinux domains are required. Then
retry the service and verify after reboot:

```bash
sudo systemctl restart fte4800-kmod.service
sudo fte4800-bazzite status
fprintd-verify
```

This repair was confirmed to resolve boot-time loading on the tested MEGABOOK.

### Verbose fprintd log (same sandbox and SELinux domain as normal use):

```bash
sudo mkdir -p /etc/systemd/system/fprintd.service.d
printf '[Service]\nEnvironment=G_MESSAGES_DEBUG=all\n' | sudo tee /etc/systemd/system/fprintd.service.d/99-debug.conf
sudo systemctl daemon-reload && sudo systemctl restart fprintd
fprintd-list "$USER"; journalctl -u fprintd -b --no-pager | tail -n 100
# when done:
sudo rm /etc/systemd/system/fprintd.service.d/99-debug.conf && sudo systemctl daemon-reload && sudo systemctl restart fprintd
```

## Uninstall

```bash
sudo fte4800-bazzite uninstall           # keeps /etc/focaltech-fte4800 (signing key)
sudo fte4800-bazzite uninstall --purge   # also requests MOK removal and deletes the key
```

Enrolled prints in `/var/lib/fprint` aren't removed. Use
`fprintd-delete "$USER"` first if you want them gone.

## Installed files

    /usr/local/sbin/fte4800-bazzite
    /usr/local/lib/focaltech-fte4800/lib/libfprint-2.so.2.0.0
    /usr/local/lib/focaltech-fte4800/ftWbioEngineAdapter.dll
    /usr/local/src/focaltech-fte4800/            (sources for rebuilds)
    /var/lib/focaltech-fte4800/kmod/<kernel>/focal_spi.ko
    /etc/focaltech-fte4800/{config,mok/}
    /etc/udev/rules.d/70-focal-spi.rules
    /etc/systemd/system/fte4800-kmod.service
    /etc/systemd/system/fte4800-kmod-rebuild.service
    /etc/systemd/system/fprintd.service.d/00-fte4800.conf
    SELinux module "fte4800"
