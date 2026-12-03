"""Tiny desktop launcher for Montager Quest (pin this .exe, not the .bat)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def _candidates() -> list[tuple[Path, Path]]:
    desktop = Path.home() / "Desktop"
    roots = [
        desktop / "Quest_montager" / "Portable",
        Path(r"C:\Users\djkif\Desktop\Quest_montager\Portable"),
    ]
    if getattr(sys, "frozen", False):
        here = Path(sys.executable).resolve().parent
        roots[:0] = [here / "Portable", here]
    out: list[tuple[Path, Path]] = []
    for root in roots:
        pyw = root / "runtime" / "pythonw.exe"
        main = root / "main.py"
        if pyw.is_file() and main.is_file():
            out.append((pyw, main))
    return out


def main() -> int:
    pairs = _candidates()
    if not pairs:
        import ctypes

        ctypes.windll.user32.MessageBoxW(
            0,
            "Не знайдено Montager Quest Portable.\nОчікується папка Quest_montager\\Portable.",
            "Montager Quest",
            0x10,
        )
        return 1
    pyw, main = pairs[0]
    subprocess.Popen(
        [str(pyw), str(main)],
        cwd=str(main.parent),
        close_fds=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
