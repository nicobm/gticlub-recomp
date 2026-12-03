#!/usr/bin/env python3
"""build.py: construye e instala Racing Club+ como Flatpak (build del juego 100 % offline).

    python3 build.py [opciones] [paquete-o-dump...]

El juego se genera y compila **dentro del sandbox de flatpak-builder** (modulo
`racing-club-game`), nunca en el host ni en el contenedor. build.py solo
prepara las entradas y lanza `flatpak-builder`; la compilacion mingw64 ocurre
con el SDK de Flatpak y las fuentes vendorizadas en `flatpak/sources/`.

La primera vez prepara el entorno con red: crea el contenedor, instala
`flatpak-builder` dentro y, si faltan, instala estos refs de Flathub en el
**sistema** (nunca en el usuario). Despues, el build del juego es 100 %
offline: no descarga fuentes ni instala nada.

  org.freedesktop.Platform//26.08
  org.freedesktop.Sdk//26.08
  org.freedesktop.Platform.GL.default//26.08
  org.winehq.Wine//stable-26.08
  org.freedesktop.Sdk.Extension.mingw-w64//26.08

Entradas (en cualquier orden; tambien por ruta explicita):

  * Paquete ya recompilado: `Racing Club+ Instalador.zip` o la carpeta
    `Racing Club+/`.
  * Dump del juego: los `.pkg` de PSN + la licencia `.rap`, o la carpeta
    `NPEB00060` ya extraida. Dentro del sandbox se descifra el EBOOT y se
    traduce el codigo PPU/SPU a C++ con el capstone vendorizado.
  * Un `.exe` ya compilado (`--exe`): el Flatpak se instala sin datos y la
    primera ejecucion los pide por el portal.

Si no se pasa ninguna entrada, build.py busca el zip del instalador y el dump
(.pkg + .rap) en ~/Descargas y ~/Documentos (los XDG user dirs). No abre
ninguna interfaz grafica. Tambien acepta `@@ RUTA @@`.

Opciones:
  --verbose              muestra todo el build
  --clean                sin cache de flatpak-builder ni stage anterior
  --debug                instala el runtime .Debug (simbolos para gdb)
  --no-install           construye el Flatpak pero no lo instala
  --no-verify            no comprobar el SHA1 oficial del EBOOT
  --toolbox / --distrobox / --backend=auto|toolbox|distrobox|native
  --pkg PKG [...]        .pkg del dump
  --rap RAP [...]        licencia(s) .rap
  --juego CARPETA        juego ya extraido (NPEB00060 con USRDIR)
  --exe RUTA             .exe ya compilado
  --jobs N               trabajos para flatpak-builder / CMake
"""

from __future__ import annotations

import argparse
import atexit
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import struct
import subprocess
import sys
import time
import zipfile
from pathlib import Path

APP_ID = "io.github.nicobm.GtiClubRecomp"
DEBUG_ID = APP_ID + ".Debug"
LOCAL_REMOTE = "gticlub-local"
MANIFEST = APP_ID + ".yml"
RUNTIME_VERSION = "26.08"
FLATHUB_REPO = "https://flathub.org/repo/flathub.flatpakrepo"

RUNTIME_REF = f"org.freedesktop.Platform//{RUNTIME_VERSION}"
SDK_REF = f"org.freedesktop.Sdk//{RUNTIME_VERSION}"
GL_REF = f"org.freedesktop.Platform.GL.default//{RUNTIME_VERSION}"
WINE_REF = "org.winehq.Wine//stable-26.08"
MINGW_REF = f"org.freedesktop.Sdk.Extension.mingw-w64//{RUNTIME_VERSION}"
BUILD_REFS = (RUNTIME_REF, SDK_REF, GL_REF, WINE_REF, MINGW_REF)

BASE_IMAGE = "registry.fedoraproject.org/fedora-toolbox:45"
BUILD_IMAGE = "fedora-gticlub-build"
CONTAINER = os.environ.get("GTI_TOOLBOX", "gticlub-recomp")

EXPECTED_EBOOT_SHA1 = "e9faf331b52770164be0c19f427c10aef747776d"

ROOT = Path(__file__).resolve().parent
STAGE = ROOT / "flatpak" / "stage"
INPUT = STAGE / "input"
LOG = Path(os.environ.get("XDG_RUNTIME_DIR") or "/dev/shm") / "gticlub-recomp-build.log"

VERBOSE = False
CLEAN = False
DEBUG = False
STEP = 0
STEPS = 8

DETECTED_ENV = "GTI_DETECTED_INPUTS"


# ------------------------------------------------------------------ utilidades


def say(message: str = "") -> None:
    print(message, file=sys.stderr)


def die(message: str) -> None:
    say("\nERROR: " + message)
    raise SystemExit(1)


def done_step(message: str) -> None:
    global STEP
    STEP += 1
    if sys.stderr.isatty():
        print("\r\033[K", end="", file=sys.stderr)
        print(f"  \033[32m\u2713\033[0m {STEP}/{STEPS}  {message}", file=sys.stderr)
    else:
        print(f"  ok  {STEP}/{STEPS}  {message}", file=sys.stderr)


def tail_log(lines: int) -> None:
    try:
        text = LOG.read_text(errors="replace").splitlines()
    except OSError:
        return
    for line in text[-lines:]:
        print(line, file=sys.stderr)


def run_quiet(args, cwd=None, env=None) -> int:
    if VERBOSE:
        try:
            return subprocess.run([str(a) for a in args], cwd=cwd, env=env).returncode
        except FileNotFoundError:
            say(f"command not found: {args[0]}")
            return 127
    try:
        with LOG.open("a") as log:
            return subprocess.run([str(a) for a in args], cwd=cwd, env=env,
                                  stdout=log, stderr=subprocess.STDOUT).returncode
    except FileNotFoundError:
        say(f"command not found: {args[0]}")
        return 127


def run_or_fail(args, cwd=None, env=None, what: str = "") -> None:
    status = run_quiet(args, cwd=cwd, env=env)
    if status != 0:
        say(f"ha fallado: {' '.join(map(str, args))}")
        if what:
            say(what)
        tail_log(40)
        raise SystemExit(status)


def run_checked(args, cwd=None) -> None:
    try:
        status = subprocess.run([str(a) for a in args], cwd=cwd).returncode
    except FileNotFoundError:
        say(f"command not found: {args[0]}")
        raise SystemExit(127)
    if status != 0:
        raise SystemExit(status)


def which(name: str) -> bool:
    return shutil.which(name) is not None


def sudo_cmd() -> list[str]:
    if os.geteuid() == 0 or not which("sudo"):
        return []
    return ["sudo"]


