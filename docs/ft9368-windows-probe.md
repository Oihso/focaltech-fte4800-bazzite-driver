# FT9368 initialization investigation and MEGABOOK T16 Pro fix

The MEGABOOK T16 Pro (board T16MA Pro, BIOS 1.25) exposes ACPI FTE4800
on the Intel Meteor Lake SPI controller. Linux can bind the transport,
but with active-low chip select the application-information read returned
32 zero bytes at 100 kHz–1 MHz. Successful SPI completion is not proof of
a sensor reply. The existing Infinix ZERO BOOK path remains the default.

## Confirmed MEGABOOK T16 Pro chip-select quirk

A hardware test at 1 MHz on this board received all zeros with mode
flags `0x00`. With flags `0x04` (`SPI_MODE_0 | SPI_CS_HIGH`), a wake frame
followed by the full-duplex application-information read returned:

```
00 00 ff 00 00 00 00 00 00 00 00 5f 21 07 00 20
22 07 29 93 68 13 00 40 50 00 00 00 00 00 00 00
```

This is a real FT9368 reply (ID `0x9368`, firmware version `0x13`,
64 x 80 geometry), despite the ACPI `PolarityLow` declaration. It does
not require firmware flashing or an alternative chip profile.

After applying active-high chip select, all four identity profiles passed
on the MEGABOOK at 1 MHz. Without wake, the first RX was repeated `0x80`
and the second read returned `0x9368`; with wake, the first identity
read returned `0x9368`. The maintainer then confirmed successful fingerprint
enrollment and verification (including rejection of another finger) with
both optional parameters off, followed by working automatic loading after
reboot on Bazzite 45. The required change for this board was the chip-select
polarity, not a new biometric algorithm or a new firmware image.

For permanent installation, use the [Bazzite installation guide](bazzite.md).
The Windows-style wake and full-duplex options remain experimental
diagnostics, not required changes for the verified board.

The module now selects `SPI_CS_HIGH` for the exact DMI product name
`MEGABOOK T16 Pro` and board name `T16MA Pro`. Other boards retain the
original active-low default. The read-only module-load parameter
`cs_high=-1` is the default board-quirk policy; `cs_high=0` and `cs_high=1`
explicitly select active-low or active-high, respectively. Raw diagnostics
temporarily overriding mode restore the selected mode afterward.

