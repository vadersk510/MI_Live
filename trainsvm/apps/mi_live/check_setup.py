"""Can this computer run MI Live? Checks Python, packages, folders, models, the headset SDK and the window,
and says what to do for anything missing. Writes the result to _out/check_setup.txt as well.
    double-click check_setup.bat   (or: python check_setup.py)        Linux / Jetson: bash check_setup.sh"""
import importlib
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
lines, problems = [], []


def ok(msg):
    lines.append(f"  OK       {msg}")


def bad(msg, fix):
    lines.append(f"  MISSING  {msg}\n           -> {fix}")
    problems.append(msg)


def note(msg):
    lines.append(f"  note     {msg}")


lines.append(f"MI Live setup check - {HERE}")
v = sys.version_info
(ok if v >= (3, 8) else lambda m: bad(m, "Python 3.8 or newer is needed (Jetson: JetPack 5 or 6; PC: python.org)"))(
    f"Python {v.major}.{v.minor}.{v.micro} ({sys.executable})")

for mod, pip in (("numpy", "numpy"), ("scipy", "scipy"), ("sklearn", "scikit-learn"),
                 ("sounddevice", "sounddevice"), ("serial", "pyserial"), ("reportlab", "reportlab")):
    try:
        m = importlib.import_module(mod)
        ok(f"package {pip} {getattr(m, '__version__', '')}")
    except Exception:
        if mod in ("serial", "reportlab"):
            note(f"package {pip} not installed (only needed for a serial bot / rebuilding the PDF): "
                 f"python -m pip install {pip}")
        else:
            bad(f"package {pip}", ("double-click setup.bat" if sys.platform == "win32" else "run: bash setup_linux.sh")
                + " (or: python -m pip install -r requirements.txt)")
try:
    import tkinter
    r = tkinter.Tk()
    r.withdraw()
    r.destroy()
    ok("tkinter (the window library) works")
except Exception as e:
    bad(f"tkinter ({e})", "reinstall Python from python.org with the default options (includes tcl/tk)")

mibci = HERE.parent / "mi_bci"
if (mibci / "mibci" / "config.py").exists():
    ok(f"apps/mi_bci found next to mi_live ({mibci})")
else:
    bad("apps/mi_bci next to apps/mi_live", "copy the WHOLE trainsvm folder so apps/mi_bci and apps/mi_live sit side by side")

for f, what in ((HERE / "models" / "base_2b_live.json", "base model models/base_2b_live.json"),
                (mibci / "models" / "base_2b_svm.json", "mi_bci base model mi_bci/models/base_2b_svm.json")):
    (ok if f.exists() else lambda m: bad(m, "copy this file from the old computer (it is also in git)"))(what)

try:
    sys.path.insert(0, str(HERE))
    import milive  # noqa: F401
    from mibci import config as C
    from milive import settings as S  # noqa: F401
    from milive.models import load_model
    from milive.pipeline import LivePipeline
    import numpy as np
    p = LivePipeline(load_model(HERE / "models" / "base_2b_live.json"))
    p.feed(np.random.default_rng(0).normal(size=(1000, 4)) * 10)
    ok(f"MI Live code loads and runs ({p.n_out} test outputs)")
    sdk = Path(C.NEUROSDK_PATH)
    if sys.platform != "win32":                       # Linux / Jetson: driver must match the processor
        from milive.driver import status as drv_status
        st = drv_status()
        for i in st["info"]:
            note(i)
        if st["ok"]:
            try:
                from mibci.sources import HeadphonesSource
                HeadphonesSource._import()
                ok("headset driver loads (BrainBit libneurosdk2.so)")
            except Exception as e:
                bad(f"headset driver does not load ({e})",
                    "the library may need libglib-2.0.so.0, libstdc++.so.6, libudev.so.1 next to it (BrainBit's note)")
        else:
            from milive.driver import capsule_bridge
            cb_ok, cb_txt = capsule_bridge()
            if cb_ok and not any("Bluetooth" in p for p in st["problems"]):
                ok("headphones: " + cb_txt + " (used by '2 - START MI Live (headset)')")
                for p in st["problems"]:
                    note("BrainBit driver: " + p)
            else:
                for p in st["problems"]:
                    bad("headphones: " + p, "until then: simulator, models and the network relay (run_relay.sh) work")
                if not cb_ok:
                    bad("headphones (Neiry route): " + cb_txt, "bash install_box64.sh")
    elif sdk.exists():
        try:
            from mibci.sources import HeadphonesSource
            Scanner, Fam, _ = HeadphonesSource._import()
            ok(f"headset SDK loads ({sdk.name})")
        except Exception as e:
            bad(f"headset SDK at {sdk} does not load ({e})",
                "copy hardware/eeg_headphones/brain_bit/ completely from the old computer; install the "
                "Microsoft Visual C++ Redistributable (x64) if a DLL error is shown")
    else:
        bad(f"headset SDK folder {sdk}", "copy hardware/eeg_headphones/brain_bit/ from the old computer "
                                         "(it is not in git; also in the Drive bundle 4_vendor_sdks)")
    if (Path(C.BCI2B_DIR) / "B04E.mat").exists():
        ok("BCI IV 2b data (for run_demo_2b.bat)")
    else:
        note(f"BCI IV 2b .mat files not in {C.BCI2B_DIR}: only the 2b demo "
             f"({'run_demo_2b.bat' if sys.platform == 'win32' else 'run_demo_2b.sh'}) needs them")
    try:
        from mibci.sound import list_outputs
        outs = list_outputs()
        ok(f"sound outputs: {len(outs)} ({', '.join(n for _, n in outs[:3])})")
    except Exception as e:
        note(f"sound check failed ({e}); beeps may be silent")
except Exception:
    bad("MI Live code does not load:\n" + traceback.format_exc(limit=3), "send this text to Claude")

lines.append("")
_run, _chk = ("run.bat", "check_setup.bat") if sys.platform == "win32" else ("run_headset.sh", "check_setup.sh")
lines.append("RESULT: " + (f"everything needed is here - start {_run}" if not problems else
                           f"{len(problems)} problem(s) - fix the MISSING lines above, then run {_chk} again"))
text = "\n".join(lines)
print(text)
try:
    (HERE / "_out").mkdir(exist_ok=True)
    (HERE / "_out" / "check_setup.txt").write_text(text, encoding="utf-8")
except Exception:
    pass