def sha1_of(path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ------------------------------------------------------------------ contenedor


def in_toolbox() -> bool:
    return Path("/run/.toolboxenv").exists()


def in_container() -> bool:
    return (in_toolbox() or os.environ.get("GTI_BUILD_CONTAINER") in ("toolbox", "distrobox")
            or Path("/run/.containerenv").exists() or Path("/.dockerenv").exists())


def is_fedora() -> bool:
    if Path("/etc/fedora-release").exists():
        return True
    try:
        return any(line.strip() == "ID=fedora" for line in Path("/etc/os-release").read_text().splitlines())
    except OSError:
        return False


def is_fedora_atomic() -> bool:
    if not is_fedora():
        return False
    if Path("/run/ostree-booted").exists():
        return True
    try:
        for line in Path("/etc/os-release").read_text().splitlines():
            if line.startswith("VARIANT_ID="):
                return line.split("=", 1)[1].strip().strip('"') in (
                    "silverblue", "kinoite", "sericea", "onyx", "bazzite")
    except OSError:
        pass
    return False


def prompt_choice(title: str, options: list[tuple[str, str]], default: int = 1) -> int:
    print(title)
    for index, (label, detail) in enumerate(options, 1):
        suffix = f"  -- {detail}" if detail else ""
        marker = "  (por defecto)" if index == default else ""
        print(f"  {index}) {label}{suffix}{marker}")
    while True:
        try:
            answer = input(f"Elegi 1-{len(options)} [{default}]: ").strip()
        except EOFError:
            print()
            return default
        if not answer:
            return default
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return int(answer)
        print(f"  escribi un numero del 1 al {len(options)}")


def build_backend() -> str:
    requested = os.environ.get("GTI_BUILD_BACKEND", "auto").strip().lower()
    if requested in ("toolbox", "distrobox", "native"):
        return requested
    if is_fedora_atomic():
        return "toolbox"
    has_toolbox, has_distrobox = which("toolbox"), which("distrobox")
    if has_toolbox and has_distrobox:
        default = 1 if is_fedora() else 2
        if sys.stdin.isatty():
            choice = prompt_choice(
                "Hay toolbox y distrobox instalados:",
                [("toolbox", "contenedor Fedora"), ("distrobox", "contenedor Fedora rootless")],
                default,
            )
            return "toolbox" if choice == 1 else "distrobox"
        return "toolbox" if default == 1 else "distrobox"
    if has_toolbox:
        return "toolbox"
    if has_distrobox:
        return "distrobox"
    die("no hay toolbox ni distrobox. Instala uno (una vez) y volve a ejecutar build.py.")


def container_listing(backend: str) -> str:
    cmd = ["toolbox", "list", "--containers"] if backend == "toolbox" else ["distrobox", "list"]
    try:
        return subprocess.run(cmd, capture_output=True, text=True, check=False).stdout
    except OSError:
        return ""


def container_reexec(argv: list[str]) -> None:
    if in_container():
        return
    backend = build_backend()
    if backend == "native":
        die("el build tiene que correr en un contenedor (toolbox/distrobox), no en el host. "
            "Quita GTI_BUILD_BACKEND=native.")
    if not which(backend):
        die(f"falta {backend}; instalalo (una vez) y volve a ejecutar build.py.")
    if not re.search(rf"\b{re.escape(CONTAINER)}\b", container_listing(backend)):
        say(f"creando el contenedor {CONTAINER} ({backend}); la primera vez puede descargar la imagen...")
        if backend == "toolbox":
            # La imagen por defecto es la del Fedora del host. Si no se puede,
            # se prueba la imagen fijada fedora-toolbox:45.
            status = run_quiet(["toolbox", "--assumeyes", "create", CONTAINER])
            if status != 0:
                run_quiet(["podman", "pull", BASE_IMAGE])
                run_quiet(["podman", "tag", BASE_IMAGE, BUILD_IMAGE])
                status = run_quiet(["toolbox", "--assumeyes", "create", "--image", BUILD_IMAGE, CONTAINER])
        else:
            status = run_quiet(["distrobox", "create", "--name", CONTAINER,
                                "--image", os.environ.get("GTI_BUILD_IMAGE", BASE_IMAGE), "--yes"])
        if status != 0 and not re.search(rf"\b{re.escape(CONTAINER)}\b", container_listing(backend)):
            die(f"{backend} no pudo crear {CONTAINER}.\n"
                f"  Crea la imagen/contenedor una vez (con red) y volve a intentar:\n"
                f"    podman pull {BASE_IMAGE}\n"
                f"    podman tag {BASE_IMAGE} {BUILD_IMAGE}\n"
                f"    toolbox --assumeyes create --image {BUILD_IMAGE} {CONTAINER}")
    say(f"reejecutando dentro de {CONTAINER} ({backend})...")
    script = str(Path(__file__).resolve())
    os.environ["GTI_BUILD_CONTAINER"] = backend
    if backend == "toolbox":
        os.execvp("toolbox", ["toolbox", "run", "-c", CONTAINER, "--", "python3", script, *argv])
    os.execvp("distrobox", ["distrobox", "enter", CONTAINER, "--",
                            "env", "GTI_BUILD_CONTAINER=distrobox", "python3", script, *argv])


# ------------------------------------------------------------------ preparacion (una vez) y refs


def ensure_tools() -> None:
    missing = [t for t in ("flatpak", "flatpak-builder", "python3") if not which(t)]
    if not missing:
        return
    if in_container() and which("dnf"):
        say("instalando flatpak/flatpak-builder en el contenedor (una vez)...")
        run_checked([*sudo_cmd(), "dnf", "install", "-y", "flatpak", "flatpak-builder", "python3"])
        missing = [t for t in ("flatpak", "flatpak-builder", "python3") if not which(t)]
    if missing:
        die("faltan herramientas en el contenedor: " + ", ".join(missing) + "\n"
            "  Instalalas una vez dentro del contenedor y volve a intentar:\n"
            "    sudo dnf install -y flatpak flatpak-builder python3")


def missing_refs(system: bool = True) -> list[str]:
    """Refs que faltan en la instalacion indicada (por defecto, system)."""
    base = ["flatpak", "info"] + (["--system"] if system else [])
    return [ref for ref in BUILD_REFS
            if subprocess.run(base + [ref], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, check=False).returncode != 0]


def ensure_host_refs() -> None:
    """Instala los refs que falten en el SISTEMA, desde el host.

    Se hace antes de entrar al contenedor: las operaciones --system dentro de
    Toolbox no pueden escribir /var/lib/flatpak (el mount es del host). No usa
    sudo: flatpak pide autenticacion por polkit (el dialogo del escritorio).
    Es la unica parte que usa red; el build del juego sigue siendo offline.
    """
    if in_container() or not which("flatpak"):
        return
    missing = missing_refs()
    if not missing:
        return
    say("faltan refs de Flatpak; instalando en el sistema desde Flathub (una vez)...")
    remotes = subprocess.run(["flatpak", "remotes", "--system", "--show-disabled",
                              "--columns=name"],
                             capture_output=True, text=True, check=False).stdout.splitlines()
    remotes = [r.strip() for r in remotes]
    if "flathub" not in remotes:
        # remote-add no pasa por flatpak-system-helper: pkexec usa el dialogo
        # de polkit de GNOME en vez de pedir la contrasena por consola.
        if which("pkexec"):
            run_checked(["pkexec", "flatpak", "remote-add", "--system", "--if-not-exists",
                         "flathub", FLATHUB_REPO])
        else:
            run_checked(["flatpak", "remote-add", "--system", "--if-not-exists",
                         "flathub", FLATHUB_REPO])
    else:
        enabled = subprocess.run(["flatpak", "remotes", "--system", "--columns=name"],
                                 capture_output=True, text=True, check=False).stdout.splitlines()
        if "flathub" not in [r.strip() for r in enabled]:
            cmd = ["flatpak", "remote-modify", "--system", "--enable", "flathub"]
            run_checked((["pkexec"] if which("pkexec") else []) + cmd)
    # flatpak install --system usa polkit/flatpak-system-helper: sin sudo, el
    # escritorio muestra su dialogo de autenticacion.
    run_checked(["flatpak", "install", "--system", "-y", "flathub", *missing])
    still = missing_refs()
    if still:
        die("no pude instalar estos refs en el sistema:\n  " + "\n  ".join(still) +
            "\n  Instalalos a mano, con red, en el sistema (nunca en el usuario):\n"
            "    flatpak install --system flathub " + " ".join(still))


def require_refs() -> None:
    missing = missing_refs()
    if missing:
        die("faltan refs de Flatpak:\n  " + "\n  ".join(missing) +
            "\n  Instalalos en el sistema (nunca en el usuario):\n"
            "    flatpak install --system flathub " + " ".join(missing))


# ------------------------------------------------------------------ buscar entradas (XDG)


def xdg_search_dirs() -> list[Path]:
    """~/Descargas y ~/Documentos (XDG user dirs), sin interfaces graficas."""
    dirs: list[Path] = []
    if which("xdg-user-dir"):
        for key in ("DOWNLOAD", "DOCUMENTS"):
            try:
                out = subprocess.run(["xdg-user-dir", key], capture_output=True,
                                     text=True, check=False).stdout.strip()
            except OSError:
                out = ""
            if out and Path(out).is_dir() and Path(out) != Path.home():
                dirs.append(Path(out))
    conf = Path.home() / ".config" / "user-dirs.dirs"
    if conf.is_file():
        try:
            for line in conf.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                if key not in ("XDG_DOWNLOAD_DIR", "XDG_DOCUMENTS_DIR"):
                    continue
                val = val.strip().strip('"').replace("${HOME}", str(Path.home()))
                if val.startswith("$HOME"):
                    val = str(Path.home()) + val[len("$HOME"):]
                path = Path(val)
                if path.is_dir() and path != Path.home() and path not in dirs:
                    dirs.append(path)
        except OSError:
            pass
    for name in ("Downloads", "Descargas", "Documents", "Documentos"):
        path = Path.home() / name
        if path.is_dir() and path not in dirs:
            dirs.append(path)

    out, seen = [], set()
    for path in dirs:
        real = path.resolve()
        if real not in seen:
            seen.add(real)
            out.append(real)
    return out


def _files_limited(dirs: list[Path], max_depth: int = 3) -> list[Path]:
    files: list[Path] = []
    for base in dirs:
        for cur, subdirs, names in os.walk(base):
            rel = Path(cur).relative_to(base)
            depth = 0 if str(rel) == "." else len(rel.parts)
            if depth >= max_depth:
                subdirs[:] = []
            files.extend(Path(cur) / name for name in names)
    return files


def _dirs_named(dirs: list[Path], name: str, max_depth: int = 4) -> list[Path]:
    found = []
    for base in dirs:
        for cur, subdirs, _names in os.walk(base):
            rel = Path(cur).relative_to(base)
            depth = 0 if str(rel) == "." else len(rel.parts)
            if depth >= max_depth:
                subdirs[:] = []
            for sub in list(subdirs):
                if sub == name:
                    found.append(Path(cur) / sub)
    return found


def auto_detect_inputs() -> dict:
    """Busca el zip del instalador y el dump en Downloads/Documents."""
    dirs = xdg_search_dirs()
    if not dirs:
        return {}
    files = _files_limited(dirs)

    # Zip del recompilado: por nombre primero, para no abrir zips ajenos.
    zips = [p for p in files if p.suffix.lower() == ".zip"
            and any(k in p.name.lower() for k in ("racing", "instalador", "installer", "gti", "club"))]
    if not zips:
        zips = [p for p in files if p.suffix.lower() == ".zip"][:20]
    candidates = [p for p in zips if looks_like_prebuilt(p)]
    candidates.sort(key=lambda p: (("instalador" in p.name.lower() or "installer" in p.name.lower()),
                                   p.stat().st_size), reverse=True)

    # Dump comprimido: GTI Club...NPEB-00060.rar (o .zip) con los .pkg dentro.
    dump_archives = [p for p in files
                     if p.suffix.lower() in (".rar", ".zip")
                     and any(k in p.name.lower() for k in ("npeb", "gti", "psn"))
                     and p not in candidates]
    dump_archives.sort(key=lambda p: (p.suffix.lower() == ".rar", p.stat().st_size), reverse=True)

    if candidates:
        found = {"package": candidates[0]}
        if dump_archives:
            found["dump"] = dump_archives[0]
        return found

    if dump_archives:
        return {"dump_archive": dump_archives[0]}

    # Dump: .pkg + .rap, o una carpeta NPEB00060/USRDIR ya extraida.
    pkgs = [p for p in files if p.suffix.lower() == ".pkg"]
    raps = [p for p in files if p.suffix.lower() == ".rap"]
    dump_pkgs = [p for p in pkgs if any(k in p.name.lower() for k in ("npeb00060", "gti", "club"))] or pkgs
    dump_raps = [p for p in raps if any(k in p.name.lower() for k in ("npeb00060", "gti", "club"))] or raps
    if dump_pkgs and dump_raps:
        return {"pkgs": dump_pkgs, "raps": dump_raps}

    for folder in _dirs_named(dirs, "NPEB00060"):
        if (folder / "USRDIR" / "EBOOT.BIN").is_file():
            return {"juego": folder}
    for usrdir in _dirs_named(dirs, "USRDIR"):
        if (usrdir / "EBOOT.BIN").is_file():
            return {"juego": usrdir.parent}
    return {}


def describe_detected(found: dict) -> str:
    parts = []
    if "package" in found:
        parts.append("instalador: " + str(found["package"]))
    if "dump" in found:
        parts.append("dump: " + str(found["dump"]) + " (no hace falta: el instalador ya trae el juego)")
    if "dump_archive" in found:
        parts.append("dump: " + str(found["dump_archive"]))
    if "juego" in found:
        parts.append("juego extraido: " + str(found["juego"]))
    if "pkgs" in found:
        parts.append("dump: %d .pkg + %d .rap" % (len(found.get("pkgs", [])), len(found.get("raps", []))))
    return " | ".join(parts)


# ------------------------------------------------------------------ stage de entradas


def _walk_limited(root: Path, max_depth: int):
    root = root.resolve()
    for cur, dirs, files in os.walk(root):
        rel = os.path.relpath(cur, root)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        if depth >= max_depth:
            dirs[:] = []
        yield Path(cur), dirs, files, depth


def looks_like_prebuilt(path: Path) -> bool:
    if path.is_dir():
        if (path / "Racing Club+.exe").is_file():
            return True
        return any("Racing Club+.exe" in files
                   for _d, _dirs, files, _depth in _walk_limited(path, 3))
    if path.is_file() and path.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(path) as z:
                return any(n.replace("\\", "/").endswith("Racing Club+/Racing Club+.exe")
                           for n in z.namelist())
        except (OSError, zipfile.BadZipFile):
            return False
    return False


def looks_like_dump(path: Path) -> bool:
    if path.is_file():
        if path.suffix.lower() in (".pkg", ".rap", ".rar"):
            return True
        if path.suffix.lower() == ".zip":
            return not looks_like_prebuilt(path)
    return path.is_dir() and any(
        (p / "USRDIR" / "EBOOT.BIN").is_file() for p in [path, *path.rglob("*")] if p.is_dir())


def classify_input(path: Path) -> str:
    if looks_like_prebuilt(path):
        return "prebuilt"
    if looks_like_dump(path):
        return "dump"
    return ""


def _extract_zip(zip_path: Path, dest: Path) -> None:
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        marker = None
        for n in z.namelist():
            nn = n.replace("\\", "/")
            if nn.endswith("Racing Club+/Racing Club+.exe"):
                marker = nn[:-len("Racing Club+.exe")]
                break
        if marker is None:
            die("no encuentro Racing Club+/Racing Club+.exe en " + str(zip_path))
        count = 0
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            if not name.startswith(marker):
                continue
            rel = name[len(marker):]
            parts = [p for p in rel.split("/") if p not in ("", ".", "..")]
            if not parts:
                continue
            out = dest.joinpath(*parts)
            if rel.endswith("/"):
                out.mkdir(parents=True, exist_ok=True)
                continue
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as r, open(out, "wb") as w:
                shutil.copyfileobj(r, w)
            count += 1
        say(f"  {count} archivos extraidos de {zip_path.name}")


def tune_ini(ini: Path) -> None:
    if not ini.is_file():
        return
    values = {
        "pantalla_completa": "0", "resolucion_interna": "1",
        "imagenes_por_segundo": "60", "pantalla_120hz": "0",
        "antialiasing": "1", "nitidez": "1", "filtrado_anisotropo": "0",
    }
    try:
        lines = ini.read_text(encoding="utf-8", errors="replace").splitlines(True)
        out = []
        for line in lines:
            replaced = False
            for key, val in values.items():
                if re.match(rf"^{re.escape(key)}=", line):
                    out.append(f"{key}={val}\n")
                    replaced = True
                    break
            if not replaced:
                out.append(line)
        ini.write_text("".join(out), encoding="utf-8")
    except OSError as exc:
        say(f"aviso: no pude ajustar {ini} ({exc})")


def verify_prebuilt(game: Path, no_verify: bool) -> None:
    if not (game / "Racing Club+.exe").is_file():
        die(f"falta {game / 'Racing Club+.exe'}")
    if not (game / "juego" / "EBOOT.elf").is_file():
        die(f"falta {game / 'juego' / 'EBOOT.elf'}")
    if not (game / "juego" / "USRDIR" / "data" / "cars").is_dir():
        die(f"falta {game / 'juego' / 'USRDIR' / 'data' / 'cars'}")
    if not no_verify:
        sha = sha1_of(game / "juego" / "EBOOT.elf")
        if sha != EXPECTED_EBOOT_SHA1:
            die(f"el EBOOT.elf no es el oficial 1.02 (SHA1 {sha}, esperado {EXPECTED_EBOOT_SHA1}).")
    tune_ini(game / "gtiport.ini")


def stage_prebuilt(path: Path, no_verify: bool) -> Path:
    dest = INPUT / "package"
    say(f"preparando el paquete recompilado: {path}")
    if path.is_dir():
        root = path
        if not (root / "Racing Club+.exe").is_file():
            root = next((d for d, _dirs, files, _depth in _walk_limited(path, 3)
                         if "Racing Club+.exe" in files), path)
        shutil.copytree(root, dest, dirs_exist_ok=True, symlinks=True)
    elif path.suffix.lower() == ".zip":
        _extract_zip(path, dest)
    else:
        die(f"el paquete debe ser un .zip del recompilado o la carpeta Racing Club+/: {path}")
    verify_prebuilt(dest, no_verify)
    return dest


def stage_dump(pkgs: list[Path], raps: list[Path], juego: Path | None,
               archive: Path | None = None) -> None:
    dest = INPUT / "dump"
    dest.mkdir(parents=True, exist_ok=True)
    if juego is not None:
        if not juego.is_dir():
            die("no encuentro la carpeta del juego: " + str(juego))
        shutil.copytree(juego, dest / "game", dirs_exist_ok=True, symlinks=True)
        return
    if archive is not None:
        if not archive.is_file():
            die("no encuentro el dump: " + str(archive))
        shutil.copy2(archive, dest / archive.name)
        return
    if not pkgs:
        die("para el dump hacen falta los .pkg del juego, el .rar/.zip del dump "
            "o una carpeta extraida (--juego).")
    for p in [*pkgs, *raps]:
        if not p.is_file():
            die("no encuentro " + str(p))
        shutil.copy2(p, dest / p.name)


def stage_exe(path: Path) -> None:
    dest = INPUT / "exe"
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest / "Racing Club+.exe")


