"""Is the headphones' driver usable on THIS computer? (2026-11-01, for Linux / NVIDIA Jetson.)

Windows: BrainBit's DLL ships with the SDK folder. Linux: BrainBit's libneurosdk2.so must match the processor.
BrainBit publishes it only for x86_64 PCs; a Jetson (aarch64 / ARM64) needs an aarch64 build from BrainBit,
placed in  hardware/eeg_headphones/brain_bit/pyneurosdk2-1.0.15/neurosdk/libs/linux/aarch64/  (or installed in the
system, or pointed to by NEUROSDK2_LIB). This file finds it, reads which processor it was built for (ELF header)
and checks Bluetooth, so the app can say exactly what is missing instead of failing with a cryptic error.
"""
import glob
import os
import platform
import shutil
import struct
import sys
from pathlib import Path

from mibci import config as C

ELF_MACHINE = {0x3E: "x86_64", 0xB7: "aarch64", 0x28: "arm (32-bit)", 0x03: "x86 (32-bit)"}
SYSTEM_DIRS = ["/usr/lib", "/usr/local/lib", "/lib", "/usr/lib/aarch64-linux-gnu", "/usr/lib/x86_64-linux-gnu",
               "/lib/aarch64-linux-gnu", "/lib/x86_64-linux-gnu"]


def machine():
    m = platform.machine().lower()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(m, m)


def lib_dir():
    return Path(C.NEUROSDK_PATH) / "neurosdk" / "libs" / "linux"


def elf_arch(path):
    """Processor a .so was built for, from its ELF header (None if not an ELF file)."""
    try:
        with open(path, "rb") as f:
            h = f.read(20)
    except OSError:
        return None
    if len(h) < 20 or h[:4] != b"\x7fELF":
        return None
    endian = "<" if h[5] == 1 else ">"
    return ELF_MACHINE.get(struct.unpack(endian + "H", h[18:20])[0], f"unknown ({h[18]})")


def find_lib():
    """Same order as the SDK loader: NEUROSDK2_LIB, libs/linux/<machine>/, libs/linux/, then the system."""
    cands = [os.environ.get("NEUROSDK2_LIB"), str(lib_dir() / machine() / "libneurosdk2.so"),
             str(lib_dir() / "libneurosdk2.so")]
    for d in [p for p in os.environ.get("LD_LIBRARY_PATH", "").split(":") if p] + SYSTEM_DIRS:
        cands += sorted(glob.glob(os.path.join(d, "libneurosdk2.so*")))
    return next((c for c in cands if c and Path(c).exists()), None)


def bluetooth():
    """(ok, text) - is there a Bluetooth adapter Linux can use?"""
    hci = sorted(glob.glob("/sys/class/bluetooth/hci*"))
    if not hci:
        return False, "no Bluetooth adapter found (plug in a USB Bluetooth dongle, or enable the built-in one)"
    return True, f"Bluetooth adapter {Path(hci[0]).name}"


def status():
    """dict(ok, problems=[...], info=[...]) for the headphones on this computer."""
    info, problems = [f"computer: {platform.system()} {machine()}, Python {platform.python_version()}"], []
    if not Path(C.NEUROSDK_PATH).exists():
        problems.append(f"headset SDK folder missing: {C.NEUROSDK_PATH} (copy the whole MI_Live folder)")
        return dict(ok=False, problems=problems, info=info)
    if sys.platform == "win32":
        info.append("Windows: BrainBit driver included")
        return dict(ok=True, problems=problems, info=info)
    if not sys.platform.startswith("linux"):
        return dict(ok=True, problems=problems, info=info)
    lib = find_lib()
    if lib is None:
        problems.append(
            f"BrainBit driver libneurosdk2.so for {machine()} not found. "
            + (f"Put the aarch64 build from BrainBit into {lib_dir() / 'aarch64'}"
               if machine() == "aarch64" else
               f"Install BrainBit's package (sudo apt install ./libneurosdk2.deb) or put libneurosdk2.so into "
               f"{lib_dir() / machine()}") + ".")
    else:
        arch = elf_arch(lib)
        info.append(f"driver: {lib} (built for {arch})")
        if arch != machine():
            problems.append(f"the driver {lib} is built for {arch}, but this computer is {machine()}. "
                            + ("BrainBit's public Linux driver is x86_64 only: ask BrainBit for an aarch64 build "
                               "and put it into " + str(lib_dir() / "aarch64") if machine() == "aarch64" else
                               "Get the build for this processor from BrainBit."))
    ok_bt, txt = bluetooth()
    (info if ok_bt else problems).append(txt)
    return dict(ok=not problems, problems=problems, info=info)


def explain(st=None):
    st = st or status()
    return "\n".join(["Headphones on this computer:"] + ["  " + i for i in st["info"]]
                     + ["  PROBLEM: " + p for p in st["problems"]])


def capsule_bridge():
    """(ok, text): Neiry Capsule route - capsule_bridge (x86_64) directly on a PC, through box64 on ARM64."""
    d = Path(__file__).resolve().parents[1] / "capsule_bridge"
    if not ((d / "capsule_bridge").exists() and (d / "libCapsuleClient.so").exists()):
        return False, f"Neiry Capsule driver files missing in {d}"
    if machine() == "x86_64":
        return True, "Neiry Capsule driver (runs directly on this PC)"
    if shutil.which("box64"):
        return True, "Neiry Capsule driver through box64"
    return False, "box64 not installed - run '8 - Install headphones driver (box64)' (bash install_box64.sh)"
