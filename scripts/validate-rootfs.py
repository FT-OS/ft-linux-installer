#!/usr/bin/env python3
"""Validate that a prepared FT Linux root filesystem is installable on x86_64."""
from __future__ import annotations

import argparse
import os
import platform
import re
import struct
import subprocess
import sys
from pathlib import Path, PurePosixPath

EM_X86_64 = 62


class ValidationError(Exception):
    pass


def resolve_inside(root: Path, absolute_path: str) -> Path:
    """Resolve symlinks without allowing absolute links to escape the rootfs."""
    if not absolute_path.startswith("/") or "\x00" in absolute_path:
        raise ValidationError(f"Invalid rootfs path: {absolute_path}")
    pending = list(PurePosixPath(absolute_path).parts[1:])
    resolved: list[str] = []
    symlink_hops = 0
    while pending:
        part = pending.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            if not resolved:
                raise ValidationError(f"Path escapes the root filesystem: {absolute_path}")
            resolved.pop()
            continue
        candidate = root.joinpath(*resolved, part)
        if not candidate.exists() and not candidate.is_symlink():
            raise ValidationError(f"Required rootfs path is missing: {absolute_path}")
        if candidate.is_symlink():
            symlink_hops += 1
            if symlink_hops > 40:
                raise ValidationError(f"Too many symlinks resolving {absolute_path}")
            target = os.readlink(candidate)
            target_parts = list(PurePosixPath(target).parts)
            if target.startswith("/"):
                resolved = []
                target_parts = target_parts[1:]
            pending = target_parts + pending
        else:
            resolved.append(part)
    result = root.joinpath(*resolved)
    try:
        result.relative_to(root)
    except ValueError as exc:
        raise ValidationError(f"Path escapes the root filesystem: {absolute_path}") from exc
    if not result.exists():
        raise ValidationError(f"Required rootfs path is missing: {absolute_path}")
    return result


def assert_x86_64_elf(path: Path, description: str) -> None:
    try:
        with path.open("rb") as stream:
            header = stream.read(64)
    except OSError as exc:
        raise ValidationError(f"Cannot read {description}: {exc}") from exc
    if len(header) < 20 or header[:4] != b"\x7fELF":
        raise ValidationError(f"{description} is not an ELF executable: {path}")
    elf_class = header[4]
    data_encoding = header[5]
    if elf_class != 2:
        raise ValidationError(f"{description} must be ELF64: {path}")
    if data_encoding == 1:
        machine = struct.unpack_from("<H", header, 18)[0]
    elif data_encoding == 2:
        machine = struct.unpack_from(">H", header, 18)[0]
    else:
        raise ValidationError(f"{description} has an invalid ELF byte order: {path}")
    if machine != EM_X86_64:
        raise ValidationError(f"{description} is not x86_64 (ELF machine {machine}): {path}")


def validate_x86_64_kernel(path: Path) -> None:
    """Recognize an x86 Linux boot-protocol image, x86_64 PE image, or x86_64 ELF kernel."""
    try:
        with path.open("rb") as stream:
            header = stream.read(4096)
    except OSError as exc:
        raise ValidationError(f"Cannot read installed kernel image {path}: {exc}") from exc

    if header.startswith(b"\x7fELF"):
        assert_x86_64_elf(path, "Installed kernel image")
        return

    # x86 bzImage carries the Linux boot protocol signature at offset 0x202.
    if len(header) >= 0x206 and header[0x202:0x206] == b"HdrS":
        return

    # EFI-stub kernel images are PE/COFF executables with AMD64 machine type 0x8664.
    if len(header) >= 0x40 and header[:2] == b"MZ":
        pe_offset = struct.unpack_from("<I", header, 0x3C)[0]
        if pe_offset + 6 <= len(header) and header[pe_offset:pe_offset + 4] == b"PE\0\0":
            machine = struct.unpack_from("<H", header, pe_offset + 4)[0]
            if machine == 0x8664:
                return
            raise ValidationError(f"Installed PE kernel is not x86_64 (machine 0x{machine:04x}): {path}")

    raise ValidationError(
        f"Cannot verify that the installed kernel image is an x86 boot-protocol or x86_64 PE/ELF image: {path}"
    )


def executable(root: Path, paths: list[str], label: str) -> Path:
    errors: list[str] = []
    for item in paths:
        try:
            resolved = resolve_inside(root, item)
            if resolved.is_file() and os.access(resolved, os.X_OK):
                return resolved
            errors.append(f"{item} is not executable")
        except ValidationError as exc:
            errors.append(str(exc))
    raise ValidationError(f"FT Linux rootfs is missing executable {label}: {'; '.join(errors)}")


