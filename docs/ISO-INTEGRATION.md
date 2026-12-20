# FT Linux x86_64 live ISO integration

## Required live-ISO components

The live environment must provide:

- Bash, Python 3, GTK 4, PyGObject, `jq`, `pkexec`, and a polkit agent when the GUI is not run as root.
- `os-prober` for the operating-system discovery control. The staging helper rejects an ISO tree without this executable.
- util-linux: `lsblk`, `blkid`, `mount`, `umount`, `findmnt`, `mountpoint`, `blockdev`, `swapon`, `flock`, `partprobe`, and `udevadm`.
- GNU core utilities and findutils: `df`, `du`, `find`, `realpath`, `rsync`, `sync`, `grep`, `awk`, `sed`, `sort`, `wc`, `truncate`, and `mktemp`.
- `e2fsprogs` for ext4, `btrfs-progs` for Btrfs, and `dosfstools` for FAT32.
- `gdisk` (`sgdisk`) for GPT creation and verification.
- `chroot` for target runtime checks and account/bootloader configuration.

Feature-specific utilities are checked before the installer starts destructive operations. The ISO must include utilities for every option exposed in the live GUI.

## FT Linux rootfs

The ISO must contain the completed x86_64 FT Linux rootfs at `/run/ftlinux/rootfs`. The rootfs must pass `scripts/validate-rootfs.py` and contain:

- `/etc/os-release` with `ID=ftlinux`, account databases, account tools, and timezone data.
- An x86_64 login shell and x86_64 system init.
- An x86 boot-protocol or x86_64 PE/ELF kernel image and a matching x86_64 kernel configuration.
- Built-in Btrfs and ext4 kernel support. UEFI installations also require the EFI kernel configuration options checked by the validator.
- Both GRUB platform tool/module sets: `i386-pc` for BIOS and `x86_64-efi` for UEFI. Normal UEFI mode also requires `efibootmgr`.
- `sudo` and `visudo` if administrator access through sudo is enabled in the UI.

The installer runtime-probes selected target utilities before any disk modification to catch missing interpreters and shared libraries.

## Stage the ISO filesystem tree

The staging helper requires the ISO root, the completed rootfs directory, and an executable `os-prober` already installed in the ISO tree. It validates the host architecture and target payload, validates both GRUB platforms for both supported root filesystems, installs the installer components, copies the payload, and validates the staged result.

```bash
sudo scripts/stage-iso.sh ISO_ROOT FT_LINUX_ROOTFS_DIRECTORY
```

The ISO build system remains responsible for the live kernel, initramfs, bootloader, root filesystem image/overlay, display manager or live-session startup, and package contents of the live environment.

## Release test matrix

Run in disposable x86_64 virtual machines with fresh virtual disks:

1. UEFI full disk, Btrfs, no swap.
2. UEFI full disk, ext4, swap partition.
3. Legacy BIOS full disk, Btrfs, swap partition.
4. UEFI manual install sharing an existing EFI System Partition.
5. ext4 manual install without formatting a blank partition.
6. Existing Btrfs root partition with formatting disabled.
7. GRUB skip mode.
8. Invalid rootfs architecture, kernel image, and kernel configuration.
9. Wrong confirmation, mounted disk, wrong filesystem, insufficient space, missing GRUB module, missing `os-prober`, and missing timezone.
10. Reboot and verify root mount, user login, groups, locale, keyboard, timezone, swap, GRUB and recovery behaviour.

Do not use a production disk for first-run testing. A VM snapshot is the preferred rollback mechanism while developing the ISO.
