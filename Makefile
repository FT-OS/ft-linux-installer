PREFIX ?= /usr
DESTDIR ?=

.PHONY: install check

install:
	@test "$$(uname -m)" = x86_64 || { echo "FT Linux installer supports x86_64 build hosts only." >&2; exit 1; }
	install -d "$(DESTDIR)$(PREFIX)/lib/ftlinux/bin" \
	           "$(DESTDIR)$(PREFIX)/lib/ftlinux/gui" \
	           "$(DESTDIR)$(PREFIX)/lib/ftlinux/scripts" \
	           "$(DESTDIR)$(PREFIX)/share/applications"
	install -m 0755 bin/ft-installer "$(DESTDIR)$(PREFIX)/lib/ftlinux/bin/ft-installer"
	install -m 0755 gui/ft-installer-gtk.py "$(DESTDIR)$(PREFIX)/lib/ftlinux/gui/ft-installer-gtk.py"
	install -m 0755 scripts/validate-rootfs.py "$(DESTDIR)$(PREFIX)/lib/ftlinux/scripts/validate-rootfs.py"
	install -m 0644 share/applications/ft-linux-installer.desktop "$(DESTDIR)$(PREFIX)/share/applications/ft-linux-installer.desktop"

check:
	@test "$$(uname -m)" = x86_64 || { echo "FT Linux installer checks are supported on x86_64 only." >&2; exit 1; }
	bash -n bin/ft-installer
	bash -n scripts/stage-iso.sh
	python3 -c 'from pathlib import Path; [compile(p.read_text(), str(p), "exec") for p in (Path("gui/ft-installer-gtk.py"), Path("scripts/validate-rootfs.py"))]'
	bash tests/test-static.sh