def stage_sources() -> None:
    dest = STAGE / "src"
    dest.mkdir(parents=True, exist_ok=True)
    for name in ("CMakeLists.txt", "src", "tools", "third_party"):
        src = ROOT / name
        if not src.exists():
            continue
        if src.is_dir():
            shutil.copytree(src, dest / name, dirs_exist_ok=True, symlinks=True,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(src, dest / name)
    if (ROOT / "assets").is_dir():
        shutil.copytree(ROOT / "assets", dest / "assets", dirs_exist_ok=True, symlinks=True)
    # Un desarrollador puede tener ya el codigo generado y el ELF en re/.
    if (ROOT / "re").is_dir():
        shutil.copytree(ROOT / "re", dest / "re", dirs_exist_ok=True, symlinks=True,
                        ignore=shutil.ignore_patterns("*.pkl", "*.bin", "*.log"))

    with (INPUT / "options.json").open("w") as f:
        json.dump({"no_verify": bool(OPTIONS["no_verify"])}, f)

    # flatpak-builder cachea los modulos por sus sources. Un type: dir no
    # siempre invalida la cache al cambiar su contenido, asi que el modulo del
    # juego incluye este fichero: su hash cambia con las entradas y las fuentes.
    digest = hashlib.sha1()
    for base in (INPUT, dest):
        for cur, dirs, files in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d != "__pycache__")
            for name in sorted(files):
                if name == "stamp.txt":
                    continue
                path = Path(cur) / name
                digest.update(str(path.relative_to(base)).encode())
                try:
                    with open(path, "rb") as f:
                        for block in iter(lambda: f.read(1 << 20), b""):
                            digest.update(block)
                except OSError:
                    continue
    (INPUT / "stamp.txt").write_text(digest.hexdigest() + "\n")


