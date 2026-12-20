#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd -P)"

bash -n "$ROOT/bin/ft-installer"
bash -n "$ROOT/scripts/stage-iso.sh"
python3 - "$ROOT" <<'PYTEST'
from pathlib import Path
import sys
root = Path(sys.argv[1])
for relative in ("gui/ft-installer-gtk.py", "scripts/validate-rootfs.py"):
    path = root / relative
    compile(path.read_text(encoding="utf-8"), str(path), "exec")
PYTEST

# Validate the architecture gate using a self-contained FT Linux rootfs fixture.
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
rootfs="$tmp/rootfs"
mkdir -p "$rootfs/etc" "$rootfs/bin" "$rootfs/sbin" "$rootfs/usr/bin" "$rootfs/usr/sbin" "$rootfs/usr/share/zoneinfo" "$rootfs/boot" "$rootfs/usr/lib/grub/i386-pc" "$rootfs/usr/lib/grub/x86_64-efi"
printf 'NAME="FT Linux"\nID=ftlinux\n' > "$rootfs/etc/os-release"
printf 'root:x:0:0:root:/root:/bin/bash\n' > "$rootfs/etc/passwd"
printf 'root:!:1::::::\n' > "$rootfs/etc/shadow"
printf 'root:x:0:\n' > "$rootfs/etc/group"
printf 'root:!::\n' > "$rootfs/etc/gshadow"
printf 'UTC\n' > "$rootfs/usr/share/zoneinfo/UTC"
cp "$(python3 -c 'import sys; print(sys.executable)')" "$rootfs/bin/bash"
cp /bin/sh "$rootfs/bin/sh"
ln -s ../bin/bash "$rootfs/sbin/init"
chmod 0755 "$rootfs/bin/bash" "$rootfs/bin/sh"
for program in useradd groupadd chpasswd passwd; do
  printf '#!/bin/sh\nexit 0\n' > "$rootfs/bin/$program"
  chmod 0755 "$rootfs/bin/$program"
done
python3 - "$rootfs/boot/vmlinuz-ftlinux" <<'PYKERNEL'
import sys
image = bytearray(1024)
image[0x202:0x206] = b"HdrS"
with open(sys.argv[1], "wb") as stream:
    stream.write(image)
PYKERNEL
printf 'CONFIG_64BIT=y\nCONFIG_X86_64=y\nCONFIG_BTRFS_FS=y\nCONFIG_EXT4_FS=y\nCONFIG_EFI=y\nCONFIG_EFI_STUB=y\n' > "$rootfs/boot/config-ftlinux"

for program in grub-install grub-probe grub-bios-setup efibootmgr; do
  printf '#!/bin/sh\nexit 0\n' > "$rootfs/usr/sbin/$program"
  chmod 0755 "$rootfs/usr/sbin/$program"
done
for program in grub-script-check grub-mkimage grub-mkrelpath grub-file; do
  printf '#!/bin/sh\nexit 0\n' > "$rootfs/usr/bin/$program"
  chmod 0755 "$rootfs/usr/bin/$program"
done
for module in part_gpt.mod part_msdos.mod ext2.mod fat.mod normal.mod linux.mod search_fs_uuid.mod btrfs.mod; do
  : > "$rootfs/usr/lib/grub/i386-pc/$module"
  : > "$rootfs/usr/lib/grub/x86_64-efi/$module"
done

for filesystem in btrfs ext4; do
  for boot_mode in bios uefi; do
    python3 "$ROOT/scripts/validate-rootfs.py" --rootfs "$rootfs" --grub-target none --filesystem "$filesystem" --boot-mode "$boot_mode" --efi-mode none >/dev/null
  done
done

# An unrelated kernel config must not certify the installed kernel image.
mv "$rootfs/boot/config-ftlinux" "$rootfs/boot/config-other"
if python3 "$ROOT/scripts/validate-rootfs.py" --rootfs "$rootfs" --grub-target none --filesystem btrfs --boot-mode uefi --efi-mode none >/dev/null 2>&1; then
  printf 'Architecture validator accepted a kernel without its matching config.\n' >&2
  exit 1
fi
mv "$rootfs/boot/config-other" "$rootfs/boot/config-ftlinux"

# Change the ELF e_machine field to EM_AARCH64 and require validation to reject it.
python3 - "$rootfs/bin/bash" <<'PY'
import struct, sys
with open(sys.argv[1], "r+b") as stream:
    stream.seek(18)
    stream.write(struct.pack("<H", 183))
PY
if python3 "$ROOT/scripts/validate-rootfs.py" --rootfs "$rootfs" --grub-target none --filesystem btrfs --boot-mode uefi --efi-mode none >/dev/null 2>&1; then
  printf 'Architecture validator accepted an AArch64 binary.\n' >&2
  exit 1
fi

# Restore the architecture fixture and stage with an actual os-prober executable in the ISO tree.
cp "$(python3 -c 'import sys; print(sys.executable)')" "$rootfs/bin/bash"
mkdir -p "$tmp/iso-root/usr/bin"
printf '#!/bin/sh\nexit 0\n' > "$tmp/iso-root/usr/bin/os-prober"
chmod 0755 "$tmp/iso-root/usr/bin/os-prober"
"$ROOT/scripts/stage-iso.sh" "$tmp/iso-root" "$rootfs" >/dev/null
test -x "$tmp/iso-root/usr/lib/ftlinux/bin/ft-installer"
test -x "$tmp/iso-root/usr/lib/ftlinux/gui/ft-installer-gtk.py"
test -x "$tmp/iso-root/usr/lib/ftlinux/scripts/validate-rootfs.py"
test -f "$tmp/iso-root/run/ftlinux/rootfs/etc/os-release"

# No demonstration payload or unverified GRUB OS-entry implementation is shipped.
test ! -e "$ROOT/docs/example-config.json"
test ! -d "$ROOT/examples"
! grep -RniE 'example-config|sample JSON|sample config|detect_other_os|os-prober findings|chainloader entries for other EFI' "$ROOT/bin" "$ROOT/gui" "$ROOT/docs" "$ROOT/README.md"

echo 'Static, architecture-validation and ISO-staging tests passed.'
