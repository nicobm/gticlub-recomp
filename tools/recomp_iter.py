#!/usr/bin/env python3
"""recomp_iter.py: agranda los rangos traducidos hasta que la actualización del
coche corra sobre la instantánea sin llamadas que falten.

Uso:
  python tools/recomp_iter.py
  RANGES="300000-350000 260000-290000" SNAP=capture/snap2.snap CAR=37e8de20 \
      python tools/recomp_iter.py

Variables de entorno:
  RANGES      rangos iniciales (hex, sin 0x)
  SNAP        instantánea de entrada (por defecto capture/snap2.snap)
  CAR         coche (por defecto 37e8de20)
  BUILD_DIR   carpeta de compilación (por defecto build-test)
  PYTHON      intérprete para los scripts de tools/ (por defecto el actual)
  GTI_CMAKE   ruta a cmake (por defecto el cmake del PATH o del toolchain)
  JOBS        trabajos en paralelo (por defecto los núcleos de la CPU)
"""
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_RANGES = "300000-350000 260000-290000 99c000-9b0000 910000-920000 9c0000-9d0000 960000-970000"
PY = os.environ.get("PYTHON") or sys.executable
JOBS = os.environ.get("JOBS") or str(os.cpu_count() or 4)
EXE_SUFFIX = ".exe" if os.name == "nt" else ""


def exe(path):
    return path + EXE_SUFFIX


def find_cmake():
    if os.environ.get("GTI_CMAKE"):
        return os.environ["GTI_CMAKE"]
    found = shutil.which("cmake")
    if found:
        return found
    home = os.path.expanduser("~")
    for tc in (os.path.join(ROOT, "toolchain"),
               os.path.join(home, ".local", "share", "retcomm", "toolchains",
                            "cmake-clang-v1", "latest")):
        path = os.path.join(tc, "bin", exe("cmake"))
        if os.path.exists(path):
            return path
    return "cmake"


def parse_targets(out):
    missing = re.findall(r"MISSING call target (0x[0-9a-f]+)", out)
    unimpl = re.search(r"UNIMPLEMENTED instruction at (0x[0-9a-f]+)", out)
    return (missing[-1] if missing else None), (unimpl.group(1) if unimpl else None)


def main():
    ranges = os.environ.get("RANGES", DEFAULT_RANGES).split()
    snap = os.environ.get("SNAP", os.path.join("capture", "snap2.snap"))
    car = os.environ.get("CAR", "37e8de20")
    build_dir = os.environ.get("BUILD_DIR", "build-test")
    cmake = find_cmake()

    os.makedirs(os.path.join(ROOT, "capture"), exist_ok=True)
    os.makedirs(os.path.join(ROOT, "re"), exist_ok=True)
    tr_log = open(os.path.join(ROOT, "capture", "tr.txt"), "w", encoding="utf-8")

    prev = prev2 = None
    for i in range(1, 41):
        cmd = [PY, os.path.join("tools", "ppc2cpp.py"),
               os.path.join("src", "recomp", "gen", "physics.cpp")] + ranges
        p = subprocess.run(cmd, cwd=ROOT, stdout=tr_log, stderr=subprocess.STDOUT, text=True)
        if p.returncode != 0:
            print("error: ppc2cpp.py ha fallado (código %d); mirá capture/tr.txt" % p.returncode)
            print("RANGES=%s" % " ".join(ranges))
            tr_log.close()
            return 1

        p = subprocess.run([cmake, "--build", build_dir, "--target", "recomp_test",
                            "-j", JOBS], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in p.stdout.splitlines():
            if " error" in line:
                print(line.strip())

        test = os.path.join(ROOT, build_dir, exe("recomp_test"))
        p = subprocess.run([test, os.path.join("re", "EBOOT.elf"), "step", snap, car,
                            snap + ".next"], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        out = p.stdout
        missing, unimpl = parse_targets(out)

        if unimpl:
            print("UNIMPLEMENTED %s" % unimpl)
            print(out)
            print("RANGES=%s" % " ".join(ranges))
            tr_log.close()
            return 1
        if not missing:
            print("DONE")
            print(out)
            print("RANGES=%s" % " ".join(ranges))
            tr_log.close()
            return 0
        if missing == prev:
            if missing == prev2:
                print("STUCK on %s" % missing)
                print(out)
                print("RANGES=%s" % " ".join(ranges))
                tr_log.close()
                return 1
            with open(os.path.join(ROOT, "re", "extra_entries.txt"), "a", encoding="utf-8") as f:
                f.write(missing[2:] + "\n")
            print("iteration %d: %s added as entry point" % (i, missing))
            prev2 = missing
            continue

        prev = missing
        base = int(missing, 16) & ~0xFFFF
        lo, hi = "%x" % base, "%x" % (base + 0x10000)
        print("iteration %d: missing %s -> adding %s-%s" % (i, missing, lo, hi))
        ranges.append("%s-%s" % (lo, hi))

    tr_log.close()
    print("se agotaron las iteraciones; RANGES=%s" % " ".join(ranges))
    return 1


if __name__ == "__main__":
    sys.exit(main())