OPTIONS = {"no_verify": False}


# ------------------------------------------------------------------ Flatpak


def build_flatpak(jobs: int) -> None:
    command = [
        "flatpak-builder", "--force-clean", "--disable-download",
        *(["--disable-cache"] if CLEAN else []),
        "--disable-rofiles-fuse", "--ccache", "--system", "--jobs", str(jobs),
        f"--repo={ROOT / 'repo'}", str(ROOT / "build-dir"), str(ROOT / MANIFEST),
    ]
    if VERBOSE:
        say("construyendo el Flatpak (el juego se compila dentro del sandbox)...")
        run_checked(command, cwd=ROOT)
        return
    say("construyendo el Flatpak (compila el juego dentro del sandbox; puede tardar)...")
    with LOG.open("a") as log:
        process = subprocess.Popen(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT)
        last = ""
        while process.poll() is None:
            try:
                text = LOG.read_text(errors="replace")
                found = re.findall(r"Building module ([^ \n]+)", text)
                if found and found[-1] != last:
                    last = found[-1]
                    say(f"  modulo: {last}")
            except OSError:
                pass
            time.sleep(2)
        status = process.wait()
    if status != 0:
        say("fallo el build del Flatpak; ultimas 60 lineas:")
        tail_log(60)
        raise SystemExit(status)


