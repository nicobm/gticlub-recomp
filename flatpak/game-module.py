#!/usr/bin/env python3
"""Genera y compila el juego DENTRO del sandbox de flatpak-builder.

Lo ejecuta el modulo `racing-club-game` del manifiesto. No hace red: todas las
fuentes (SDL3, zlib, capstone, el codigo del juego y el dump del usuario) ya
estan en el directorio de build.

Entradas (las prepara build.py en flatpak/stage/input):
  input/package/   paquete ya recompilado (Racing Club+/ con juego/)
  input/dump/      .pkg/.rap de PSN, o la carpeta NPEB00060 extraida
  input/exe/       un Racing Club+.exe ya compilado
  input/options.json

Salida: /app/share/racing-club/ (Racing Club+.exe y game/).
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zipfile
import time
from pathlib import Path

ROOT = Path.cwd()
SRC = ROOT / "src"
INPUT = ROOT / "input"
BUILD = ROOT / "build-win"
DEST = Path("/app/share/racing-club")
MINGW = Path("/usr/lib/sdk/mingw-w64/x86_64-w64-mingw32")
MINGW_BIN = Path("/usr/lib/sdk/mingw-w64/bin")

EXPECTED_EBOOT_SHA1 = "e9faf331b52770164be0c19f427c10aef747776d"
EXPECTED_EBOOTBIN_SHA1 = "c68e065fb373c69c18195182fc0cd79635cead39"
TITLE_ID, APP_VER = "NPEB00060", "01.02"
SPU_SPECS = ["ba3680:0xa200", "baea80:0x14c00", "0xbd0b00:0xd560:0x3000", "0xbce880:0x2000:0x2f080"]


def say(msg):
    print("[game] " + msg, flush=True)


def die(msg):
    print("[game] ERROR: " + msg, file=sys.stderr, flush=True)
    raise SystemExit(1)


def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def run(cmd, cwd=None, env=None):
    say(" ".join(str(c) for c in cmd))
    r = subprocess.run([str(c) for c in cmd], cwd=cwd, env=env)
    if r.returncode != 0:
        die("ha fallado: " + " ".join(str(c) for c in cmd))


def tune_ini(ini):
    """720p/60 en ventana y present por shader (evita la ventana blanca)."""
    defaults = [
        ("pantalla_completa", "0"),
        ("resolucion_interna", "1"),
        ("imagenes_por_segundo", "60"),
        ("pantalla_120hz", "0"),
        ("idioma", "3"),
        ("contador_fps", "1"),
        ("vsync", "1"),
        ("sonido", "1"),
        ("antialiasing", "1"),
        ("reescalado_fsr", "1"),
        ("detalle_sombras_reflejos", "2"),
        ("nitidez", "1"),
        ("modo_directo", "0"),
        ("filtrado_anisotropo", "0"),
    ]
    try:
        lines = ini.read_text(encoding="utf-8", errors="replace").splitlines() if ini.is_file() else []
        have = {line.split("=", 1)[0] for line in lines if "=" in line}
        out = list(lines)
        for key, val in defaults:
            if key not in have:
                out.append(f"{key}={val}")
        ini.write_text("\n".join(out) + "\n", encoding="utf-8")
    except OSError as exc:
        say(f"aviso: no pude escribir {ini} ({exc})")


# ------------------------------------------------------------------ paquete ya recompilado


def _find_game_root(root):
    for cur, dirs, files in os.walk(root):
        if os.path.basename(cur) == "juego" and "EBOOT.elf" in files:
            return Path(cur).parent
    return None


def install_package(package: Path, no_verify: bool) -> None:
    root = package
    if not (root / "juego" / "EBOOT.elf").is_file():
        found = _find_game_root(root)
        if found is None:
            die(f"{root} no contiene juego/EBOOT.elf")
        root = found
    if not (root / "juego" / "USRDIR" / "data" / "cars").is_dir():
        die(f"falta {root / 'juego' / 'USRDIR' / 'data' / 'cars'}")
    if not no_verify:
        sha = sha1_of(root / "juego" / "EBOOT.elf")
        if sha != EXPECTED_EBOOT_SHA1:
            die(f"el EBOOT.elf no es el oficial 1.02 (SHA1 {sha})")
    say("paquete recompilado verificado")
    DEST.mkdir(parents=True, exist_ok=True)
    exe = root / "Racing Club+.exe"
    if exe.is_file():
        shutil.copy2(exe, DEST / "Racing Club+.exe")
    game = DEST / "game"
    game.mkdir(parents=True, exist_ok=True)
    shutil.copytree(root, game, dirs_exist_ok=True, symlinks=True,
                    ignore=lambda d, names: {"Racing Club+.exe"} if Path(d) == root.resolve() else set())
    tune_ini(game / "gtiport.ini")


# ------------------------------------------------------------------ dump


def sfo(path):
    d = path.read_bytes()
    if d[:4] != b"\0PSF":
        die("PARAM.SFO no valido: " + str(path))
    keys, data, n = struct.unpack_from("<III", d, 8)
    out = {}
    for i in range(n):
        ko, fmt, ln, _mx, do = struct.unpack_from("<HHIII", d, 20 + 16 * i)
        k = d[keys + ko:d.index(b"\0", keys + ko)].decode()
        v = d[data + do:data + do + ln]
        out[k] = struct.unpack("<I", v[:4])[0] if fmt == 0x0404 else v.rstrip(b"\0").decode("utf-8", "replace")
    return out


def _import_ps3crypt():
    sys.path.insert(0, str(SRC / "tools"))
    import ps3crypt  # noqa: PLC0415
    return ps3crypt


def _safe_extract_zip(zip_path: Path, dest: Path) -> None:
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p not in ("", ".", "..")]
            if not parts:
                continue
            out = dest.joinpath(*parts)
            if name.endswith("/"):
                out.mkdir(parents=True, exist_ok=True)
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as r, open(out, "wb") as w:
                shutil.copyfileobj(r, w)


def _extract_archive(archive: Path, dest: Path) -> None:
    """Extrae .zip (Python) o .rar (bsdtar/7z, offline)."""
    dest.mkdir(parents=True, exist_ok=True)
    if archive.suffix.lower() == ".zip":
        _safe_extract_zip(archive, dest)
        return
    bsdtar = shutil.which("bsdtar")
    if bsdtar:
        cmd = [bsdtar, "-xf", str(archive), "-C", str(dest)]
    else:
        seven = shutil.which("7z") or shutil.which("7zz")
        if not seven:
            die("hace falta bsdtar o 7z para abrir " + archive.name)
        cmd = [seven, "x", "-y", "-o" + str(dest), str(archive)]
    say("extrayendo " + archive.name + "...")
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        die("no pude extraer " + archive.name + ": " + (r.stderr or "").strip())


def extract_dump(no_verify: bool) -> tuple[Path, Path]:
    """Devuelve (EBOOT.elf, carpeta del juego). Extrae/descifra si hace falta."""
    ps3crypt = _import_ps3crypt()
    dump = INPUT / "dump"

    # El dump puede venir como .rar/.zip (el GTI Club...NPEB-00060.rar de PSN,
    # que a su vez contiene un RAR multiparte). Se extrae dentro del sandbox.
    archives = sorted(p for p in dump.iterdir()
                      if p.is_file() and p.suffix.lower() in (".rar", ".zip"))
    if archives:
        work = ROOT / "dump-extract"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        for archive in archives:
            _extract_archive(archive, work)
        # RAR anidado (multiparte): extraer la primera parte en su carpeta.
        for _ in range(3):
            nested = [p for p in work.rglob("*.rar") if p.is_file()]
            if not nested:
                break
            for archive in nested:
                _extract_archive(archive, archive.parent)
                archive.unlink(missing_ok=True)
        dump = work

    pkgs = sorted(p for p in dump.rglob("*.pkg") if p.is_file())
    raps = sorted(p for p in dump.rglob("*.rap") if p.is_file())
    game = None
    if pkgs:
        work = ROOT / "paquetes"
        shutil.rmtree(work, ignore_errors=True)
        for pk in pkgs:
            try:
                pkg = ps3crypt.Pkg(str(pk))
            except (ValueError, OSError) as exc:
                die(f"{pk.name} no es un paquete de PS3 valido ({exc})")
            if TITLE_ID not in pkg.content_id:
                die(f"{pk.name} no es de {TITLE_ID} (version europea): {pkg.content_id}")
            say(f"extrayendo {pk.name} ({pkg.file_count} ficheros)...")
            game = Path(pkg.extract(str(work)))
    else:
        candidates = [dump]
        if dump.is_dir():
            candidates += [p for p in dump.iterdir() if p.is_dir()]
        for base in candidates:
            if (base / "USRDIR" / "EBOOT.BIN").is_file():
                game = base
                break
        if game is None:
            for base in dump.rglob("USRDIR"):
                if (base / "EBOOT.BIN").is_file():
                    game = base.parent
                    break
    if game is None:
        die("el dump no contiene .pkg ni una carpeta NPEB00060/USRDIR")

    if (game / "PARAM.SFO").is_file():
        info = sfo(game / "PARAM.SFO")
        ver = info.get("APP_VER")
        say(f"{info.get('TITLE_ID', '?')}  {info.get('TITLE', '?').strip()}  version {ver or '?'}")
        if info.get("TITLE_ID") != TITLE_ID:
            die(f"el juego no es {TITLE_ID} (version europea)")
        if ver and ver != APP_VER:
            die(f"hace falta la actualizacion {APP_VER} (encontrada: {ver})")

    usrdir = game / "USRDIR"
    if not usrdir.is_dir():
        die(f"falta {usrdir}")
    if not no_verify and hashlib.sha1((usrdir / "EBOOT.BIN").read_bytes()).hexdigest() != EXPECTED_EBOOTBIN_SHA1:
        die(f"el EBOOT.BIN no es el de {TITLE_ID} con la actualizacion {APP_VER}")
    say("EBOOT.BIN correcto (version 1.02)")

    elf = SRC / "re" / "EBOOT.elf"
    elf.parent.mkdir(parents=True, exist_ok=True)
    if not (elf.is_file() and sha1_of(elf) == EXPECTED_EBOOT_SHA1):
        data = None
        error = ""
        for rap in sorted(raps, key=lambda r: "CARPACK" in r.name.upper()):
            try:
                data = ps3crypt.self_to_elf(str(usrdir / "EBOOT.BIN"), rap.read_bytes())
                if hashlib.sha1(data).hexdigest() == EXPECTED_EBOOT_SHA1:
                    break
            except (ValueError, OSError) as exc:
                error = str(exc)
                data = None
        if data is None:
            die("falta la licencia .rap correcta del juego" + (f": {error}" if error else ""))
        elf.write_bytes(data)
    if not no_verify and sha1_of(elf) != EXPECTED_EBOOT_SHA1:
        die("el ejecutable descifrado no es el de NPEB00060 1.02")
    say("EBOOT.elf descifrado y verificado")
    return elf, game


def translate(elf: Path):
    py = sys.executable
    env = dict(os.environ)
    for lib in glob.glob("/app/lib/python3*/site-packages"):
        env["PYTHONPATH"] = lib + os.pathsep + env.get("PYTHONPATH", "")
    say("analizando el codigo del juego...")
    run([py, "tools/prepare_re.py", str(elf), str(elf.parent)], cwd=SRC, env=env)
    run([py, "tools/jumptables.py"], cwd=SRC, env=env)
    say("traduciendo PPU -> C++...")
    full = SRC / "src" / "recomp" / "full"
    full.mkdir(parents=True, exist_ok=True)
    env_split = dict(env, SPLIT="48")
    run([py, "tools/ppc2cpp.py", str(full / "game.cpp"), "10000-bb3000"], cwd=SRC, env=env_split)
    say("traduciendo los programas de SPU...")
    spu = SRC / "src" / "recomp" / "spu_gen"
    spu.mkdir(parents=True, exist_ok=True)
    run([py, "tools/spu2cpp.py", str(elf), str(spu), *SPU_SPECS], cwd=SRC, env=env)


def compile_game() -> Path:
    if not (SRC / "src" / "recomp" / "full" / "game.cpp").is_file() and \
            not any((SRC / "src" / "recomp" / "full").glob("*.cpp")):
        die("no hay codigo recompilado en src/recomp/full (pasa un dump o generalo)")
    toolchain = ROOT / "mingw-toolchain.cmake"
    toolchain.write_text(f"""set(CMAKE_SYSTEM_NAME Windows)
