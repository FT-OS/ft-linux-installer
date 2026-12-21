#!/usr/bin/env python3
"""GTK4 frontend for the FT Linux Bash installer."""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "bin" / "ft-installer"


class CalamaresDiskCard(Gtk.Frame):
    """A Calamares-styled disk card showing disk and partitions."""
    
    def __init__(self, disk_path: str, size: str, model: str, partitions: list[dict], is_selected: bool = False):
        super().__init__()
        self.disk_path = disk_path
        
        self.set_margin_top(8)
        self.set_margin_bottom(8)
        self.set_margin_start(8)
        self.set_margin_end(8)
        self.add_css_class("calamares-disk-card")
        
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        content.set_margin_top(12)
        content.set_margin_bottom(12)
        content.set_margin_start(16)
        content.set_margin_end(16)
        
        # Header with disk name and selection button
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        
        # Use Button styled as radio button
        self.radio = Gtk.Button()
        self.radio.set_label(f"{disk_path} — {size}" + (f"  ({model})" if model else ""))
        self.radio.add_css_class("disk-select")
        if is_selected:
            self.radio.add_css_class("selected")
        header.append(self.radio)
        
        content.append(header)
        
        # Partition visualization area
        if partitions:
            part_list = Gtk.ListBox()
            part_list.set_selection_follows_focus(False)
            for part in partitions:
                part_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                
                icon_label = Gtk.Label()
                icon_label.add_css_class("partition-icon")
                
                info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                name_label = Gtk.Label(label=f"{part.get('path', '')} — {part.get('size', '')}")
                name_label.add_css_class("dim-label")
                name_label.set_xalign(0)
                
                type_label = Gtk.Label(label=part.get('fstype', 'unknown'))
                type_label.add_css_class("dim-label")
                type_label.set_xalign(0)
                
                info.append(name_label)
                info.append(type_label)
                
                part_row.append(icon_label)
                part_row.append(info)
                part_row.set_margin_top(4)
                
                part_list.add(part_row)
            content.append(part_list)
        else:
            no_parts = Gtk.Label(label="No partitions detected")
            no_parts.add_css_class("dim-label")
            content.append(no_parts)
        
        self.set_child(content)
    
    def get_is_selected(self) -> bool:
        return self.radio.get_css_classes() and "selected" in self.radio.get_css_classes()
    
    def set_selected(self, selected: bool) -> None:
        classes = list(self.radio.get_css_classes())
        if selected and "selected" not in classes:
            classes.append("selected")
        elif not selected and "selected" in classes:
            classes.remove("selected")
        self.radio.set_css_classes(classes)



class CalamaresCard(Gtk.Frame):
    """A Calamares-styled card frame with header and content area."""
    
    def __init__(self, title: str, subtitle: str = "", margin: int = 12):
        super().__init__()
        self.set_margin_top(margin)
        self.set_margin_bottom(margin)
        self.set_margin_start(margin)
        self.set_margin_end(margin)
        self.add_css_class("calamares-card")
        
        # Card content area
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.set_margin_start(16)
        content.set_margin_end(16)
        content.set_margin_top(12)
        content.set_margin_bottom(12)
        self.set_child(content)
        
        # Card header with title
        if title:
            header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            header.set_margin_bottom(6)
            
            icon = Gtk.Label()
            icon.add_css_class("icon-information")
            title_label = Gtk.Label(label=title)
            title_label.add_css_class("heading-5")
            title_label.set_xalign(0)
            
            header.append(icon)
            header.append(title_label)
            content.append(header)
        
        if subtitle:
            subtitle_label = Gtk.Label(label=subtitle)
            subtitle_label.add_css_class("dim-label")
            subtitle_label.set_xalign(0)
            content.append(subtitle_label)


def detect_boot_mode() -> str:
    return "uefi" if Path("/sys/firmware/efi").is_dir() else "bios"


def current_timezone() -> str:
    tz_file = Path("/etc/timezone")
    if tz_file.exists():
        value = tz_file.read_text(errors="ignore").strip()
        if value:
            return value
    try:
        link = os.path.realpath("/etc/localtime")
        marker = "/zoneinfo/"
        if marker in link:
            return link.split(marker, 1)[1]
    except OSError:
        pass
    return "UTC"