def flatpak_remotes(user: bool = True, show_disabled: bool = False) -> list[str]:
    args = ["flatpak", "remotes", "--user" if user else "--system"]
    if show_disabled:
        args.append("--show-disabled")
    args.append("--columns=name")
    try:
        out = subprocess.run(args, capture_output=True, text=True, check=False).stdout
    except OSError:
        return []
    return [line.strip() for line in out.splitlines() if line.strip()]


def local_remote_refs() -> list[str]:
    refs = []
    proc = subprocess.run(
        ["flatpak", "remote-ls", "--user", "--all", "--columns=ref", LOCAL_REMOTE],
        capture_output=True, text=True, check=False,
    )
    if proc.returncode == 0 and proc.stdout.strip():
        for ref in proc.stdout.splitlines():
            ref = ref.strip()
            if not ref:
                continue
            if ref.startswith("app/" + APP_ID + "/") or ref.startswith("runtime/" + DEBUG_ID + "/"):
                refs.append(ref)
            elif ref.startswith(APP_ID + "/"):
                refs.append("app/" + ref)
            elif ref.startswith(DEBUG_ID + "/"):
                refs.append("runtime/" + ref)
        return refs
    base = ROOT / "repo" / "refs" / "heads"
    for kind, app in (("app", APP_ID), ("runtime", DEBUG_ID)):
        d = base / kind / app
        if not d.is_dir():
            continue
        for arch in sorted(d.iterdir()):
            for branch in sorted(arch.iterdir()):
                if branch.is_file():
                    refs.append(f"{kind}/{app}/{arch.name}/{branch.name}")
    return refs


def install_flatpak() -> None:
    repo_uri = (ROOT / "repo").resolve().as_uri()
    if LOCAL_REMOTE in flatpak_remotes(show_disabled=True):
        run_or_fail(["flatpak", "remote-modify", "--user", "--no-gpg-verify", "--no-use-for-deps",
                     "--enumerate", "--enable", "--url=" + repo_uri, LOCAL_REMOTE])
    else:
        run_or_fail(["flatpak", "remote-add", "--user", "--no-gpg-verify", "--no-use-for-deps",
                     LOCAL_REMOTE, repo_uri])
    refs = [r for r in local_remote_refs()
            if DEBUG or not (r.startswith("runtime/" + DEBUG_ID + "/") or r.startswith(DEBUG_ID + "/"))]
    if not refs:
        die(f"{LOCAL_REMOTE} no ofrece {APP_ID}; revisa {ROOT / 'repo'}")
    say(f"instalando {APP_ID} desde {LOCAL_REMOTE}...")
    run_or_fail(["flatpak", "install", "--user", "--reinstall", "--noninteractive",
                 "--no-deps", LOCAL_REMOTE, *refs])
    if not DEBUG:
        proc = subprocess.run(["flatpak", "list", "--user", "--all", "--columns=ref"],
                              capture_output=True, text=True, check=False)
        for ref in proc.stdout.splitlines() if proc.returncode == 0 else []:
            plain = ref.strip().removeprefix("runtime/")
            if plain.startswith(DEBUG_ID + "/"):
                run_quiet(["flatpak", "uninstall", "--user", "-y", "--noninteractive", ref.strip()])
    run_quiet(["flatpak", "remote-modify", "--user", "--disable", LOCAL_REMOTE])
    if DEBUG:
        run_quiet(["flatpak", "install", "--user", "--reinstall", "--noninteractive", "--no-deps",
                   LOCAL_REMOTE, f"{DEBUG_ID}//stable"])


def summary() -> None:
    say()
    say("Racing Club+ esta instalado como Flatpak de usuario:")
    say(f"  flatpak run --user {APP_ID}")
    say()
    say("Datos, partidas y ajustes:")
    say(f"  ~/.var/app/{APP_ID}/data/racing-club")
    say()
    say("Desinstalar:")
    say(f"  flatpak uninstall --user {APP_ID}")
    say(f"  flatpak remote-delete --user --force {LOCAL_REMOTE}")
    say(f"  rm -rf ~/.var/app/{APP_ID}")


# ------------------------------------------------------------------ principal


def parse_args(argv: list[str]):
    cleaned = [a for a in argv if a != "@@"]
    ap = argparse.ArgumentParser(add_help=True,
                                 description="Construye e instala Racing Club+ como Flatpak (offline).")
    ap.add_argument("inputs", nargs="*", help="paquete .zip o dump (.rar/.zip/.pkg/.rap/carpeta)")
    ap.add_argument("--verbose", "-v", action="store_true")
    ap.add_argument("--clean", action="store_true")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--no-install", action="store_true")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--toolbox", action="store_true")
    ap.add_argument("--distrobox", action="store_true")
    ap.add_argument("--backend", default=os.environ.get("GTI_BUILD_BACKEND", "auto"))
    ap.add_argument("--pkg", nargs="*", default=[])
    ap.add_argument("--rap", nargs="*", default=[])
    ap.add_argument("--juego", default="")
    ap.add_argument("--exe", default="")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    a = ap.parse_args(cleaned)
    if a.toolbox:
        a.backend = "toolbox"
    if a.distrobox:
        a.backend = "distrobox"
    os.environ["GTI_BUILD_BACKEND"] = a.backend
    picked = os.environ.get(DETECTED_ENV)
    if picked:
        try:
            extra = json.loads(picked)
        except ValueError:
            extra = {}
        a.inputs.extend(extra.get("inputs") or [])
        a.pkg.extend(extra.get("pkg") or [])
        a.rap.extend(extra.get("rap") or [])
        if not a.juego:
            a.juego = extra.get("juego") or ""
    return a