set(CMAKE_SYSTEM_PROCESSOR x86_64)
set(CMAKE_C_COMPILER x86_64-w64-mingw32-gcc)
set(CMAKE_CXX_COMPILER x86_64-w64-mingw32-g++)
set(CMAKE_RC_COMPILER x86_64-w64-mingw32-windres)
set(CMAKE_FIND_ROOT_PATH {MINGW} /app)
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
""")
    if BUILD.exists():
        shutil.rmtree(BUILD)
    BUILD.mkdir()
    jobs = str(os.cpu_count() or 4)
    env = dict(os.environ)
    env["PATH"] = str(MINGW_BIN) + os.pathsep + env.get("PATH", "")
    say("compilando recomp_boot con mingw64...")
    run(["cmake", "-S", str(SRC), "-B", str(BUILD), "-G", "Ninja",
         f"-DCMAKE_TOOLCHAIN_FILE={toolchain}", "-DCMAKE_BUILD_TYPE=Release",
         "-DCMAKE_PREFIX_PATH=/app"], cwd=ROOT, env=env)
    run(["cmake", "--build", str(BUILD), "--target", "recomp_boot", "-j", jobs], cwd=ROOT, env=env)
    for candidate in (BUILD / "Racing Club+.exe", BUILD / "recomp_boot.exe"):
        if candidate.is_file():
            return candidate
    die("la compilacion termino pero no encuentro el .exe")


def install_dump(no_verify: bool) -> None:
    elf, game = extract_dump(no_verify)
    translate(elf)
    exe = compile_game()
    DEST.mkdir(parents=True, exist_ok=True)
    shutil.copy2(exe, DEST / "Racing Club+.exe")
    out = DEST / "game"
    (out / "juego").mkdir(parents=True, exist_ok=True)
    shutil.copy2(elf, out / "juego" / "EBOOT.elf")
    usrdir = game / "USRDIR"
    shutil.copytree(usrdir, out / "juego" / "USRDIR", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("EBOOT.BIN"))
    if (game / "TROPDIR").is_dir():
        shutil.copytree(game / "TROPDIR", out / "juego" / "TROPDIR", dirs_exist_ok=True)
    tune_ini(out / "gtiport.ini")
    say("juego instalado en " + str(out))


# ------------------------------------------------------------------ principal


def main():
    options = {}
    if (INPUT / "options.json").is_file():
        try:
            options = json.loads((INPUT / "options.json").read_text())
        except ValueError:
            options = {}
    no_verify = bool(options.get("no_verify"))

    DEST.mkdir(parents=True, exist_ok=True)
    # SDL3 va como DLL junto al .exe (el paquete mingw de SDL3 es dinamico).
    (DEST / "game").mkdir(parents=True, exist_ok=True)
    sdl = Path("/app/bin/SDL3.dll")
    if sdl.is_file():
        shutil.copy2(sdl, DEST / "game" / "SDL3.dll")

    package = INPUT / "package"
    if package.is_dir() and any(package.rglob("Racing Club+.exe")):
        install_package(package, no_verify)
        return
    exe = INPUT / "exe" / "Racing Club+.exe"
    if exe.is_file():
        shutil.copy2(exe, DEST / "Racing Club+.exe")
        say("usando el .exe ya compilado")
        return
    if (INPUT / "dump").is_dir() and any((INPUT / "dump").iterdir()):
        install_dump(no_verify)
        return
    # Desarrollador: codigo ya generado y EBOOT.elf en src/re.
    if (SRC / "re" / "EBOOT.elf").is_file() and any((SRC / "src" / "recomp" / "full").glob("*.cpp")):
        shutil.copy2(compile_game(), DEST / "Racing Club+.exe")
        say("usando el codigo generado que ya estaba en src/")
        return
    die("build.py no preparo ninguna entrada (paquete, dump o .exe)")


if __name__ == "__main__":
    main()
