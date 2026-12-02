#!/usr/bin/env python3
"""accel_cmp.py: tiempos de 20 a 170 km/h del port (physlab, suelo plano)
junto a la medición del juego original.

Uso:
  python tools/accel_cmp.py [ruta/al/coche.ep3]
  python tools/accel_cmp.py --exe build/physlab ../NPEB00060/USRDIR/data/cars/...

Por defecto usa el Mini Cooper original y build-test/physlab.exe o
build/physlab (según el sistema).
"""
import argparse
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_EP3 = os.path.join(ROOT, "..", "NPEB00060", "USRDIR", "data", "cars",
                           "pack_original_0", "minicooper_0", "minicooper.ep3")

MILESTONES_KMH = [20, 40, 60, 80, 100, 120, 140, 160, 170]
ORIGINAL_S = [0.32, 0.65, 1.15, 1.74, 2.37, 3.66, 4.94, 7.31, 8.70]

LINE_RE = re.compile(r"t=\s*([0-9.]+).*?v=\s*(-?[0-9.]+)\s*kmh")


def default_exe():
    name = "physlab.exe" if os.name == "nt" else "physlab"
    for base in ("build-test", "build"):
        path = os.path.join(ROOT, base, name)
        if os.path.exists(path):
            return path
    return os.path.join(ROOT, "build-test", name)


def measure(exe, ep3):
    """Devuelve [(tiempo, km/h), ...] leídos de la salida de physlab."""
    p = subprocess.run([exe, ep3, "accel"], cwd=ROOT,
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    if p.returncode != 0:
        print("error: %s ha fallado (código %d)" % (exe, p.returncode), file=sys.stderr)
        raise SystemExit(1)
    samples = []
    for line in p.stdout.splitlines():
        m = LINE_RE.search(line)
        if m:
            samples.append((float(m.group(1)), float(m.group(2))))
    return samples


def crossing_time(samples, target_kmh):
    """Primer instante en que la velocidad alcanza el objetivo (como el original)."""
    for t, v in samples:
        if v >= target_kmh:
            return t
    return None


def main():
    ap = argparse.ArgumentParser(description="Compara la aceleración del port con la del juego original.")
    ap.add_argument("ep3", nargs="?", default=DEFAULT_EP3, help="coche .ep3 para physlab")
    ap.add_argument("--exe", default=default_exe(), help="binario physlab")
    a = ap.parse_args()

    if not os.path.exists(a.exe):
        print("error: no encuentro %s (compilalo con: python build.py --target physlab)" % a.exe,
              file=sys.stderr)
        raise SystemExit(1)
    if not os.path.exists(a.ep3):
        print("error: no encuentro %s" % a.ep3, file=sys.stderr)
        raise SystemExit(1)

    samples = measure(a.exe, a.ep3)
    if not samples:
        print("error: physlab no ha devuelto muestras de aceleración.", file=sys.stderr)
        raise SystemExit(1)

    # t0 quita el retardo de salida: el original cuenta desde que el coche
    # empieza a moverse, no desde que se suelta el embrague.
    t0 = next((t for t, v in samples if v > 0.5), 0.0)

    for kmh, original in zip(MILESTONES_KMH, ORIGINAL_S):
        port = crossing_time(samples, kmh)
        port = port - t0 if port is not None else None
        if port is None:
            print("%4d km/h  port   --     original %5.2f s" % (kmh, original))
        else:
            print("%4d km/h  port %5.2f s   original %5.2f s" % (kmh, port, original))


if __name__ == "__main__":
    main()