def main(argv: list[str]) -> int:
    global VERBOSE, CLEAN, DEBUG, STEP, LOG
    args = parse_args(argv)
    VERBOSE, CLEAN, DEBUG = args.verbose, args.clean, args.debug
    OPTIONS["no_verify"] = args.no_verify

    for attr in ("inputs", "pkg", "rap"):
        setattr(args, attr, [str(Path(p).resolve()) for p in getattr(args, attr)])
    if args.juego:
        args.juego = str(Path(args.juego).resolve())
    if args.exe:
        args.exe = str(Path(args.exe).resolve())

    if not (args.exe or args.pkg or args.rap or args.juego or args.inputs):
        say("Buscando el instalador y el dump en Descargas/Documentos...")
        for folder in xdg_search_dirs():
            say("  " + str(folder))
        found = auto_detect_inputs()
        if not found:
            die("no encontre ni el zip del instalador ni el dump (.pkg + .rap) en "
                "Descargas ni en Documentos.\n"
                "  Pasalos como argumentos: build.py \"/ruta/Racing Club+ Instalador.zip\"\n"
                "  o build.py --pkg juego.pkg --rap licencia.rap")
        say("  encontrado: " + describe_detected(found))
        if "package" in found:
            args.inputs = [str(found["package"])]
        elif "dump_archive" in found:
            args.inputs = [str(found["dump_archive"])]
        elif "juego" in found:
            args.juego = str(found["juego"])
        else:
            args.pkg = [str(p) for p in found["pkgs"]]
            args.rap = [str(p) for p in found["raps"]]
        os.environ[DETECTED_ENV] = json.dumps(
            {"inputs": args.inputs, "pkg": args.pkg, "rap": args.rap, "juego": args.juego})
    elif args.inputs or args.pkg or args.rap or args.juego:
        os.environ[DETECTED_ENV] = json.dumps(
            {"inputs": args.inputs, "pkg": args.pkg, "rap": args.rap, "juego": args.juego})

    os.chdir(ROOT)
    try:
        LOG.write_text("")
    except OSError:
        LOG = Path("/tmp/gticlub-recomp-build.log")
        LOG.write_text("", errors="ignore")
    atexit.register(lambda: LOG.unlink(missing_ok=True))

    ensure_host_refs()

    say("Paso 1/8: contenedor de build")
    container_reexec([a for a in argv if a != "@@"])
    ensure_tools()
    done_step("contenedor listo (sin red)")

    say("Paso 2/8: refs de Flatpak")
    require_refs()
    done_step("runtime, SDK, extension mingw y base Wine presentes")

    say("Paso 3/8: entradas del build")
    # El stage es derivado: se limpia siempre para no reutilizar un .exe o un
    # paquete de una corrida anterior (y para que el modulo no elija la entrada
    # equivocada).
    shutil.rmtree(STAGE, ignore_errors=True)
    INPUT.mkdir(parents=True)
    (INPUT / "exe").mkdir(parents=True)
    staged = False
    if args.exe:
        stage_exe(Path(args.exe))
        staged = True
    if args.pkg or args.rap or args.juego:
        stage_dump([Path(p) for p in args.pkg], [Path(p) for p in args.rap],
                   Path(args.juego) if args.juego else None)
        staged = True
    if not staged:
        prebuilt = None
        dumps = []
        for raw in args.inputs:
            path = Path(raw)
            if not path.exists():
                die("no existe la ruta: " + raw)
            kind = classify_input(path)
            if kind == "prebuilt":
                prebuilt = path
            elif kind == "dump":
                dumps.append(path)
            else:
                die("no reconozco la entrada (esperaba un .zip del recompilado, "
                    ".pkg/.rap o una carpeta del juego): " + raw)
        if prebuilt is not None:
            stage_prebuilt(prebuilt, args.no_verify)
        elif dumps:
            pkgs = [p for p in dumps if p.suffix.lower() == ".pkg"]
            raps = [p for p in dumps if p.suffix.lower() == ".rap"]
            juego = next((p for p in dumps if p.is_dir()), None)
            archive = next((p for p in dumps if p.suffix.lower() in (".rar", ".zip")), None)
            stage_dump(pkgs, raps, juego, archive)
        elif not ((ROOT / "re" / "EBOOT.elf").is_file() and
                  any((ROOT / "src" / "recomp" / "full").glob("*.cpp"))):
            die("no pasaste el instalador ni el dump. Usa --prebuilt, --pkg/--rap, "
                "--juego o --exe.")
    done_step("entradas en flatpak/stage/input")

    say("Paso 4/8: fuentes")
    stage_sources()
    done_step("fuentes y opciones en flatpak/stage/src")

    say("Paso 5/8: manifiesto")
    if not (ROOT / MANIFEST).is_file():
        die("no encuentro " + MANIFEST)
    for path in ("flatpak/sources/zlib-1.3.1.tar.gz",
                 "flatpak/sources/SDL3-devel-3.4.20-mingw.tar.gz",
                 "flatpak/sources/capstone-5.0.7-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl"):
        if not (ROOT / path).is_file():
            die("falta la fuente vendorizada " + path)
    done_step("manifiesto y fuentes vendorizadas listos")

    say("Paso 6/8: Flatpak (el juego se compila dentro del sandbox)")
    build_flatpak(args.jobs)
    done_step("Flatpak construido y exportado a repo/")

    if args.no_install:
        say("Paso 7/8: instalacion omitida (--no-install)")
        done_step("listo sin instalar")
        say("Paso 8/8: fin")
        done_step("build completo")
        return 0

    say("Paso 7/8: instalacion")
    install_flatpak()
    done_step(f"{APP_ID} instalado en el usuario")

    say("Paso 8/8: fin")
    done_step("build completo")
    summary()
    return 0


# ------------------------------------------------------------------ modo modulo (flatpak-builder)
# El manifiesto ejecuta `python3 build.py --module` DENTRO del sandbox. En ese
# modo build.py no orquesta nada: extrae/descifra el dump, traduce a C++ y
# compila el juego. Es el mismo archivo, para que haya un solo build.py.

GAME_SRC = ROOT / "src"
GAME_INPUT = ROOT / "input"
GAME_BUILD = ROOT / "build-win"
GAME_DEST = Path("/app/share/racing-club")
GAME_MINGW = Path("/usr/lib/sdk/mingw-w64/x86_64-w64-mingw32")
GAME_MINGW_BIN = Path("/usr/lib/sdk/mingw-w64/bin")

