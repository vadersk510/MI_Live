"""Linux / Jetson support (2026-11-01): driver detection, network EEG, no-training mode.
    python -m pytest -q tests"""
import struct
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import milive  # noqa: E402,F401
from milive import driver  # noqa: E402
from milive.netstream import NetSender, NetSource  # noqa: E402


def fake_elf(path, machine_code):
    h = bytearray(64)
    h[:4] = b"\x7fELF"
    h[4], h[5] = 2, 1                                   # 64-bit, little endian
    h[18:20] = struct.pack("<H", machine_code)
    Path(path).write_bytes(bytes(h))
    return path


def test_elf_processor_is_read(tmp_path):
    assert driver.elf_arch(fake_elf(tmp_path / "a.so", 0xB7)) == "aarch64"
    assert driver.elf_arch(fake_elf(tmp_path / "b.so", 0x3E)) == "x86_64"
    (tmp_path / "c.so").write_text("not a library")
    assert driver.elf_arch(tmp_path / "c.so") is None


def test_jetson_with_the_public_x86_driver_gets_a_clear_message(tmp_path, monkeypatch):
    monkeypatch.setattr(driver, "machine", lambda: "aarch64")
    monkeypatch.setattr(driver.sys, "platform", "linux")
    monkeypatch.setattr(driver, "bluetooth", lambda: (True, "Bluetooth adapter hci0"))
    monkeypatch.setenv("NEUROSDK2_LIB", str(fake_elf(tmp_path / "libneurosdk2.so", 0x3E)))
    st = driver.status()
    assert not st["ok"] and any("built for x86_64" in p and "aarch64" in p for p in st["problems"])
    (tmp_path / "arm").mkdir()
    monkeypatch.setenv("NEUROSDK2_LIB", str(fake_elf(tmp_path / "arm" / "libneurosdk2.so", 0xB7)))
    st = driver.status()
    assert st["ok"], st                                  # the right (aarch64) driver: ready


def test_missing_driver_and_missing_bluetooth_are_reported(monkeypatch):
    monkeypatch.setattr(driver, "machine", lambda: "aarch64")
    monkeypatch.setattr(driver.sys, "platform", "linux")
    monkeypatch.setattr(driver, "find_lib", lambda: None)
    monkeypatch.setattr(driver, "bluetooth", lambda: (False, "no Bluetooth adapter found"))
    st = driver.status()
    txt = driver.explain(st)
    assert "libs/linux/aarch64" in txt.replace("\\", "/") and "no Bluetooth adapter" in txt and not st["ok"]


def test_sdk_loader_looks_in_the_processor_folder_first():
    src = (Path(driver.C.NEUROSDK_PATH) / "neurosdk" / "neuro_lib_load.py").read_text()
    assert "NEUROSDK2_LIB" in src and "platform.machine().lower()" in src and '"libs" / "linux"' in src


def test_eeg_over_the_network_arrives_unchanged():
    port = 50000 + int(time.time()) % 5000
    rx = NetSource("127.0.0.1", port)
    tx = NetSender("127.0.0.1", port)
    x = np.arange(4000, dtype=float).reshape(1000, 4) * 0.5
    x[10, 2] = np.nan                                    # a lost Bluetooth sample stays NaN
    for k in range(0, 1000, 10):
        assert tx.send(x[k:k + 10])
    got, t0 = [], time.time()
    while sum(len(g) for g in got) < 1000 and time.time() - t0 < 5:
        got.append(rx.read())
        time.sleep(0.01)
    y = np.vstack([g for g in got if len(g)])
    assert y.shape == (1000, 4) and np.isnan(y[10, 2]) and np.allclose(np.nan_to_num(y), np.nan_to_num(x))
    assert rx.status()["connected"]
    tx.close()
    rx.close()


def test_no_train_option_exists():
    src = (Path(__file__).resolve().parents[1] / "live.py").read_text()
    assert '"--no-train"' in src and '"net"' in src and "self.can_train" in src
