#!/usr/bin/env python3
"""recomp_frame_iter.py: ejecuta la imagen recompilada del original sobre la
instantánea, agrega los puntos de entrada que falten y recompila hasta que
termine.

Uso:
  python tools/recomp_frame_iter.py
  SNAP=capture/snap2.snap CAR=37e8de20 python tools/recomp_frame_iter.py

Variables de entorno:
  SNAP        instantánea (por defecto capture/snap2.snap)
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


def main():
    snap = os.environ.get("SNAP", os.path.join("capture", "snap2.snap"))
    car = os.environ.get("CAR", "37e8de20")
    build_dir = os.environ.get("BUILD_DIR", "build-test")
    cmake = find_cmake()

    os.makedirs(os.path.join(ROOT, "re"), exist_ok=True)
    os.makedirs(os.path.join(ROOT, "src", "recomp", "full"), exist_ok=True)
    prev = None

    for i in range(1, 31):
        test = os.path.join(ROOT, build_dir, exe("recomp_frame"))
        try:
            p = subprocess.run([test, os.path.join("re", "EBOOT.elf"), snap, car],
                               cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, timeout=600)
            out = p.stdout
        except subprocess.TimeoutExpired as e:
            out = (e.stdout or "") if isinstance(e.stdout, str) else ""
            print("timeout de recomp_frame (600 s)")
            print(out[-4000:])
            return 1

        m = re.findall(r"MISSING call target (0x[0-9a-f]+)", out)
        missing = m[-1] if m else None
        u = re.search(r"UNIMPLEMENTED at (0x[0-9a-f]+)", out)
        unimpl = u.group(1) if u else None

        if unimpl:
            print("UNIMPLEMENTED %s" % unimpl)
            # La rutina sin implementar está en los fuentes generados.
            gen = os.path.join(ROOT, "src", "recomp", "full")
            for name in os.listdir(gen):
                if not name.endswith(".cpp"):
                    continue
                try:
                    with open(os.path.join(gen, name), encoding="utf-8", errors="replace") as f:
                        for line in f:
                            if "unimpl(%s); return;" % unimpl in line:
                                print("%s: %s" % (name, line.strip()))
                                break
                except OSError:
                    pass
            print(out[-4000:])
            return 1
        if not missing:
            print("RAN THROUGH")
            print(out[-4000:])
            return 0
        if missing == prev:
            print("STUCK on %s" % missing)
            print(out[-3000:])
            return 1
        prev = missing
        print("iteration %d: adding entry %s" % (i, missing))
        with open(os.path.join(ROOT, "re", "extra_entries.txt"), "a", encoding="utf-8") as f:
            f.write(missing[2:] + "\n")

        env = dict(os.environ)
        env["SPLIT"] = "48"
        subprocess.run([PY, os.path.join("tools", "ppc2cpp.py"),
                        os.path.join("src", "recomp", "full", "game.cpp"),
                        "10000-bb3000"], cwd=ROOT, env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        p = subprocess.run([cmake, "--build", build_dir, "--target", "recomp_frame",
                            "-j", JOBS], cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in p.stdout.splitlines():
            if " error" in line:
                print(line.strip())

    print("se agotaron las iteraciones.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