GAME_EXPECTED_EBOOT_SHA1 = "e9faf331b52770164be0c19f427c10aef747776d"
GAME_EXPECTED_EBOOTBIN_SHA1 = "c68e065fb373c69c18195182fc0cd79635cead39"
GAME_TITLE_ID, GAME_APP_VER = "NPEB00060", "01.02"
GAME_SPU_SPECS = ["ba3680:0xa200", "baea80:0x14c00", "0xbd0b00:0xd560:0x3000", "0xbce880:0x2000:0x2f080"]

def game_say(msg):
    print("[game] " + msg, flush=True)


def game_die(msg):
    print("[game] ERROR: " + msg, file=sys.stderr, flush=True)
    raise SystemExit(1)


def game_sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def game_run(cmd, cwd=None, env=None):
    game_say(" ".join(str(c) for c in cmd))
    r = subprocess.game_run([str(c) for c in cmd], cwd=cwd, env=env)
    if r.returncode != 0:
        game_die("ha fallado: " + " ".join(str(c) for c in cmd))


def game_tune_ini(ini):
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
        game_say(f"aviso: no pude escribir {ini} ({exc})")


# ------------------------------------------------------------------ paquete ya recompilado


def game_find_game_root(root):
    for cur, dirs, files in os.walk(root):
        if os.path.basename(cur) == "juego" and "EBOOT.elf" in files:
            return Path(cur).parent
    return None


def game_install_package(package: Path, no_verify: bool) -> None:
    root = package
    if not (root / "juego" / "EBOOT.elf").is_file():
        found = game_find_game_root(root)
        if found is None:
            game_die(f"{root} no contiene juego/EBOOT.elf")
        root = found
    if not (root / "juego" / "USRDIR" / "data" / "cars").is_dir():
        game_die(f"falta {root / 'juego' / 'USRDIR' / 'data' / 'cars'}")
    if not no_verify:
        sha = game_sha1_of(root / "juego" / "EBOOT.elf")
        if sha != GAME_EXPECTED_EBOOT_SHA1:
            game_die(f"el EBOOT.elf no es el oficial 1.02 (SHA1 {sha})")
    game_say("paquete recompilado verificado")
    GAME_DEST.mkdir(parents=True, exist_ok=True)
    exe = root / "Racing Club+.exe"
    if exe.is_file():
        shutil.copy2(exe, GAME_DEST / "Racing Club+.exe")
    game = GAME_DEST / "game"
    game.mkdir(parents=True, exist_ok=True)
    shutil.copytree(root, game, dirs_exist_ok=True, symlinks=True,
                    ignore=lambda d, names: {"Racing Club+.exe"} if Path(d) == root.resolve() else set())
    game_tune_ini(game / "gtiport.ini")


# ------------------------------------------------------------------ dump


def game_sfo(path):
    d = path.read_bytes()
    if d[:4] != b"\0PSF":
        game_die("PARAM.SFO no valido: " + str(path))
    keys, data, n = struct.unpack_from("<III", d, 8)
    out = {}
    for i in range(n):
        ko, fmt, ln, _mx, do = struct.unpack_from("<HHIII", d, 20 + 16 * i)
        k = d[keys + ko:d.index(b"\0", keys + ko)].decode()
        v = d[data + do:data + do + ln]
        out[k] = struct.unpack("<I", v[:4])[0] if fmt == 0x0404 else v.rstrip(b"\0").decode("utf-8", "replace")
    return out


def game_import_ps3crypt():
    sys.path.insert(0, str(GAME_SRC / "tools"))
    import ps3crypt  # noqa: PLC0415
    return ps3crypt


def game_safe_extract_zip(zip_path: Path, dest: Path) -> None:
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


def game_extract_archive(archive: Path, dest: Path) -> None:
    """Extrae .zip (Python) o .rar (bsdtar/7z, offline)."""
    dest.mkdir(parents=True, exist_ok=True)
    if archive.suffix.lower() == ".zip":
        game_safe_extract_zip(archive, dest)
        return
    bsdtar = shutil.which("bsdtar")
    if bsdtar:
        cmd = [bsdtar, "-xf", str(archive), "-C", str(dest)]
    else:
        seven = shutil.which("7z") or shutil.which("7zz")
        if not seven:
            game_die("hace falta bsdtar o 7z para abrir " + archive.name)
        cmd = [seven, "x", "-y", "-o" + str(dest), str(archive)]
    game_say("extrayendo " + archive.name + "...")
    r = subprocess.game_run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        game_die("no pude extraer " + archive.name + ": " + (r.stderr or "").strip())


def game_extract_dump(no_verify: bool) -> tuple[Path, Path]:
    """Devuelve (EBOOT.elf, carpeta del juego). Extrae/descifra si hace falta."""
    ps3crypt = game_import_ps3crypt()
    dump = GAME_INPUT / "dump"

    # El dump puede venir como .rar/.zip (el GTI Club...NPEB-00060.rar de PSN,
    # que a su vez contiene un RAR multiparte). Se extrae dentro del sandbox.
    archives = sorted(p for p in dump.iterdir()
                      if p.is_file() and p.suffix.lower() in (".rar", ".zip"))
    if archives:
        work = ROOT / "dump-extract"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        for archive in archives:
            game_extract_archive(archive, work)
        # RAR anidado (multiparte): extraer la primera parte en su carpeta.
        for _ in range(3):
            nested = [p for p in work.rglob("*.rar") if p.is_file()]
            if not nested:
                break
            for archive in nested:
                game_extract_archive(archive, archive.parent)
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
                game_die(f"{pk.name} no es un paquete de PS3 valido ({exc})")
            if GAME_TITLE_ID not in pkg.content_id:
                game_die(f"{pk.name} no es de {GAME_TITLE_ID} (version europea): {pkg.content_id}")
            game_say(f"extrayendo {pk.name} ({pkg.file_count} ficheros)...")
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
        game_die("el dump no contiene .pkg ni una carpeta NPEB00060/USRDIR")

    if (game / "PARAM.SFO").is_file():
        info = game_sfo(game / "PARAM.SFO")
        ver = info.get("GAME_APP_VER")
        game_say(f"{info.get('GAME_TITLE_ID', '?')}  {info.get('TITLE', '?').strip()}  version {ver or '?'}")
        if info.get("GAME_TITLE_ID") != GAME_TITLE_ID:
            game_die(f"el juego no es {GAME_TITLE_ID} (version europea)")
        if ver and ver != GAME_APP_VER:
            game_die(f"hace falta la actualizacion {GAME_APP_VER} (encontrada: {ver})")

    usrdir = game / "USRDIR"
    if not usrdir.is_dir():
        game_die(f"falta {usrdir}")
    if not no_verify and hashlib.sha1((usrdir / "EBOOT.BIN").read_bytes()).hexdigest() != GAME_EXPECTED_EBOOTBIN_SHA1:
        game_die(f"el EBOOT.BIN no es el de {GAME_TITLE_ID} con la actualizacion {GAME_APP_VER}")
    game_say("EBOOT.BIN correcto (version 1.02)")

    elf = GAME_SRC / "re" / "EBOOT.elf"
    elf.parent.mkdir(parents=True, exist_ok=True)
    if not (elf.is_file() and game_sha1_of(elf) == GAME_EXPECTED_EBOOT_SHA1):
        data = None
        error = ""
        for rap in sorted(raps, key=lambda r: "CARPACK" in r.name.upper()):
            try:
                data = ps3crypt.self_to_elf(str(usrdir / "EBOOT.BIN"), rap.read_bytes())
                if hashlib.sha1(data).hexdigest() == GAME_EXPECTED_EBOOT_SHA1:
                    break
            except (ValueError, OSError) as exc:
                error = str(exc)
                data = None
        if data is None:
            game_die("falta la licencia .rap correcta del juego" + (f": {error}" if error else ""))
        elf.write_bytes(data)
    if not no_verify and game_sha1_of(elf) != GAME_EXPECTED_EBOOT_SHA1:
        game_die("el ejecutable descifrado no es el de NPEB00060 1.02")
    game_say("EBOOT.elf descifrado y verificado")
    return elf, game


