#!/bin/bash
# Starts capsule_bridge (Neiry headphones driver) with the right settings for this computer:
#   x86_64 PC : runs directly.
#   ARM64 (Jetson): through box64, with x86-64 GLib/GIO (Ubuntu 22.04, in x86libs/) EMULATED together with Neiry's
#   library. box64's pass-through of GLib to the native ARM GLib cannot handle GDBusObjectProxy (seen 2 Nov 2026:
#   the Bluetooth search hung after "AutoBridge GTK Class ... GDBusObjectProxy").
D="$(cd "$(dirname "$0")" && pwd)"
if [ "$(uname -m)" = "x86_64" ]; then
    exec "$D/capsule_bridge" "$@"
fi
command -v box64 >/dev/null 2>&1 || { echo "[bridge] box64 is not installed: run install_box64.sh" >&2; exit 1; }
mkdir -p "$D/x86libs/gio-modules"
export BOX64_LD_LIBRARY_PATH="$D/x86libs:$D"
export BOX64_EMULATED_LIBS="libglib-2.0.so.0:libgobject-2.0.so.0:libgio-2.0.so.0:libgmodule-2.0.so.0:libffi.so.8:libpcre.so.3:libmount.so.1:libblkid.so.1:libselinux.so.1:libpcre2-8.so.0:libz.so.1"
export BOX64_NOGTK=1
export GIO_MODULE_DIR="$D/x86libs/gio-modules" GIO_USE_VFS=local GSETTINGS_BACKEND=memory
exec box64 "$D/capsule_bridge" "$@"
