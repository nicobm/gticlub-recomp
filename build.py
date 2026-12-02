#!/usr/bin/env python3
"""build.py: compila Racing Club+ con CMake (sin .bat y sin shell).

Uso:
  python build.py                    # compila el juego completo (recomp_boot)
  python build.py --target gtiport   # compila otro target
  python build.py --build-dir build-test --target recomp_test
  python build.py --toolchain "C:\\ruta\\toolchain"

En Windows usa el toolchain incluido (toolchain/ o
~/.local/share/retcomm/toolchains/cmake-clang-v1/latest) con clang de
llvm-mingw y CMake/Ninja. En Linux usa CMake del sistema y los compiladores
que encuentre (clang o gcc), salvo que le pases --toolchain.

El juego necesita los fuentes recompilados del EBOOT.elf
(src/recomp/full/, src/recomp/gen/, src/recomp/spu_gen/). Si faltan, el
target recomp_boot no existe: usá el instalador (instalar.py) para generarlos.
"""
import argparse
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
IS_WINDOWS = os.name == "nt"


def fail(msg):
    print("\nERROR: " + msg, file=sys.stderr)
    raise SystemExit(1)


def find_toolchain(explicit):
    candidates = []
    if explicit:
        candidates.append(explicit)
    if os.environ.get("GTI_TOOLCHAIN"):
        candidates.append(os.environ["GTI_TOOLCHAIN"])
    candidates.append(os.path.join(ROOT, "toolchain"))
    candidates.append(os.path.join(os.path.expanduser("~"), ".local", "share",
                                   "retcomm", "toolchains", "cmake-clang-v1", "latest"))
    for tc in candidates:
        if tc and os.path.isdir(os.path.join(tc, "bin")):
            return os.path.abspath(tc)
    return None


def exe_name(name):
    return name + (".exe" if IS_WINDOWS else "")


def build_env(tc):
    env = dict(os.environ)
    if tc:
        parts = [os.path.join(tc, "bin")]
        deps_bin = os.path.join(tc, "deps", "bin")
        if os.path.isdir(deps_bin):
            parts.append(deps_bin)
        env["PATH"] = os.pathsep.join(parts + [env.get("PATH", "")])
    return env


def tool(tc, name):
    return os.path.join(tc, "bin", exe_name(name)).replace("\\", "/")


def main():
    ap = argparse.ArgumentParser(description="Compila Racing Club+ con CMake.")
    ap.add_argument("--target", default="recomp_boot", help="target de CMake (por defecto recomp_boot)")
    ap.add_argument("--build-dir", default="build", help="carpeta de compilación (por defecto build/)")
    ap.add_argument("--toolchain", default="", help="carpeta del toolchain (bin/ y deps/)")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4, help="trabajos en paralelo")
    ap.add_argument("--clean", action="store_true", help="borra la carpeta de compilación antes de empezar")
    ap.add_argument("--debug", action="store_true", help="compilación Debug (por defecto Release)")
    a = ap.parse_args()

    tc = find_toolchain(a.toolchain)
    if a.toolchain and not tc:
        fail("no encuentro el toolchain en %s (falta bin/)." % a.toolchain)

    build_dir = os.path.join(ROOT, a.build_dir)
    if a.clean:
        shutil.rmtree(build_dir, ignore_errors=True)
    os.makedirs(build_dir, exist_ok=True)

    env = build_env(tc)
    if tc:
        cmake = tool(tc, "cmake")
        if not os.path.exists(cmake):
            fail("falta cmake en %s" % cmake)
    else:
        cmake = shutil.which("cmake")
        if not cmake:
            fail("no encuentro cmake. Instalalo o pasá --toolchain con el toolchain incluido.")

    configure = [cmake, "-S", ROOT, "-B", build_dir, "-G", "Ninja",
                 "-DCMAKE_BUILD_TYPE=" + ("Debug" if a.debug else "Release")]
    if tc:
        # Windows: rutas completas al clang de llvm-mingw y las dependencias
        # (SDL3, zlib) del toolchain incluido.
        configure += [
            "-DCMAKE_C_COMPILER=" + tool(tc, "clang"),
            "-DCMAKE_CXX_COMPILER=" + tool(tc, "clang++"),
            "-DCMAKE_MAKE_PROGRAM=" + tool(tc, "ninja"),
            "-DCMAKE_PREFIX_PATH=" + os.path.join(tc, "deps").replace("\\", "/"),
        ]
    elif shutil.which("clang") and shutil.which("clang++"):
        configure += ["-DCMAKE_C_COMPILER=clang", "-DCMAKE_CXX_COMPILER=clang++"]

    print("Configurando (%s)..." % ("toolchain " + tc if tc else "compilador del sistema"), flush=True)
    r = subprocess.run(configure, cwd=ROOT, env=env)
    if r.returncode != 0:
        fail("la configuración de CMake ha fallado.")

    print("Compilando target %s con %d trabajos..." % (a.target, a.jobs), flush=True)
    r = subprocess.run([cmake, "--build", build_dir, "--target", a.target,
                        "-j", str(a.jobs)], cwd=ROOT, env=env)
    if r.returncode != 0:
        fail("la compilación ha fallado.")

    out = os.path.join(build_dir, exe_name(a.target))
    if a.target == "recomp_boot":
        out = os.path.join(build_dir, "Racing Club+" + (".exe" if IS_WINDOWS else ""))
    print("\nCompilado: %s" % out)


if __name__ == "__main__":
    main()
