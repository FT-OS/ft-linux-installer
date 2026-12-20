# FT Linux Installer

FT Linux Installer is a GTK4 live-ISO installer for the x86_64 build of FT Linux, a Linux From Scratch-based operating system.

The installer consists of a GTK4/PyGObject frontend, a privileged Bash installation engine, and a strict rootfs validator. It deploys a completed FT Linux system; it does not build the Linux From Scratch toolchain. The live ISO must contain the completed x86_64 FT Linux root filesystem at `/run/ftlinux/rootfs`.

## Role (with the Rust installer)

Two installers, by environment: this GTK4 installer runs in the
**GUI environment** (graphical live session) and installs the system
there; `ft-installer` (Rust) is the CLI-environment installer for
terminal installs. Adaptation TODO for the GUI milestone: reconcile
the `/run/ftlinux/rootfs` contract below with the payload-tarball
flow used by `ft-installer`, then stage the GUI live ISO.

## Supported target

- Architecture: **x86_64 only**. The GUI, Bash backend, rootfs validator, Makefile install target, and ISO staging helper enforce this.
- Firmware: UEFI and legacy BIOS on x86_64 hardware.
- Root filesystems: Btrfs and ext4.
- Storage modes: full-disk installation and manual/alongside installation using a prepared partition.
- Bootloader: GRUB for `x86_64-efi` or `i386-pc`, or explicitly skipped.

AArch64, ARM, 32-bit x86, and other architectures are rejected.

## Installer behaviour

- Full disk creates a GPT layout and erases the selected disk only after exact-path confirmation.
- Manual/alongside mode does not resize or repartition another operating system. It uses a prepared root partition and, for UEFI GRUB, an existing EFI System Partition.
- Btrfs supports the validated subvolume layout and custom mount options. ext4 supports custom mount options.
- Swap can be omitted, created during a full-disk install, or assigned to an existing manual partition.
- System settings include hostname, user identity, UID, home directory, shell, groups, root-account handling, administrator access, timezone, locale, console keymap, and XKB variant.
- GRUB supports a UEFI firmware entry, a UEFI fallback loader, BIOS installation to a selected disk, or skip.
- Operating-system discovery runs the real `os-prober` utility from the live ISO. The scan is read-only and reports detected systems. This release does not convert discovery output into GRUB chainloader entries or alter another operating system's boot files.

## Installation safety

Before modifying the selected disk, the backend validates the live architecture, FT Linux identity, kernel image and configuration, selected filesystem support, login shell, init, account utilities, required GRUB tools/modules, timezone, user configuration, device paths, partition types, mount state, typed confirmations, and estimated capacity.

It then exercises the selected root filesystem and mount options on a disposable loopback image. When selected, it also tests FAT32 and swap formatting on temporary images. Full-disk mode runs the exact GPT partition layout against a sparse temporary disk image and verifies it before touching the real disk. Existing root and EFI partitions selected without formatting are mounted read-only during preflight.

The installer serializes runs with a lock, records its current phase, logs failed commands, and unmounts tracked target/chroot mounts during error cleanup. It prepares optional swap and EFI volumes before formatting the root filesystem. It does not silently ignore formatting or deployment errors.

**No installer can guarantee completion under hardware failure, power loss, media failure, firmware bugs, or unexpected kernel/device errors.** Partition-table writes and formatting are irreversible. This build substantially moves predictable configuration and tool failures into preflight, but it is not a transactional disk installer. Back up all data and test the complete ISO in disposable virtual machines before physical installation.

## Prepared FT Linux rootfs requirements

The rootfs directory must be a completed x86_64 FT Linux system. The validator requires:

- `/etc/os-release` with `ID=ftlinux`.
- `/etc/passwd`, `/etc/shadow`, `/etc/group`, and `/etc/gshadow`.
- `/usr/share/zoneinfo` and the requested timezone.
- An x86_64 ELF login shell and an x86_64 system init executable or script interpreter.
- `useradd`, `groupadd`, `chpasswd`, and `passwd`.
- An x86 boot-protocol or x86_64 PE/ELF kernel image under `/boot` and a matching kernel configuration declaring `CONFIG_64BIT=y` and `CONFIG_X86_64=y`.
- Built-in support for the selected root filesystem (`CONFIG_BTRFS_FS=y` or `CONFIG_EXT4_FS=y`).
- For UEFI, `CONFIG_EFI=y` and `CONFIG_EFI_STUB=y`.
- If sudo access is selected: `sudo` and `visudo`.
- If GRUB is selected: `grub-install`, `grub-script-check`, `grub-probe`, `grub-mkimage`, `grub-mkrelpath`, `grub-file`, the platform modules, and `grub-bios-setup` for BIOS. Normal UEFI mode also requires `efibootmgr`.

The installer runtime-probes selected target utilities before any disk modification to detect missing interpreters and shared libraries. It checks both GRUB platform module directories when staging the live ISO.

## Build checks

Run:

```bash
make check
```

The checks cover Bash/Python syntax, x86_64 kernel and ELF validation, rejection of a non-x86_64 executable, GRUB payload checks, and ISO staging into a temporary filesystem tree. They are not substitutes for actual UEFI/BIOS installation and reboot tests.

## Stage the live ISO filesystem

The staging command requires the ISO filesystem directory, the completed FT Linux rootfs directory, and a live ISO tree that already contains `os-prober`:

```bash
sudo scripts/stage-iso.sh ISO_ROOT FT_LINUX_ROOTFS_DIRECTORY
```

The helper rejects non-x86_64 build hosts, missing `os-prober`, and invalid rootfs payloads. It verifies both GRUB platforms for both supported root filesystems, installs the GUI/backend/validator, and copies the FT Linux rootfs payload. The ISO build system must still provide the live kernel, initramfs, bootloader, live-session startup, GTK4, PyGObject, polkit/pkexec (if the GUI is not run as root), `jq`, `os-prober`, storage utilities, and filesystem utilities.

The installed desktop entry launches `/usr/lib/ftlinux/gui/ft-installer-gtk.py`. The backend and validator are installed under `/usr/lib/ftlinux`.

## License

MIT. See `LICENSE`.
