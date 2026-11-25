import platform
import pathlib
import sys
from ctypes import CDLL

_libname = None
if sys.platform == "win32":
    arc = platform.architecture()
    if arc[0].__contains__("64"):
        _libname = pathlib.Path(__file__).parent.resolve() / "libs" / "win" / "neurosdk2-x64.dll"
    else:
        _libname = pathlib.Path(__file__).parent.resolve() / "libs" / "win" / "neurosdk2-x32.dll"
elif sys.platform.startswith("linux"):
    # MI Live 2026-11-01: look for the library inside this folder first, per processor
    # (libs/linux/aarch64/ for NVIDIA Jetson, libs/linux/x86_64/ for PCs), or where NEUROSDK2_LIB points;
    # otherwise the system one (BrainBit's .deb installs it into the system library path).
    import os
    _here = pathlib.Path(__file__).parent.resolve() / "libs" / "linux"
    _cands = [os.environ.get("NEUROSDK2_LIB"), str(_here / platform.machine().lower() / "libneurosdk2.so"),
              str(_here / "libneurosdk2.so")]
    _libname = next((c for c in _cands if c and pathlib.Path(c).exists()), "libneurosdk2.so")
elif sys.platform == "darwin":
    _libname = pathlib.Path(__file__).parent.resolve() / "libs" / "macos" / "libneurosdk2.dylib"
else:
    raise Exception("This platform (%s) is currently not supported by py_neurosdk." % sys.platform)

_neuro_lib = CDLL(str(_libname))