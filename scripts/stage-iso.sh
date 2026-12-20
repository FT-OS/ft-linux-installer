#!/usr/bin/env bash
# Stage the x86_64 FT Linux installer and a validated FT Linux rootfs into an ISO tree.
set -Eeuo pipefail

usage() {
  printf 'Usage: %s ISO_ROOT FT_LINUX_ROOTFS_DIRECTORY\n' "$0" >&2
}

[[ $# -eq 2 ]] || { usage; exit 2; }
[[ "$(uname -m)" == x86_64 ]] || { printf 'ISO staging is supported on x86_64 hosts only.\n' >&2; exit 1; }

ISO_ROOT="$(realpath -m -- "$1")"
[[ -d "$ISO_ROOT" ]] || { printf 'ISO root does not exist: %s\n' "$ISO_ROOT" >&2; exit 1; }
[[ "$ISO_ROOT" != / ]] || { printf 'Refusing to stage into /.\n' >&2; exit 1; }
[[ -d "$2" ]] || { printf 'FT Linux rootfs must be a directory: %s\n' "$2" >&2; exit 1; }
ROOTFS_SOURCE="$(realpath -e -- "$2")"
REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
DEST="$ISO_ROOT/run/ftlinux/rootfs"
[[ "$ROOTFS_SOURCE" != "$DEST" && "$ROOTFS_SOURCE" != "$DEST"/* ]] || { printf 'Rootfs source cannot be inside its ISO destination.\n' >&2; exit 1; }
[[ ! -e "$DEST" ]] || { printf 'Refusing to overwrite an existing rootfs payload: %s\n' "$DEST" >&2; exit 1; }

for filesystem in btrfs ext4; do
  python3 "$REPO_ROOT/scripts/validate-rootfs.py" --rootfs "$ROOTFS_SOURCE" --grub-target i386-pc --filesystem "$filesystem" --boot-mode bios --efi-mode none
  python3 "$REPO_ROOT/scripts/validate-rootfs.py" --rootfs "$ROOTFS_SOURCE" --grub-target x86_64-efi --filesystem "$filesystem" --boot-mode uefi --efi-mode nvram
done
OS_PROBER=''
for candidate in "$ISO_ROOT/usr/bin/os-prober" "$ISO_ROOT/usr/sbin/os-prober" "$ISO_ROOT/sbin/os-prober"; do
  if [[ -x "$candidate" ]]; then OS_PROBER="$candidate"; break; fi
done
[[ -n "$OS_PROBER" ]] || { printf 'The live ISO must include the real os-prober executable for operating-system discovery.\n' >&2; exit 1; }
make -C "$REPO_ROOT" install DESTDIR="$ISO_ROOT"
install -d "$DEST"
cp -a --reflink=auto "$ROOTFS_SOURCE/." "$DEST/"
for filesystem in btrfs ext4; do
  python3 "$ISO_ROOT/usr/lib/ftlinux/scripts/validate-rootfs.py" --rootfs "$DEST" --grub-target i386-pc --filesystem "$filesystem" --boot-mode bios --efi-mode none
  python3 "$ISO_ROOT/usr/lib/ftlinux/scripts/validate-rootfs.py" --rootfs "$DEST" --grub-target x86_64-efi --filesystem "$filesystem" --boot-mode uefi --efi-mode nvram
done

printf 'FT Linux x86_64 installer staged in: %s\n' "$ISO_ROOT"
printf 'Validated FT Linux rootfs staged in: %s\n' "$DEST"