The original FocalTech Linux module also uses `SPI_CS_HIGH`; a similar
ACPI/polarity mismatch was reported on a different FocalTech chip in
[libfprint-fte3600 #2](https://github.com/SamSeven777/libfprint-fte3600/issues/2#issuecomment-5981476115).

## Evidence from the Windows driver

Inspected the supplied x64 UMDF driver, version 2.2.3.89 (the internal
source paths refer to 2.2.3.88):

```
ftWbioUmdfDriverV2.dll
SHA256 c17e8ecfa0142e2cac8a600cdedcbd702e19ba8ca4b743d26cf69116e0d2e150
objdump -d -M intel ftWbioUmdfDriverV2.dll
```

The following virtual addresses apply to this exact binary (image base
`0x180000000`); they are not necessarily valid for other versions.

| Virtual address | Observed operation |
|---|---|
| `0x18001c6bc` (9368ReadChipID) | Calls SPI read with address `0xff00`, length 0, waits 5 ms, then reads `0x9180` with length 32. Extracts big-endian ID from offsets 19–20. |
| `0x18002dc20` (WakeDevice) | Sends the same zero-length read and waits 10 ms before a 4-byte information read; may repeat up to three times. |
| `0x180023760` (9368ReadData) | A zero-length request uses a 4-byte address/length header. A nonzero request uses a 7-byte header with three zero padding bytes and extracts RX after it. |
| `0x18002618c` (SPI backend) | Sends control code `0x41814` with two equal-length buffers in the SPB full-duplex request. |

Consequently, the application-mode identity transaction is:

1. Send `ff 00 00 00` in a single four-byte full-duplex transfer.
2. Wait at least 5 ms.
3. Send `91 80 00 20 00 00 00` followed by 32 zero bytes in one
   full-duplex transfer. Discard the first seven received bytes.
4. Require the physical response payload to contain `93 68` at offsets
   19 and 20.

Microsoft documents [SPB full-duplex semantics](https://learn.microsoft.com/en-us/windows-hardware/drivers/spb/handling-ioctl-spb-full-duplex-requests).
Linux's existing `spi_write_then_read()` instead uses two transfers in
one SPI message (normally with CS held between them); controller handling
may differ from a single full-duplex transfer. The wake frame and framing
are independent hypotheses. This does not establish a hardware fault,
prove a missing firmware image, or prove that either option fixes this board.
No ROM loader, flash update, firmware binary, or biometric changes are
included in this experiment.

## First test: no rebuild required

The probe uses the existing `0x80a0` raw transfer ioctl in focal_spi.
Run from the updated repository checkout with the module loaded and
`/dev/focal_moh_spi` present. Stop fingerprint authentication during testing;
keep your password available.

```bash
sudo systemctl stop fprintd.service
sudo python3 tools/fte4800_windows_probe.py | tee /tmp/fte4800-windows-probe.log
sudo systemctl start fprintd.service
```

Each profile starts from a hardware reset and logs up to six 32-byte
information reads:

| Profile | Wake frame | Read framing |
|---|---|---|
| baseline | No | Two transfers |
| full-duplex-only | No | Single transfer |
| wake-only | Yes | Two transfers |
| windows-wake+full-duplex | Yes | Single transfer |

Default speed and mode are those of the already-loaded driver. With the
MEGABOOK quirk applied, repeat these profiles to determine independently
whether wake and/or full-duplex reads are still needed on your hardware.
On the tested MEGABOOK, all four profiles passed.
Optionally repeat at e.g. `--speed 500000` (mode is unchanged).
The module's automatic `windows_wake` must be off during the comparison.
Only `0x9368` at the established offset is PASS. All-zero, all-FF and
other ID values remain failures. Report the full log, including wake RX.
The probe does not enroll a finger and a PASS is not biometric validation.

## Optional second test: try a successful non-baseline profile

If the baseline passes, leave both experimental flags disabled. If only
a non-baseline profile passes, the following commands allow testing it
with the updated kernel module. On Bazzite the existing libfprint installation
can remain unchanged:

```bash
# Run from this updated checkout, NOT the old installed helper for building.
sudo bash packaging/bazzite/fte4800-bazzite build-kmod
sudo systemctl stop fprintd.service
# If focal_spi is loaded, unload it before loading the newly signed module.
sudo rmmod focal_spi
sudo fte4800-bazzite load
```

On the confirmed MEGABOOK, check the kernel log for `ready: mode=4` and
run the four-profile probe again before enabling runtime flags. If the
updated module works, keep the installer's source copy in sync for later
automatic kernel rebuilds:

```bash
sudo install -m0644 focal_spi.c /usr/local/src/focaltech-fte4800/focal_spi.c
sudo install -m0644 protocol/fte4800_protocol.h \
  /usr/local/src/focaltech-fte4800/protocol/fte4800_protocol.h
```

The module has two independent runtime parameters, both defaulting to off.
Enable only the options corresponding to the passing non-baseline profile,
if the baseline failed:

```bash
# Example for the combined profile:
echo 1 | sudo tee /sys/module/focal_spi/parameters/windows_wake
echo 1 | sudo tee /sys/module/focal_spi/parameters/full_duplex
sudo python3 tools/fte4800_selftest.py --reset
sudo systemctl start fprintd.service
fprintd-enroll
```

For wake-only leave `full_duplex=0`; for full-duplex-only leave
`windows_wake=0`. Use the selftest before attempting enrollment. If the
identity test fails, stop and report the output rather than persisting the
options. The options affect the kernel's reset and read functions, so the
normal libfprint ABI stays unchanged.

To revert, stop fprintd and write 0 to both parameter files, reset the
sensor using the regular selftest, then start fprintd again. The flags
also reset when the module is reloaded or the machine reboots. The
experimental configuration is intentionally not persisted by the installer.
If module loading fails, inspect the kernel journal and SELinux AVCs;
do not disable Secure Boot or SELinux. Boot-time module loading is a
separate issue from physical sensor initialization.

If all four profiles fail, the next investigation is the board's reset,
power/ACPI state, SPI electrical configuration, and possibly the ROM-mode
identity sequence. Do not attempt a firmware update based just on zero RX.