def game_translate(elf: Path):
    py = sys.executable
    env = dict(os.environ)
    for lib in glob.glob("/app/lib/python3*/site-packages"):
        env["PYTHONPATH"] = lib + os.pathsep + env.get("PYTHONPATH", "")
    game_say("analizando el codigo del juego...")
    game_run([py, "tools/prepare_re.py", str(elf), str(elf.parent)], cwd=GAME_SRC, env=env)
    game_run([py, "tools/jumptables.py"], cwd=GAME_SRC, env=env)
    game_say("traduciendo PPU -> C++...")
    full = GAME_SRC / "src" / "recomp" / "full"
    full.mkdir(parents=True, exist_ok=True)
    env_split = dict(env, SPLIT="48")
    game_run([py, "tools/ppc2cpp.py", str(full / "game.cpp"), "10000-bb3000"], cwd=GAME_SRC, env=env_split)
    game_say("traduciendo los programas de SPU...")
    spu = GAME_SRC / "src" / "recomp" / "spu_gen"
    spu.mkdir(parents=True, exist_ok=True)
    game_run([py, "tools/spu2cpp.py", str(elf), str(spu), *GAME_SPU_SPECS], cwd=GAME_SRC, env=env)


def game_compile() -> Path:
    if not (GAME_SRC / "src" / "recomp" / "full" / "game.cpp").is_file() and \
            not any((GAME_SRC / "src" / "recomp" / "full").glob("*.cpp")):
        game_die("no hay codigo recompilado en src/recomp/full (pasa un dump o generalo)")
    toolchain = ROOT / "mingw-toolchain.cmake"
    toolchain.write_text(f"""set(CMAKE_SYSTEM_NAME Windows)
set(CMAKE_SYSTEM_PROCESSOR x86_64)
set(CMAKE_C_COMPILER x86_64-w64-mingw32-gcc)
set(CMAKE_CXX_COMPILER x86_64-w64-mingw32-g++)
set(CMAKE_RC_COMPILER x86_64-w64-mingw32-windres)
set(CMAKE_FIND_ROOT_PATH {GAME_MINGW} /app)
set(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)
set(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)
set(CMAKE_FIND_ROOT_PATH_MODE_PACKAGE ONLY)
""")
    if GAME_BUILD.exists():
        shutil.rmtree(GAME_BUILD)
    GAME_BUILD.mkdir()
    jobs = str(os.cpu_count() or 4)
    env = dict(os.environ)
    env["PATH"] = str(GAME_MINGW_BIN) + os.pathsep + env.get("PATH", "")
    game_say("compilando recomp_boot con mingw64...")
    game_run(["cmake", "-S", str(GAME_SRC), "-B", str(GAME_BUILD), "-G", "Ninja",
         f"-DCMAKE_TOOLCHAIN_FILE={toolchain}", "-DCMAKE_BUILD_TYPE=Release",
         "-DCMAKE_PREFIX_PATH=/app"], cwd=ROOT, env=env)
    game_run(["cmake", "--build", str(GAME_BUILD), "--target", "recomp_boot", "-j", jobs], cwd=ROOT, env=env)
    for candidate in (GAME_BUILD / "Racing Club+.exe", GAME_BUILD / "recomp_boot.exe"):
        if candidate.is_file():
            return candidate
    game_die("la compilacion termino pero no encuentro el .exe")


def game_install_dump(no_verify: bool) -> None:
    elf, game = game_extract_dump(no_verify)
    game_translate(elf)
    exe = game_compile()
    GAME_DEST.mkdir(parents=True, exist_ok=True)
    shutil.copy2(exe, GAME_DEST / "Racing Club+.exe")
    out = GAME_DEST / "game"
    (out / "juego").mkdir(parents=True, exist_ok=True)
    shutil.copy2(elf, out / "juego" / "EBOOT.elf")
    usrdir = game / "USRDIR"
    shutil.copytree(usrdir, out / "juego" / "USRDIR", dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("EBOOT.BIN"))
    if (game / "TROPDIR").is_dir():
        shutil.copytree(game / "TROPDIR", out / "juego" / "TROPDIR", dirs_exist_ok=True)
    game_tune_ini(out / "gtiport.ini")
    game_say("juego instalado en " + str(out))


# ------------------------------------------------------------------ principal


def game_module_main():
    options = {}
    if (GAME_INPUT / "options.json").is_file():
        try:
            options = json.loads((GAME_INPUT / "options.json").read_text())
        except ValueError:
            options = {}
    no_verify = bool(options.get("no_verify"))

    GAME_DEST.mkdir(parents=True, exist_ok=True)
    # SDL3 va como DLL junto al .exe (el paquete mingw de SDL3 es dinamico).
    (GAME_DEST / "game").mkdir(parents=True, exist_ok=True)
    sdl = Path("/app/bin/SDL3.dll")
    if sdl.is_file():
        shutil.copy2(sdl, GAME_DEST / "game" / "SDL3.dll")

    package = GAME_INPUT / "package"
    if package.is_dir() and any(package.rglob("Racing Club+.exe")):
        game_install_package(package, no_verify)
        return
    exe = GAME_INPUT / "exe" / "Racing Club+.exe"
    if exe.is_file():
        shutil.copy2(exe, GAME_DEST / "Racing Club+.exe")
        game_say("usando el .exe ya compilado")
        return
    if (GAME_INPUT / "dump").is_dir() and any((GAME_INPUT / "dump").iterdir()):
        game_install_dump(no_verify)
        return
    # Desarrollador: codigo ya generado y EBOOT.elf en src/re.
    if (GAME_SRC / "re" / "EBOOT.elf").is_file() and any((GAME_SRC / "src" / "recomp" / "full").glob("*.cpp")):
        shutil.copy2(game_compile(), GAME_DEST / "Racing Club+.exe")
        game_say("usando el codigo generado que ya estaba en src/")
        return
    game_die("build.py no preparo ninguna entrada (paquete, dump o .exe)")


if __name__ == "__main__":
    if "--module" in sys.argv[1:]:
        sys.exit(game_module_main())
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