def scan_block_devices() -> tuple[list[str], list[str], list[str], str]:
    """Return disk, partition, ESP, and human-readable lsblk summary lists."""
    try:
        raw = subprocess.check_output(
            ["lsblk", "-J", "-b", "-o", "PATH,NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS,MODEL,PARTTYPE"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        data = json.loads(raw)
    except (OSError, subprocess.CalledProcessError, json.JSONDecodeError):
        return [], [], [], "Could not query lsblk. You can still type device paths manually."

    disks: list[str] = []
    partitions: list[str] = []
    esps: list[str] = []
    lines: list[str] = []

    def walk(node: dict) -> None:
        typ = node.get("type", "")
        path = node.get("path") or ("/dev/" + node.get("name", ""))
        size = int(node.get("size") or 0)
        size_text = f"{size / (1024**3):.1f} GiB" if size >= 1024**3 else f"{size / (1024**2):.0f} MiB"
        model = (node.get("model") or "").strip()
        fs = node.get("fstype") or "unknown"
        mps = node.get("mountpoints") or []
        if isinstance(mps, str):
            mps = [mps]
        mounted = ",".join(str(m) for m in mps if m) or "not mounted"
        if typ == "disk":
            disks.append(f"{path} — {size_text}" + (f" — {model}" if model else ""))
            lines.append(f"DISK  {path}  {size_text}  {model}  [{mounted}]")
        elif typ == "part":
            partitions.append(f"{path} — {size_text} — {fs}")
            parttype = (node.get("parttype") or "").lower()
            if fs == "vfat" or parttype == "c12a7328-f81f-11d2-ba4b-00a0c93ec93b":
                esps.append(f"{path} — {size_text} — {fs}")
            lines.append(f"PART  {path}  {size_text}  {fs}  [{mounted}]")
        for child in node.get("children") or []:
            walk(child)

    for dev in data.get("blockdevices", []):
        walk(dev)
    summary = "\n".join(lines) if lines else "No block devices found."
    return disks, partitions, esps, summary


def dropdown(items: list[str], selected: int = 0) -> Gtk.DropDown:
    model = Gtk.StringList.new(items or ["(no devices found)"])
    widget = Gtk.DropDown.new(model, None)
    widget.set_selected(max(0, min(selected, len(items) - 1)) if items else 0)
    return widget


def selected_text(widget: Gtk.DropDown) -> str:
    item = widget.get_selected_item()
    return item.get_string() if item else ""


def device_from_choice(value: str) -> str:
    if not value or value.startswith("(") or value.strip() == "None":
        return ""
    return value.split(" — ", 1)[0].strip()


class FTInstaller(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(application_id="org.ftlinux.Installer")
        self.window: Gtk.ApplicationWindow | None = None
        self.log_buffer: Gtk.TextBuffer | None = None
        self.install_button: Gtk.Button | None = None
        self.dry_button: Gtk.Button | None = None
        self.status_label: Gtk.Label | None = None
        self.running = False
        self.config_path: str | None = None
        self.disks, self.partitions, self.esps, self.device_summary = scan_block_devices()
        self.boot_mode = detect_boot_mode()

    def do_activate(self) -> None:
        if self.window:
            self.window.present()
            return
        self.window = Gtk.ApplicationWindow(application=self, title="FT Linux Installer")
        self.window.set_default_size(980, 760)
        self.window.set_resizable(True)
        self.window.connect("close-request", self.on_close_request)

        # Main container with Calamares-style spacing
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        outer.set_margin_top(14)
        outer.set_margin_bottom(14)
        outer.set_margin_start(14)
        outer.set_margin_end(14)
        self.window.set_child(outer)

        # Header
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        title = Gtk.Label(label="FT Linux Installer")
        title.add_css_class("title-1")
        title.set_halign(Gtk.Align.START)
        subtitle = Gtk.Label(label=f"x86_64 live installer · {self.boot_mode.upper()} boot detected")
        subtitle.add_css_class("dim-label")
        subtitle.set_halign(Gtk.Align.START)
        header.append(title)
        header.append(subtitle)
        outer.append(header)

        # Content area with notebook pages wrapped in cards
        self.notebook = Gtk.Notebook()
        self.notebook.set_vexpand(True)
        outer.append(self.notebook)

        # Build all pages and initialize UI state
        self._build_storage_page()
        self._build_system_page()
        self._build_boot_page()
        self._build_review_page()
        
        # Initialize UI state based on default selections
        self._on_mode_changed(None)
        self._on_fs_changed(None)

        # Action bar
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.END)
        actions.set_margin_top(10)
        actions.set_margin_bottom(14)
        actions.set_margin_start(14)
        actions.set_margin_end(14)
        
        self.status_label = Gtk.Label(label="Review every device path before installing.")
        self.status_label.add_css_class("dim-label")
        self.status_label.set_halign(Gtk.Align.START)
        
        self.dry_button = Gtk.Button(label="Validate / Dry Run")
        self.dry_button.connect("clicked", self.on_dry_run)
        self.dry_button.set_margin_start(8)
        
        self.install_button = Gtk.Button(label="Install FT Linux")
        self.install_button.add_css_class("suggested-action")
        self.install_button.connect("clicked", self.on_install)
        self.install_button.set_margin_start(8)
        
        actions.append(self.status_label)
        actions.append(self.dry_button)
        actions.append(self.install_button)
        outer.append(actions)

        self.window.present()

    def on_close_request(self, _window: Gtk.Window) -> bool:
        if self.running:
            self._show_message(
                "Installation is running",
                "The installer window cannot close while storage or bootloader operations are active.",
                Gtk.MessageType.WARNING,
            )
            return True
        return False

    def _page(self, title: str) -> tuple[Gtk.Grid, Gtk.ScrolledWindow]:
        grid = Gtk.Grid(column_spacing=14, row_spacing=10)
        grid.set_margin_top(14)
        grid.set_margin_bottom(14)
        grid.set_margin_start(14)
        grid.set_margin_end(14)
        grid.set_column_homogeneous(False)
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroll.set_child(grid)
        self.notebook.append_page(scroll, Gtk.Label(label=title))
        return grid, scroll

    def _add(self, grid: Gtk.Grid, row: int, label: str, widget: Gtk.Widget, hint: str | None = None) -> None:
        name = Gtk.Label(label=label)
        name.set_halign(Gtk.Align.START)
        name.set_valign(Gtk.Align.CENTER)
        grid.attach(name, 0, row, 1, 1)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        box.set_hexpand(True)
        box.append(widget)
        if hint:
            help_label = Gtk.Label(label=hint)
            help_label.set_halign(Gtk.Align.START)
            help_label.set_wrap(True)
            help_label.add_css_class("dim-label")
            box.append(help_label)
        grid.attach(box, 1, row, 1, 1)

    def _entry(self, value: str = "", placeholder: str = "", secret: bool = False) -> Gtk.Entry:
        widget = Gtk.Entry()
        widget.set_text(value)
        widget.set_placeholder_text(placeholder)
        widget.set_visibility(not secret)
        widget.set_hexpand(True)
        return widget

    def _build_storage_page(self) -> None:
        grid, _ = self._page("Storage")
        row = 0
        self.mode_dd = dropdown([
            "Alongside / manual — preserve partition table",
            "Full disk — erase selected disk and create GPT",
        ])
        # Track mode changes and adapt UI dynamically
        self.mode_dd.connect("activate", self._on_mode_changed)
        self._add(grid, row, "Installation mode", self.mode_dd,
                  "Alongside mode uses a prepared root partition and an existing EFI System Partition. It does not resize another OS partition.")
        row += 1

        self.disk_dd = dropdown(self.disks)
        self._add(grid, row, "Disk / GRUB target", self.disk_dd, "For full-disk mode this disk is erased. In manual mode it is only the GRUB installation target.")
        row += 1
        self.root_dd = dropdown(self.partitions)
        self._add(grid, row, "Root partition", self.root_dd, "Used in alongside/manual mode. In full-disk mode the installer creates it.")
        row += 1
        self.efi_dd = dropdown(["None"] + self.esps, 1 if self.esps else 0)
        self._add(grid, row, "EFI System Partition", self.efi_dd, "Required for UEFI GRUB. Existing ESPs are preserved by default; do not format an ESP shared with another OS.")
        row += 1
        self.swap_dd = dropdown(["None"] + self.partitions)
        self._add(grid, row, "Optional swap partition", self.swap_dd, "Choose None to install without swap. In full-disk mode use the swap-size option below instead.")
        row += 1
        self.fs_dd = dropdown(["Btrfs", "ext4"])
        self.fs_dd.connect("activate", self._on_fs_changed)
        self._add(grid, row, "Root filesystem", self.fs_dd)
        row += 1
        self.format_root_cb = Gtk.CheckButton(label="Format root partition before installation")
        self.format_root_cb.set_active(True)
        grid.attach(self.format_root_cb, 1, row, 1, 1)
        row += 1
        self.root_confirm = self._entry(placeholder="Type the exact root partition path to confirm formatting")
        self._add(grid, row, "Root format confirmation", self.root_confirm)
        row += 1
        self.format_efi_cb = Gtk.CheckButton(label="Format the selected EFI partition (erases its contents)")
        self.format_efi_cb.set_active(False)
        grid.attach(self.format_efi_cb, 1, row, 1, 1)
        row += 1
        self.efi_confirm = self._entry(placeholder="Type the exact EFI partition path if formatting")
        self._add(grid, row, "EFI format confirmation", self.efi_confirm)
        row += 1
        self.format_swap_cb = Gtk.CheckButton(label="Create a new swap signature on selected swap partition")
        self.format_swap_cb.set_active(True)
        grid.attach(self.format_swap_cb, 1, row, 1, 1)
        row += 1
        self.swap_confirm = self._entry(placeholder="Type the exact swap partition path if formatting")
        self._add(grid, row, "Swap format confirmation", self.swap_confirm)
        row += 1
        self.full_swap_cb = Gtk.CheckButton(label="Create an optional swap partition in full-disk mode")
        self.full_swap_cb.set_active(False)
        grid.attach(self.full_swap_cb, 1, row, 1, 1)
        row += 1
        self.swap_size = self._entry("8192", "Size in MiB")
        self._add(grid, row, "Full-disk swap size (MiB)", self.swap_size)
        row += 1
        self.btrfs_subvol_cb = Gtk.CheckButton(label="Create Btrfs subvolumes")
        self.btrfs_subvol_cb.set_active(True)
        grid.attach(self.btrfs_subvol_cb, 1, row, 1, 1)
        row += 1
        self.btrfs_layout = self._entry("@,@home,@var,@var_log,@var_cache,@snapshots")
        self._add(grid, row, "Btrfs subvolume names", self.btrfs_layout,
                  "Comma-separated supported names. @ is required. Parent mount points are mounted before nested ones.")
        row += 1
        self.btrfs_opts = self._entry("noatime,compress=zstd:3,space_cache=v2")
        self._add(grid, row, "Btrfs mount options", self.btrfs_opts, "Advanced mount options for Btrfs.")
        row += 1
        self.ext4_opts = self._entry("defaults,noatime")
        self._add(grid, row, "ext4 mount options", self.ext4_opts, "Advanced mount options for ext4.")
        row += 1
        self.rootfs_source = self._entry("/run/ftlinux/rootfs", "Absolute path to the prepared FT Linux rootfs directory")
        self._add(grid, row, "FT Linux rootfs payload", self.rootfs_source,
                  "The ISO must contain the completed x86_64 FT Linux root filesystem at this path.")
        row += 1
        self.erase_confirm = self._entry(placeholder="Type the exact whole-disk path to confirm full-disk erasure")
        self._add(grid, row, "Full-disk erase confirmation", self.erase_confirm)
        row += 1

        refresh = Gtk.Button(label="Refresh detected storage devices")
        refresh.connect("clicked", self.on_refresh_devices)
        grid.attach(refresh, 1, row, 1, 1)
        row += 1
        summary = Gtk.Label(label=self.device_summary)
        summary.set_halign(Gtk.Align.START)
        summary.set_wrap(True)
        summary.add_css_class("monospace")
        self.device_summary_label = summary
        grid.attach(summary, 0, row, 2, 1)

    def _build_system_page(self) -> None:
        grid, _ = self._page("System & User")
        row = 0
        self.hostname = self._entry("ftlinux")
        self._add(grid, row, "Hostname", self.hostname)
        row += 1
        self.username = self._entry("user")
        self._add(grid, row, "Username", self.username)
        row += 1
        self.user_full_name = self._entry(placeholder="Optional display name")
        self._add(grid, row, "Full name / GECOS", self.user_full_name)
        row += 1
        self.user_uid = self._entry(placeholder="Optional numeric UID")
        self._add(grid, row, "User ID (UID)", self.user_uid)
        row += 1
        self.user_home = self._entry(placeholder="Default: /home/username")
        self._add(grid, row, "Home directory", self.user_home)
        row += 1
        self.user_password = self._entry(placeholder="Required for the new user", secret=True)
        self._add(grid, row, "User password", self.user_password)
        row += 1
        self.root_password = self._entry(placeholder="Optional: set the root password", secret=True)
        self._add(grid, row, "Root password", self.root_password,
                  "Leave blank to retain the root account state from the rootfs, or select Lock root account.")
        row += 1
        self.lock_root_cb = Gtk.CheckButton(label="Lock the root password account")
        self.lock_root_cb.set_active(False)
        grid.attach(self.lock_root_cb, 1, row, 1, 1)
        row += 1
        self.sudo_cb = Gtk.CheckButton(label="Give this user administrator access through the wheel group and sudoers")
        self.sudo_cb.set_active(True)
        grid.attach(self.sudo_cb, 1, row, 1, 1)
        row += 1
        self.groups = self._entry("wheel,audio,video,storage,optical,input,lp,network")
        self._add(grid, row, "Additional groups", self.groups, "Comma-separated. Missing groups are created in the target system.")
        row += 1
        self.shell = self._entry("/bin/bash")
        self._add(grid, row, "Login shell path", self.shell, "Any executable shell present in the FT Linux rootfs payload can be selected.")
        row += 1
        self.timezone = self._entry(current_timezone())
        self._add(grid, row, "Timezone", self.timezone, "The selected timezone must exist under /usr/share/zoneinfo in the FT Linux rootfs.")
        row += 1
        self.locale = self._entry("en_US.UTF-8")
        self._add(grid, row, "Locale", self.locale)
        row += 1
        self.keymap = self._entry("us")
        self._add(grid, row, "Console keyboard layout", self.keymap)
        row += 1
        self.keyboard_variant = self._entry(placeholder="Optional keyboard variant")
        self._add(grid, row, "Keyboard variant", self.keyboard_variant)

    def _build_boot_page(self) -> None:
        grid, _ = self._page("Bootloader")
        row = 0
        os_note = Gtk.Label(label="Operating-system discovery is read-only. It reports detected systems but does not edit their boot files or generate unverified GRUB entries.")
        os_note.set_halign(Gtk.Align.START)
        os_note.set_wrap(True)
        grid.attach(os_note, 1, row, 1, 1)
        row += 1
        if self.boot_mode == "uefi":
            grub_choices = ["Install UEFI GRUB and create firmware entry", "Install UEFI fallback loader (no NVRAM update)", "Skip GRUB installation"]
        else:
            grub_choices = ["Install BIOS GRUB to selected disk", "Skip GRUB installation"]
        self.grub_dd = dropdown(grub_choices)
        self._add(grid, row, "GRUB behavior", self.grub_dd,
                  "UEFI normal mode uses an FT Linux-specific EFI directory. Fallback mode writes the standard EFI/BOOT path; existing fallback content is backed up first.")
        row += 1
        self.grub_timeout = self._entry("5")
        self._add(grid, row, "GRUB timeout (seconds)", self.grub_timeout)
        row += 1
        self.kernel_parameters = self._entry(placeholder="Optional extra Linux kernel parameters")
        self._add(grid, row, "Kernel command line", self.kernel_parameters)
        row += 1

        self.os_detection_label = Gtk.Label(label="No read-only operating-system scan has been run.")
        self.os_detection_label.set_halign(Gtk.Align.START)
        self.os_detection_label.set_wrap(True)
        self.os_detection_label.add_css_class("monospace")
        grid.attach(self.os_detection_label, 1, row, 1, 1)
        row += 1
        scan = Gtk.Button(label="Scan for other operating systems")
        scan.connect("clicked", self.on_scan_os)
        scan.set_sensitive(shutil.which("os-prober") is not None)
        if shutil.which("os-prober") is None:
            self.os_detection_label.set_text("Operating-system discovery is unavailable because os-prober is not present in this live ISO.")
        grid.attach(scan, 1, row, 1, 1)

    def _build_review_page(self) -> None:
        grid, _ = self._page("Review & Log")
        intro = Gtk.Label(label="Review the selected disks, format flags, user settings and bootloader mode before installing. The dry run checks basic configuration without writing to the target disk.")
        intro.set_halign(Gtk.Align.START)
        intro.set_wrap(True)
        grid.attach(intro, 0, 0, 2, 1)
        self.review_view = Gtk.TextView()
        self.review_view.set_editable(False)
        self.review_view.set_cursor_visible(False)
        self.review_view.set_monospace(True)
        self.review_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.review_buffer = self.review_view.get_buffer()
        review_scroll = Gtk.ScrolledWindow()
        review_scroll.set_min_content_height(170)
        review_scroll.set_child(self.review_view)
        grid.attach(review_scroll, 0, 1, 2, 1)

        log_title = Gtk.Label(label="Installer output")
        log_title.set_halign(Gtk.Align.START)
        log_title.add_css_class("heading")
        grid.attach(log_title, 0, 2, 2, 1)
        log_view = Gtk.TextView()
        log_view.set_editable(False)
        log_view.set_cursor_visible(False)
        log_view.set_monospace(True)
        self.log_buffer = log_view.get_buffer()
        log_scroll = Gtk.ScrolledWindow()
        log_scroll.set_min_content_height(210)
        log_scroll.set_vexpand(True)
        log_scroll.set_child(log_view)
        grid.attach(log_scroll, 0, 3, 2, 1)

    def on_refresh_devices(self, _button: Gtk.Button) -> None:
        self.disks, self.partitions, self.esps, self.device_summary = scan_block_devices()
        self.disk_dd.set_model(Gtk.StringList.new(self.disks or ["(no devices found)"]))
        self.root_dd.set_model(Gtk.StringList.new(self.partitions or ["(no devices found)"]))
        self.efi_dd.set_model(Gtk.StringList.new(["None"] + self.esps))
        self.swap_dd.set_model(Gtk.StringList.new(["None"] + self.partitions))
        self.efi_dd.set_selected(1 if self.esps else 0)
        self.device_summary_label.set_text(self.device_summary)
        self._set_status("Storage devices refreshed.")

    def on_scan_os(self, _button: Gtk.Button) -> None:
        if not shutil.which("os-prober"):
            self.os_detection_label.set_text("os-prober is not installed in this live ISO. Install it in the ISO to enable operating-system discovery.")
            return
        command = ["os-prober"]
        if os.geteuid() != 0:
            if not shutil.which("pkexec"):
                self.os_detection_label.set_text("OS detection needs root privileges. Run the installer as root or include pkexec and a polkit agent in the live ISO.")
                return
            command = ["pkexec", "os-prober"]
        try:
            proc = subprocess.run(command, text=True, capture_output=True, timeout=45, check=False)
            stdout = (proc.stdout or "").strip()
            stderr = (proc.stderr or "").strip()
            if proc.returncode != 0:
                detail = stderr or stdout or f"exit status {proc.returncode}"
                self.os_detection_label.set_text(f"os-prober failed (status {proc.returncode}):\n{detail}")
            else:
                self.os_detection_label.set_text(stdout or "os-prober did not report another operating system.")
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.os_detection_label.set_text(f"OS scan failed: {exc}")

    def _make_config(self) -> dict:
        mode_text = selected_text(self.mode_dd)
        install_mode = "full_disk" if mode_text.startswith("Full disk") else "alongside"
        fs = "btrfs" if selected_text(self.fs_dd) == "Btrfs" else "ext4"
        grub_text = selected_text(self.grub_dd)
        if "fallback" in grub_text.lower():
            grub_mode = "efi_fallback"
        elif "BIOS GRUB" in grub_text:
            grub_mode = "bios"
        elif "Skip" in grub_text:
            grub_mode = "skip"
        else:
            grub_mode = "uefi_nvram"
        esp_value = device_from_choice(selected_text(self.efi_dd))
        swap_value = device_from_choice(selected_text(self.swap_dd))
        if install_mode == "full_disk":
            root_value = ""
            esp_value = ""  # Backend creates this partition in UEFI mode.
            swap_value = ""
            format_efi = True
            format_swap = True
        else:
            root_value = device_from_choice(selected_text(self.root_dd))
            format_efi = self.format_efi_cb.get_active()
            format_swap = self.format_swap_cb.get_active()
        cfg = {
            "install_mode": install_mode,
            "disk_device": device_from_choice(selected_text(self.disk_dd)),
            "root_device": root_value,
            "efi_device": esp_value,
            "swap_device": swap_value,
            "filesystem": fs,
            "format_root": self.format_root_cb.get_active() if install_mode == "alongside" else True,
            "format_root_confirmation": self.root_confirm.get_text().strip(),
            "format_efi": format_efi,
            "format_efi_confirmation": self.efi_confirm.get_text().strip(),
            "format_swap": format_swap,
            "format_swap_confirmation": self.swap_confirm.get_text().strip(),
            "btrfs_subvolumes": self.btrfs_subvol_cb.get_active() and fs == "btrfs",
            "btrfs_layout": [item.strip() for item in self.btrfs_layout.get_text().split(",") if item.strip()] if self.btrfs_subvol_cb.get_active() and fs == "btrfs" else [],
            "btrfs_mount_options": self.btrfs_opts.get_text().strip(),
            "ext4_mount_options": self.ext4_opts.get_text().strip(),
            "full_disk_swap": self.full_swap_cb.get_active(),
            "swap_size_mib": self.swap_size.get_text().strip(),
            "erase_confirmation": self.erase_confirm.get_text().strip(),
            "rootfs_source": self.rootfs_source.get_text().strip(),
            "hostname": self.hostname.get_text().strip(),
            "username": self.username.get_text().strip(),
            "user_full_name": self.user_full_name.get_text().strip(),
            "user_uid": self.user_uid.get_text().strip(),
            "user_home": self.user_home.get_text().strip(),
            "user_password": self.user_password.get_text(),
            "root_password": self.root_password.get_text(),
            "lock_root": self.lock_root_cb.get_active(),
            "enable_sudo": self.sudo_cb.get_active(),
            "groups": self.groups.get_text().strip(),
            "shell": self.shell.get_text().strip(),
            "timezone": self.timezone.get_text().strip(),
            "locale": self.locale.get_text().strip(),
            "keymap": self.keymap.get_text().strip(),
            "keyboard_variant": self.keyboard_variant.get_text().strip(),
            "grub_mode": grub_mode,
            "grub_timeout": self.grub_timeout.get_text().strip(),
            "kernel_parameters": self.kernel_parameters.get_text().strip(),
        }
        return cfg

    def _validation_error(self, cfg: dict) -> str | None:
        if not cfg["rootfs_source"]:
            return "Select the FT Linux rootfs payload path."
        if cfg["install_mode"] == "full_disk":
            if not cfg["disk_device"]:
                return "Select a whole disk for full-disk installation."
            if cfg["erase_confirmation"] != cfg["disk_device"]:
                return f"To confirm full-disk erasure, type exactly: {cfg['disk_device']}"
        else:
            if not cfg["root_device"]:
                return "Select a root partition for alongside/manual installation."
            if cfg["format_root"] and cfg["format_root_confirmation"] != cfg["root_device"]:
                return f"To confirm formatting, type exactly: {cfg['root_device']}"
            if self.boot_mode == "uefi" and cfg["grub_mode"] != "skip" and not cfg["efi_device"]:
                return "Select an existing EFI System Partition for UEFI GRUB."
            if cfg["format_efi"] and cfg["format_efi_confirmation"] != cfg["efi_device"]:
                return f"To confirm formatting the EFI partition, type exactly: {cfg['efi_device']}"
            if cfg["swap_device"] and cfg["format_swap"] and cfg["format_swap_confirmation"] != cfg["swap_device"]:
                return f"To confirm formatting the swap partition, type exactly: {cfg['swap_device']}"
        if not cfg["username"] or not cfg["user_password"]:
            return "Enter a username and a password for the new user."
        if not cfg["hostname"] or not cfg["timezone"] or not cfg["locale"] or not cfg["keymap"]:
            return "Hostname, timezone, locale and keyboard layout are required."
        if cfg["grub_mode"] == "bios" and not cfg["disk_device"]:
            return "Select the whole disk for BIOS GRUB installation."
        return None

    def _is_config_valid(self, cfg: dict) -> bool:
        """Check if configuration is valid without showing error dialog."""
        return self._validation_error(cfg) is None

    def _enable_buttons(self, cfg: dict | None = None) -> None:
        """Enable/disable action buttons based on config validity.
        
        If cfg is provided, validate it. Otherwise, use stored config.
        """
        if cfg is None:
            cfg = self.config
        if cfg is None or not isinstance(cfg, dict):
            self.install_button.set_sensitive(False)
            self.dry_button.set_sensitive(False)
            return
        valid = self._is_config_valid(cfg)
        if self.install_button:
            self.install_button.set_sensitive(valid)
        if self.dry_button:
            self.dry_button.set_sensitive(valid)

    def _on_mode_changed(self, _widget: Gtk.Widget) -> None:
        """Adapt UI fields based on selected installation mode."""
        mode_text = selected_text(self.mode_dd)
        is_full_disk = mode_text.startswith("Full disk")

        # Show/hide root partition field based on mode
        if self.root_dd:
            self.root_dd.set_sensitive(not is_full_disk)
        # Show/hide format root confirmation based on mode
        if self.root_confirm:
            self.root_confirm.set_sensitive(not is_full_disk and self.format_root_cb.get_active())
        # Show/hide erase confirmation (always visible in full disk, hidden in alongside)
        if self.erase_confirm:
            self.erase_confirm.set_sensitive(is_full_disk)
        # Show/hide full-disk swap size option
        if self.full_swap_cb:
            self.full_swap_cb.set_active(is_full_disk)
        if self.swap_size:
            self.swap_size.set_sensitive(is_full_disk and self.full_swap_cb.get_active())
        # Show/hide format EFI based on mode (EFI device itself changes)
        if self.format_efi_cb:
            self.format_efi_cb.set_active(False)
            self.format_efi_cb.set_sensitive(not is_full_disk)
        if self.efi_confirm:
            self.efi_confirm.set_text("")
            self.efi_confirm.set_sensitive(False)
        # Update labels help text
        if hasattr(self, 'device_summary_label') and self.device_summary_label:
            if is_full_disk:
                self._set_status("Full disk mode: selected disk will be erased and partitioned.")
            else:
                self._set_status("Alongside mode: using existing partitions, select root partition above.")

    def _make_config(self) -> dict:
        """Build configuration dict from UI widgets. Does NOT enable buttons."""
        mode_text = selected_text(self.mode_dd)
        is_full_disk = mode_text.startswith("Full disk")

        # Show/hide root partition field based on mode
        if self.root_dd:
            self.root_dd.set_sensitive(not is_full_disk)
        # Show/hide format root confirmation based on mode
        if self.root_confirm:
            self.root_confirm.set_sensitive(not is_full_disk and self.format_root_cb.get_active())
        # Show/hide erase confirmation (always visible in full disk, hidden in alongside)
        if self.erase_confirm:
            self.erase_confirm.set_sensitive(is_full_disk)
        # Show/hide full-disk swap size option
        if self.full_swap_cb:
            self.full_swap_cb.set_active(is_full_disk)
        if self.swap_size:
            self.swap_size.set_sensitive(is_full_disk and self.full_swap_cb.get_active())
        # Show/hide format EFI based on mode (EFI device itself changes)
        if self.format_efi_cb:
            self.format_efi_cb.set_active(False)
            self.format_efi_cb.set_sensitive(not is_full_disk)
        if self.efi_confirm:
            self.efi_confirm.set_text("")
            self.efi_confirm.set_sensitive(False)
        # Update labels help text
        if hasattr(self, 'device_summary_label') and self.device_summary_label:
            if is_full_disk:
                self._set_status("Full disk mode: selected disk will be erased and partitioned.")
            else:
                self._set_status("Alongside mode: using existing partitions, select root partition above.")

    def _on_fs_changed(self, _widget: Gtk.Widget) -> None:
        """Adapt UI fields based on selected root filesystem type."""
        fs = selected_text(self.fs_dd)
        is_btrfs = fs == "Btrfs"

        # Show/hide Btrfs-specific options
        if self.btrfs_subvol_cb:
            self.btrfs_subvol_cb.set_sensitive(is_btrfs)
        if self.btrfs_layout:
            self.btrfs_layout.set_sensitive(is_btrfs)
        if self.btrfs_opts:
            self.btrfs_opts.set_sensitive(is_btrfs)
        # Show/hide ext4-specific options
        if self.ext4_opts:
            self.ext4_opts.set_sensitive(not is_btrfs)
        # Update status
        if hasattr(self, 'device_summary_label') and self.device_summary_label:
            if is_btrfs:
                self._set_status("Btrfs filesystem: Btrfs subvolume and mount options shown above.")
            else:
                self._set_status("ext4 filesystem: ext4 mount options shown above.")

    def _update_review(self, cfg: dict) -> None:
        safe_cfg = dict(cfg)
        safe_cfg["user_password"] = "[hidden]" if cfg.get("user_password") else ""
        safe_cfg["root_password"] = "[hidden]" if cfg.get("root_password") else ""
        self.review_buffer.set_text(json.dumps(safe_cfg, indent=2))

    def _set_status(self, message: str) -> None:
        if self.status_label:
            self.status_label.set_text(message)

    def _append_log(self, line: str) -> None:
        if self.log_buffer:
            end = self.log_buffer.get_end_iter()
            self.log_buffer.insert(end, line)
            self.log_buffer.insert(self.log_buffer.get_end_iter(), "\n")

    def _run_backend(self, dry_run: bool) -> None:
        cfg = self._make_config()
        error = self._validation_error(cfg)
        if error:
            self._show_message("Configuration needs attention", error, Gtk.MessageType.WARNING)
            return
        if not Path(BACKEND).exists():
            self._show_message("Installer backend not found", f"Expected executable: {BACKEND}", Gtk.MessageType.ERROR)
            return
        self._update_review(cfg)
        fd, path = tempfile.mkstemp(prefix="ftlinux-config-", suffix=".json")
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(cfg, stream, indent=2)
        self.config_path = path

        command = [str(BACKEND), "--config", path]
        if dry_run:
            command.append("--dry-run")
        if os.geteuid() != 0:
            if not shutil.which("pkexec"):
                os.unlink(path)
                self.config_path = None
                self._show_message("Administrator access required", "Run this GTK application as root, or install pkexec in the live ISO.", Gtk.MessageType.ERROR)
                return
            command = ["pkexec"] + command

        self.running = True
        if self.install_button:
            self.install_button.set_sensitive(False)
        if self.dry_button:
            self.dry_button.set_sensitive(False)
        self._set_status("Installer is running…")
        self._append_log("$ " + " ".join(command))
        threading.Thread(target=self._worker, args=(command, path, dry_run), daemon=False).start()

    def _worker(self, command: list[str], config_path: str, dry_run: bool) -> None:
        code = 1
        try:
            proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            assert proc.stdout is not None
            for line in proc.stdout:
                GLib.idle_add(self._append_log, line.rstrip("\n"))
            code = proc.wait()
        except OSError as exc:
            GLib.idle_add(self._append_log, f"Could not start installer: {exc}")
        finally:
            try:
                os.unlink(config_path)
            except OSError:
                pass
            GLib.idle_add(self._finished, code, dry_run)

    def _finished(self, code: int, dry_run: bool) -> bool:
        # The backend keeps a persistent diagnostic log; include its tail in the GUI.
        try:
            with open("/tmp/ft-linux-installer.log", "r", encoding="utf-8", errors="replace") as log_file:
                tail = log_file.readlines()[-120:]
            for line in tail:
                self._append_log(line.rstrip("\n"))
        except OSError:
            pass
        self.running = False
        self.config_path = None
        if self.install_button:
            self.install_button.set_sensitive(True)
        if self.dry_button:
            self.dry_button.set_sensitive(True)
        if code == 0:
            self._set_status("Dry run passed." if dry_run else "Installer completed. Review the log before rebooting.")
            self._append_log("Process finished successfully.")
        else:
            self._set_status(f"Installer exited with status {code}. Review the log.")
            self._append_log(f"Process exited with status {code}.")
        self.notebook.set_current_page(3)
        return False

    def _show_message(self, title: str, message: str, message_type: Gtk.MessageType) -> None:
        dialog = Gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=message_type,
            buttons=Gtk.ButtonsType.OK,
            text=title,
        )
        dialog.set_secondary_text(message)
        dialog.connect("response", lambda dlg, _response: dlg.destroy())
        dialog.present()

    def on_dry_run(self, _button: Gtk.Button) -> None:
        self._run_backend(dry_run=True)

    def on_install(self, _button: Gtk.Button) -> None:
        cfg = self._make_config()
        if cfg["install_mode"] == "full_disk":
            warning = f"This will erase the partition table and data on {cfg['disk_device']}. Continue only after verifying the selected disk and backing up your data."
        else:
            warning = f"Root partition: {cfg['root_device']} (format: {cfg['format_root']}). Existing partitions outside the selections are not resized or formatted."
            if cfg["format_efi"] and cfg["efi_device"]:
                warning += f"\n\nThe EFI partition {cfg['efi_device']} will be formatted, erasing its existing EFI files."
            if cfg["swap_device"] and cfg["format_swap"]:
                warning += f"\n\nThe swap partition {cfg['swap_device']} will be reformatted."
            if cfg["grub_mode"] == "bios":
                warning += f"\n\nBIOS GRUB will write bootloader code to {cfg['disk_device']}, replacing the current boot code on that disk."
            elif cfg["grub_mode"] == "uefi_nvram":
                warning += "\n\nUEFI GRUB will add an FT Linux firmware boot entry and may change the firmware boot order."
            elif cfg["grub_mode"] == "efi_fallback":
                warning += "\n\nUEFI fallback mode writes the standard EFI/BOOT loader path. The existing fallback loader is backed up first."
        dialog = Gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.CANCEL,
            text="Start FT Linux installation?",
        )
        dialog.set_secondary_text(warning)
        dialog.add_button("Install", Gtk.ResponseType.ACCEPT)
        dialog.connect("response", self._confirm_install)
        dialog.present()

    def _confirm_install(self, dialog: Gtk.MessageDialog, response: int) -> None:
        dialog.destroy()
        if response == Gtk.ResponseType.ACCEPT:
            self._run_backend(dry_run=False)


def main() -> int:
    if platform.machine() != "x86_64":
        print(f"Unsupported architecture: {platform.machine()}. FT Linux Installer supports x86_64 only.", file=sys.stderr)
        return 1
    app = FTInstaller()
    return app.run(None)


if __name__ == "__main__":
    raise SystemExit(main())
