# FT Linux Installer architecture

## Components

- **GTK4 frontend:** storage discovery, configuration, `os-prober` discovery, typed confirmations, progress, and logs.
- **Bash backend:** privileged partitioning, formatting, mounting, deployment, system configuration, and GRUB installation.
- **Rootfs validator:** verifies the prepared FT Linux x86_64 system, kernel image/configuration, utilities, and selected GRUB platform components.
- **JSON configuration:** transfers user selections and secrets to the backend in a mode-0600 temporary file. Password values are hidden in the GUI review.

The installed layout is rooted at `/usr/lib/ftlinux`:

```text
/usr/lib/ftlinux/
├── bin/ft-installer
├── gui/ft-installer-gtk.py
└── scripts/validate-rootfs.py
```

## Architecture enforcement

Architecture is checked at each boundary:

1. GTK exits unless the live system reports `x86_64`.
2. The Bash backend independently checks `uname -m`.
3. The rootfs validator checks the selected shell and init interpreter, installed kernel image format, and kernel configuration for x86_64/64-bit support.
4. The Makefile install target and ISO staging helper reject non-x86_64 build hosts.

UEFI GRUB uses the `x86_64-efi` target. Legacy BIOS GRUB uses GRUB's `i386-pc` platform, which is the BIOS GRUB target on x86_64 systems; it does not make the installed FT Linux userspace a 32-bit system.

## Preflight and installation sequence

1. Validate configuration types, live architecture, firmware mode, FT Linux identity, kernel image/configuration, account tools, selected GRUB modules, and target executable runtime dependencies.
2. Validate user settings, selected devices, physical-device identity, partition type, mount state, exact format/erase confirmations, and estimated storage capacity.
3. For full-disk mode, run the intended GPT operation against a disposable sparse disk image and verify the generated table.
4. Test selected filesystem mount options and Btrfs subvolume creation on a disposable loopback image. Test FAT32 and swap formatting on temporary images when those operations are selected.
5. In full-disk mode, write and verify the GPT partition table on the selected disk, then wait for the kernel to expose the new partitions.
6. Prepare optional swap and EFI filesystems before formatting the root filesystem.
7. Create and mount the selected root filesystem and optional Btrfs subvolumes, then deploy the prepared rootfs.
8. Mount the EFI System Partition when selected, generate `fstab`, and configure hostname, timezone, locale, keyboard, groups, passwords, and user account.
9. Generate and syntax-check the explicit GRUB configuration, then install the selected GRUB platform.
10. Verify essential files, sync writes, record completion, and unmount target/chroot mounts.

## Storage modes

### Full disk

The selected whole disk is erased after its exact path is typed for confirmation. The installer creates GPT, an EFI System Partition for UEFI or BIOS Boot partition for BIOS, an optional swap partition, and a root partition. It calculates required capacity before writing the table and checks the created root partition size again.

### Manual / alongside

No partition table is modified. The user prepares a root partition and selects it. UEFI GRUB requires a FAT EFI System Partition. Existing selected partitions are not formatted unless the user enables formatting and types the exact path. Other operating-system partitions are not resized.

## Filesystems

### Btrfs

The supported subvolumes are `@`, `@home`, `@var`, `@var_log`, `@var_cache`, and `@snapshots`. The root subvolume `@` is required when subvolume layout is enabled. Nested mountpoints are mounted in parent-before-child order. Subvolume creation is only available when creating a new filesystem.

### ext4

A conventional ext4 root filesystem is created or reused. The generated `fstab` uses filesystem UUIDs and enables filesystem checking for root.

## Bootloader and operating-system discovery

- UEFI normal installs GRUB for `x86_64-efi` into the FT Linux EFI directory and creates a firmware entry.
- UEFI fallback installs with `--removable --no-nvram`. An existing fallback EFI loader is copied to a timestamped backup before replacement.
- BIOS installs GRUB for `i386-pc` to the selected whole disk. BIOS-on-GPT requires a BIOS Boot partition.
- Skip leaves bootloader installation untouched.

The installer generates an explicit FT Linux GRUB entry using the root partition's PARTUUID for the kernel root parameter and the filesystem UUID for locating the kernel. The configuration is checked by `grub-script-check` before GRUB installation.

The GTK scan invokes the actual `os-prober` executable supplied by the live ISO. Its output is informational only; this release does not synthesize chainloader entries from partial or untrusted discovery output.

## Failure handling

Known configuration, architecture, payload, utility, device, mount-state, capacity, and integration problems are checked before destructive operations. Filesystem mount options, Btrfs subvolumes, optional FAT32/swap formatting, and the full-disk GPT layout are tested on disposable images. A lock prevents concurrent installer runs. A phase record and timestamped log identify the last operation. Bash error handling logs failed commands, and cleanup unmounts tracked filesystems.

Partition-table writes, formatting, firmware operations, hardware faults, sudden power loss, and device disappearance cannot be made transactional. The installer must be tested in virtual machines before production use.