def validate_runtime_program(root: Path, path: Path, label: str) -> None:
    """Ensure the init program is either x86_64 ELF or a script with an x86_64 interpreter."""
    try:
        with path.open("rb") as stream:
            header = stream.read(256)
    except OSError as exc:
        raise ValidationError(f"Cannot read {label}: {exc}") from exc
    if header.startswith(b"\x7fELF"):
        assert_x86_64_elf(path, label)
        return
    if not header.startswith(b"#!"):
        raise ValidationError(f"{label} must be an x86_64 ELF executable or a script with an x86_64 interpreter")
    first_line = header.splitlines()[0][2:].decode("utf-8", errors="strict").strip()
    interpreter = first_line.split()[0] if first_line else ""
    if not interpreter.startswith("/"):
        raise ValidationError(f"{label} has an invalid script interpreter")
    interpreter_path = resolve_inside(root, interpreter)
    assert_x86_64_elf(interpreter_path, f"{label} interpreter")


def probe_chroot_program(root: Path, program: Path, label: str, option: str) -> None:
    """Run a harmless help/version query to catch missing runtime dependencies pre-install."""
    if os.geteuid() != 0:
        raise ValidationError("Runtime probing requires root privileges")
    relative = program.relative_to(root).as_posix()
    command = ["chroot", str(root), f"/{relative}", option]
    try:
        result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=12, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValidationError(f"Could not runtime-check {label}: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        message = detail[0] if detail else f"exit status {result.returncode}"
        raise ValidationError(f"{label} failed its pre-install runtime check: {message}")


def validate(args: argparse.Namespace) -> None:
    root = Path(args.rootfs).resolve(strict=True)
    if not root.is_dir():
        raise ValidationError("The FT Linux rootfs must be a directory")

    os_release = root / "etc/os-release"
    if not os_release.is_file():
        raise ValidationError("FT Linux rootfs must contain /etc/os-release")
    contents = os_release.read_text(encoding="utf-8", errors="strict")
    match = re.search(r"^ID=(?:\"([^\"]+)\"|([^\s#]+))\s*$", contents, re.MULTILINE)
    os_id = (match.group(1) or match.group(2)) if match else ""
    if os_id != "ftlinux":
        raise ValidationError("Rootfs identity mismatch: /etc/os-release must declare ID=ftlinux")

    timezone_dir = root / "usr/share/zoneinfo"
    if not timezone_dir.is_dir():
        raise ValidationError("FT Linux rootfs must include /usr/share/zoneinfo")

    shell = executable(root, [args.shell], "the selected login shell")
    assert_x86_64_elf(shell, "Selected login shell")

    account_programs: list[tuple[str, Path, str]] = []
    for name in ("useradd", "groupadd", "chpasswd", "passwd"):
        account_programs.append((name, executable(
            root,
            [f"/usr/sbin/{name}", f"/sbin/{name}", f"/usr/bin/{name}", f"/bin/{name}"],
            name,
        ), "--help"))
    for account_file in ("/etc/passwd", "/etc/shadow", "/etc/group", "/etc/gshadow"):
        resolve_inside(root, account_file)

    init_program = executable(root, ["/sbin/init", "/usr/sbin/init"], "system init")
    validate_runtime_program(root, init_program, "System init")

    boot = root / "boot"
    if not boot.is_dir():
        raise ValidationError("FT Linux rootfs must contain /boot")
    kernels = sorted(
        [p for p in boot.iterdir() if p.is_file() and (p.name.startswith("vmlinuz") or p.name.startswith("kernel-")) and re.fullmatch(r"[A-Za-z0-9._+-]+", p.name)],
        key=lambda p: p.name,
    )
    if not kernels:
        raise ValidationError("FT Linux rootfs must contain an installed kernel in /boot")
    for kernel in kernels:
        validate_x86_64_kernel(kernel)

    # Pair each boot image with its release-specific config. A generic /boot/config
    # is accepted only for a single installed kernel, so an unrelated config cannot
    # accidentally certify the image selected by GRUB.
    config_texts: list[str] = []
    for kernel in kernels:
        if kernel.name.startswith("vmlinuz-"):
            release = kernel.name.removeprefix("vmlinuz-")
        elif kernel.name.startswith("kernel-"):
            release = kernel.name.removeprefix("kernel-")
        else:
            release = ""
        config_path = boot / f"config-{release}" if release else boot / "config"
        if not config_path.is_file() and len(kernels) == 1 and (boot / "config").is_file():
            config_path = boot / "config"
        if not config_path.is_file():
            raise ValidationError(
                f"Kernel {kernel.name} has no matching /boot/config-{release or 'file'} configuration"
            )
        text = config_path.read_text(encoding="utf-8", errors="replace")
        if not (
            re.search(r"^CONFIG_X86_64=y$", text, re.MULTILINE)
            and re.search(r"^CONFIG_64BIT=y$", text, re.MULTILINE)
        ):
            raise ValidationError(f"Kernel configuration {config_path.name} does not declare CONFIG_X86_64=y and CONFIG_64BIT=y")
        required_fs_config = "CONFIG_BTRFS_FS=y" if args.filesystem == "btrfs" else "CONFIG_EXT4_FS=y"
        if not re.search(rf"^{re.escape(required_fs_config)}$", text, re.MULTILINE):
            raise ValidationError(
                f"Kernel configuration {config_path.name} must declare {required_fs_config} built in. "
                "This installer does not assume an initramfs contains the root filesystem driver."
            )
        if args.boot_mode == "uefi":
            required_efi = ("CONFIG_EFI=y", "CONFIG_EFI_STUB=y")
            if not all(re.search(rf"^{re.escape(symbol)}$", text, re.MULTILINE) for symbol in required_efi):
                raise ValidationError(
                    f"UEFI installation requires CONFIG_EFI=y and CONFIG_EFI_STUB=y in {config_path.name}"
                )
        config_texts.append(text)

    sudo_programs: list[tuple[str, Path, str]] = []
    if args.enable_sudo:
        sudo_programs.append(("sudo", executable(root, ["/usr/bin/sudo", "/bin/sudo"], "sudo"), "--version"))
        sudo_programs.append(("visudo", executable(root, ["/usr/sbin/visudo", "/sbin/visudo", "/usr/bin/visudo"], "visudo"), "--version"))

    grub_programs: list[tuple[str, Path, str]] = []
    if args.grub_target != "none":
        grub_programs.extend([
            ("grub-install", executable(root, ["/usr/sbin/grub-install", "/sbin/grub-install", "/usr/bin/grub-install"], "grub-install"), "--version"),
            ("grub-script-check", executable(root, ["/usr/bin/grub-script-check", "/usr/sbin/grub-script-check"], "grub-script-check"), "--version"),
            ("grub-probe", executable(root, ["/usr/sbin/grub-probe", "/usr/bin/grub-probe"], "grub-probe"), "--version"),
            ("grub-mkimage", executable(root, ["/usr/bin/grub-mkimage", "/usr/sbin/grub-mkimage"], "grub-mkimage"), "--version"),
            ("grub-mkrelpath", executable(root, ["/usr/bin/grub-mkrelpath", "/usr/sbin/grub-mkrelpath"], "grub-mkrelpath"), "--version"),
            ("grub-file", executable(root, ["/usr/bin/grub-file", "/usr/sbin/grub-file"], "grub-file"), "--version"),
        ])
        if args.grub_target == "i386-pc":
            grub_programs.append(("grub-bios-setup", executable(root, ["/usr/sbin/grub-bios-setup", "/usr/bin/grub-bios-setup"], "grub-bios-setup"), "--version"))
        module_dir = root / "usr/lib/grub" / args.grub_target
        if not module_dir.is_dir():
            raise ValidationError(f"GRUB platform module directory is missing: /usr/lib/grub/{args.grub_target}")
        required_modules = {"part_gpt.mod", "part_msdos.mod", "ext2.mod", "fat.mod", "normal.mod", "linux.mod", "search_fs_uuid.mod"}
        if args.filesystem == "btrfs":
            required_modules.add("btrfs.mod")
        missing = sorted(module for module in required_modules if not (module_dir / module).is_file())
        if missing:
            raise ValidationError(f"GRUB {args.grub_target} modules are missing: {', '.join(missing)}")
        if args.efi_mode == "nvram":
            grub_programs.append(("efibootmgr", executable(root, ["/usr/sbin/efibootmgr", "/sbin/efibootmgr", "/usr/bin/efibootmgr"], "efibootmgr"), "--version"))

    if args.probe_runtime:
        for label, program, option in account_programs + sudo_programs + grub_programs:
            probe_chroot_program(root, program, label, option)

    print("FT Linux rootfs validation passed: x86_64 init, kernel, root filesystem support and selected tools are present.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rootfs", required=True)
    parser.add_argument("--shell", default="/bin/bash")
    parser.add_argument("--grub-target", choices=("none", "x86_64-efi", "i386-pc"), default="none")
    parser.add_argument("--filesystem", choices=("btrfs", "ext4"), default="btrfs")
    parser.add_argument("--boot-mode", choices=("any", "uefi", "bios"), default="any")
    parser.add_argument("--efi-mode", choices=("none", "nvram", "fallback"), default="none")
    parser.add_argument("--enable-sudo", action="store_true")
    parser.add_argument("--probe-runtime", action="store_true")
    args = parser.parse_args()
    try:
        if platform.machine() != "x86_64":
            raise ValidationError(f"This validator runs on x86_64 hosts only, not {platform.machine()}")
        validate(args)
    except (OSError, ValidationError) as exc:
        print(f"Rootfs validation failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
