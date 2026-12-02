#!/usr/bin/env python3
"""build-flatpak.py: construye e instala Racing Club+ como Flatpak.

El paquete del recompilado ya trae el juego (Racing Club+.exe + juego/), así que
este script no compila código del juego: valida ese paquete y lo empaqueta con
flatpak-builder sobre la base org.winehq.Wine. La lógica del wrapper (Toolbox,
runtimes, remoto local, --debug) es la misma que usaban senjin-recomped y
otomedius-recomp.

Uso:
  python3 build-flatpak.py [--debug]
  python3 build-flatpak.py [--debug] "/ruta/Racing Club+ Instalador.zip"
  python3 build-flatpak.py [--debug] "/ruta/Racing Club+"

Si no pasás nada, busca el paquete del recompilado y el ROM en XDG
Downloads/Documents. El ROM es opcional: el paquete del recompilado ya trae el
juego. Los argumentos pueden venir en cualquier orden.

En Fedora Atomic (Silverblue, Bazzite) el script se reejecuta dentro del
contenedor Toolbox "gticlub-recomp", creándolo si hace falta; dentro instala
flatpak/flatpak-builder con dnf si faltan. Usá GTI_TOOLBOX=otro-nombre para
elegir otro contenedor. Sin Toolbox (Debian, Arch, Alpine, Fedora normal,
...) no toca el host: imprime el comando del gestor de paquetes detectado.

--debug instala también el runtime <app-id>.Debug que flatpak-builder separa
del build. Solo sirve con gdb; no hace falta para jugar, por eso no se
instala por defecto.

El resultado se exporta al directorio persistente repo/ y se instala desde
un único remoto local, "gticlub-local", que queda desactivado: como la app
se construye localmente, `flatpak update` no tiene nada que descargar. Para
actualizarla, volvé a ejecutar este script.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
import fnmatch
from pathlib import Path

APP_ID = "io.github.nicobm.GtiClubRecomp"
DEBUG_ID = APP_ID + ".Debug"
LOCAL_REMOTE = "gticlub-local"
EXPECTED_EBOOT_SHA1 = "e9faf331b52770164be0c19f427c10aef747776d"

SCRIPT_PATH = os.path.realpath(os.path.abspath(__file__))
SCRIPT_DIR = os.path.dirname(SCRIPT_PATH)
REPO_DIR = os.environ.get("GTI_REPO") or SCRIPT_DIR
PREBUILT_DIR = os.path.join(REPO_DIR, "prebuilt")
MANIFEST = os.path.join(REPO_DIR, APP_ID + ".json")

RUNTIME_REF = "org.freedesktop.Platform//26.08"
SDK_REF = "org.freedesktop.Sdk//26.08"
WINE_REF = "org.winehq.Wine//stable-26.08"

XDG_SEARCH_DIRS = []

USAGE = """Uso:
  python3 build-flatpak.py [--debug]
  python3 build-flatpak.py [--debug] "/ruta/Racing Club+ Instalador.zip"
  python3 build-flatpak.py [--debug] "/ruta/Racing Club+"

  # El .rar/.zip del ROM es opcional; se acepta en cualquier orden:
  python3 build-flatpak.py "/ruta/Racing Club+ Instalador.zip" "/ruta/GTI Club...rar"
  python3 build-flatpak.py "/ruta/GTI Club...rar" "/ruta/Racing Club+ Instalador.zip"

El paquete del recompilado ya contiene el juego compilado. El script lo empaqueta
en un Flatpak y lo ejecuta con Wine. No compila ni usa RPCS3.

Sin argumentos busca el paquete del recompilado y el ROM en XDG Downloads/Documents.
El ROM no se usa si el paquete ya trae el juego compilado; se acepta para que
puedas pasarlo igual.

Variables de entorno:
  GTI_TOOLBOX          nombre del contenedor Toolbox (gticlub-recomp)
  GTI_PREBUILT         ruta al zip/carpeta del recompilado
  GTI_ROM              ruta al .rar/.zip del ROM (opcional)
  GTI_REPO             raíz del repositorio (por defecto, la del script)
"""


def die(msg):
    sys.stderr.write("\nERROR: %s\n" % msg)
    sys.stderr.flush()
    raise SystemExit(1)


def say(msg):
    print("\n== %s" % msg, flush=True)


def run(cmd, cwd=None, env=None, capture=False, stdin_text=None, check=False):
    """Run a program (never a shell) and return the CompletedProcess."""
    kwargs = {"cwd": cwd, "env": env}
    if capture:
        kwargs["stdout"] = subprocess.PIPE
        kwargs["stderr"] = subprocess.STDOUT
        kwargs["text"] = True
    if stdin_text is not None:
        kwargs["input"] = stdin_text
        kwargs["text"] = True
    p = subprocess.run(cmd, **kwargs)
    if check and p.returncode != 0:
        die("ha fallado: %s" % " ".join(cmd))
    return p


def command_exists(name):
    return shutil.which(name) is not None


# --------------------------------------------------------------- Toolbox


def in_toolbox():
    if os.environ.get("GTI_IN_TOOLBOX") == "1":
        return True
    return os.path.exists("/run/.toolboxenv")


def in_container():
    return os.path.exists("/run/.containerenv") or os.path.exists("/.dockerenv")


def toolbox_has_container(name):
    p = run(["toolbox", "list", "--containers"], capture=True)
    if p.returncode != 0:
        return False
    for line in p.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[1] == name:
            return True
    return False


def os_release_name():
    if not os.path.exists("/etc/os-release"):
        return "your distribution"
    try:
        with open("/etc/os-release", encoding="utf-8", errors="replace") as f:
            data = {}
            for line in f:
                line = line.strip()
                if not line or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                data[key] = val.strip().strip('"')
        return data.get("PRETTY_NAME") or data.get("NAME") or "your distribution"
    except OSError:
        return "your distribution"


# Sistemas sin Toolbx (Debian, Arch, Alpine, Fedora normal, ...): no tocar el
# host, solo explicar el comando del gestor de paquetes local.
def print_install_hint():
    print("  Detectado: %s" % os_release_name(), file=sys.stderr)
    managers = [
        ("rpm-ostree", ["sudo rpm-ostree install flatpak flatpak-builder",
                        "(o instalá Toolbx: sudo rpm-ostree install toolbox, y reiniciá)"]),
        ("apt", ["sudo apt install flatpak flatpak-builder"]),
        ("apt-get", ["sudo apt-get install flatpak flatpak-builder"]),
        ("dnf", ["sudo dnf install flatpak flatpak-builder"]),
        ("yum", ["sudo yum install flatpak flatpak-builder"]),
        ("pacman", ["sudo pacman -S flatpak flatpak-builder"]),
        ("zypper", ["sudo zypper install flatpak flatpak-builder"]),
        ("apk", ["sudo apk add flatpak flatpak-builder"]),
        ("xbps-install", ["sudo xbps-install -S flatpak flatpak-builder"]),
        ("eopkg", ["sudo eopkg install flatpak flatpak-builder"]),
        ("emerge", ["sudo emerge --ask sys-apps/flatpak dev-util/flatpak-builder"]),
        ("nix-env", ["nix-env -iA nixpkgs.flatpak nixpkgs.flatpak-builder"]),
        ("guix", ["guix install flatpak flatpak-builder"]),
    ]
    for prog, commands in managers:
        if command_exists(prog):
            print("  Instalalos con:", file=sys.stderr)
            for cmd in commands:
                print("    %s" % cmd, file=sys.stderr)
            break
    else:
        print("  Instalá los paquetes 'flatpak' y 'flatpak-builder' con el gestor", file=sys.stderr)
        print("  de paquetes de tu distribución.", file=sys.stderr)
    print("  Después volvé a ejecutar este script.", file=sys.stderr)


def parse_args(argv):
    """--debug + rutas; los argumentos se clasifican después, así que el orden da igual."""
    debug = False
    raw = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--debug":
            debug = True
        elif arg == "--":
            raw.extend(argv[i + 1:])
            break
        elif arg in ("-h", "--help"):
            print(USAGE, end="")
            raise SystemExit(0)
        elif arg.startswith("-"):
            die("Opción no reconocida: %s" % arg)
        else:
            raw.append(arg)
        i += 1
    return debug, raw


def install_flatpak_packages():
    """Dentro del Toolbox se instala lo que falte con dnf (Fedora Atomic no
    puede instalarlo en el host, y el Toolbox tiene sudo sin contraseña)."""
    cmd = ["dnf", "install", "-y", "flatpak", "flatpak-builder"]
    if os.geteuid() == 0:
        return run(cmd).returncode == 0
    if not command_exists("sudo"):
        return False
    if run(["sudo"] + cmd).returncode == 0:
        return True
    # Toolbx deja la contraseña vacía. Si `toolbox run` no tiene TTY, sudo -S
    # acepta igualmente un salto de línea sin preguntar.
    return run(["sudo", "-S"] + cmd, stdin_text="\n").returncode == 0


# ---------------------------------------------------- rutas de búsqueda


def build_search_dirs():
    dirs = []
    if command_exists("xdg-user-dir"):
        for key in ("DOCUMENTS", "DOWNLOAD"):
            p = run(["xdg-user-dir", key], capture=True)
            d = p.stdout.strip() if p.returncode == 0 else ""
            if d and d != os.path.expanduser("~") and os.path.isdir(d):
                dirs.append(d)

    conf = os.path.join(os.path.expanduser("~"), ".config", "user-dirs.dirs")
    if os.path.exists(conf):
        home = os.path.expanduser("~")
        try:
            with open(conf, encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if "=" not in line:
                        continue
                    key, val = line.split("=", 1)
                    if key not in ("XDG_DOCUMENTS_DIR", "XDG_DOWNLOAD_DIR"):
                        continue
                    val = val.strip().strip('"')
                    val = val.replace("${HOME}", home)
                    if val.startswith("$HOME"):
                        val = home + val[len("$HOME"):]
                    if os.path.isdir(val) and val != home:
                        dirs.append(val)
        except OSError:
            pass

    home = os.path.expanduser("~")
    for d in (os.path.join(home, "Descargas"), os.path.join(home, "Downloads"),
              os.path.join(home, "Documentos"), os.path.join(home, "Documents")):
        if os.path.isdir(d):
            dirs.append(d)

    seen = set()
    for d in dirs:
        if d not in seen:
            seen.add(d)
            XDG_SEARCH_DIRS.append(d)


def resolve_path(path):
    if not path:
        return None
    if os.path.exists(path):
        return os.path.realpath(path)
    search = [os.getcwd()] + XDG_SEARCH_DIRS
    for d in search:
        cand = os.path.join(d, path)
        if os.path.exists(cand):
            return os.path.realpath(cand)
    base = os.path.basename(path)
    if base and base != path:
        for d in search:
            cand = os.path.join(d, base)
            if os.path.exists(cand):
                return os.path.realpath(cand)
    return None


def _walk_limited(root, max_depth):
    """os.walk con profundidad máxima (equivale a `find -maxdepth`)."""
    root = os.path.abspath(root)
    for cur, dirs, files in os.walk(root):
        rel = os.path.relpath(cur, root)
        depth = 0 if rel == "." else rel.count(os.sep) + 1
        if depth >= max_depth:
            dirs[:] = []
        yield cur, dirs, files, depth


def _zip_kind(path):
    try:
        with zipfile.ZipFile(path) as z:
            names = [n.replace("\\", "/") for n in z.namelist()]
    except (OSError, zipfile.BadZipFile):
        return "unknown"
    prebuilt = any(n.endswith("Racing Club+/Racing Club+.exe") for n in names)
    rom = any("NPEB" in n.upper() or n.lower().endswith(".pkg") or
              "GTI CLUB" in n.upper() or n.lower().endswith(".r00") for n in names)
    if prebuilt:
        return "prebuilt"
    if rom:
        return "rom"
    return "unknown"


def classify_path(path, sources):
    """Clasifica una ruta como paquete del recompilado o ROM. Devuelve True si la reconoce."""
    if os.path.isdir(path):
        if os.path.isfile(os.path.join(path, "Racing Club+.exe")):
            sources["prebuilt"] = path
            return True
        for cur, _dirs, files, depth in _walk_limited(path, 3):
            if "Racing Club+.exe" in files and os.path.basename(os.path.dirname(os.path.join(cur, "Racing Club+.exe"))) == "Racing Club+":
                sources["prebuilt"] = cur
                return True
        if os.path.isdir(os.path.join(path, "NPEB00060")):
            sources["rom"] = path
            return True
        for cur, dirs, files, depth in _walk_limited(path, 3):
            if "NPEB00060" in dirs:
                sources["rom"] = path
                return True
            for f in files:
                low = f.lower()
                if low.endswith(".pkg") or low.endswith(".r00") or "npeb" in low:
                    sources["rom"] = path
                    return True
        return False

    if not os.path.isfile(path):
        return False
    low = path.lower()
    if low.endswith(".rar"):
        sources["rom"] = path
        return True
    if low.endswith(".zip"):
        kind = _zip_kind(path)
        if kind == "prebuilt":
            sources["prebuilt"] = path
            return True
        if kind == "rom":
            sources["rom"] = path
            return True
    return False


def _find_first(root, max_depth, predicate):
    for cur, dirs, files, depth in _walk_limited(root, max_depth):
        for f in files:
            full = os.path.join(cur, f)
            if predicate(full, f):
                return full
    return None


def auto_detect_sources(sources):
    if not sources["prebuilt"] and os.path.isfile(os.path.join(PREBUILT_DIR, "Racing Club+.exe")):
        sources["prebuilt"] = PREBUILT_DIR

    if not sources["prebuilt"]:
        for d in XDG_SEARCH_DIRS:
            if not os.path.isdir(d):
                continue
            found = _find_first(d, 2, lambda full, f: fnmatch.fnmatch(f.lower(), "racing club+*.zip"))
            if found:
                sources["prebuilt"] = found
                break

    if not sources["prebuilt"]:
        for d in XDG_SEARCH_DIRS:
            if not os.path.isdir(d):
                continue
            for cur, _dirs, files, depth in _walk_limited(d, 3):
                if "Racing Club+.exe" in files:
                    sources["prebuilt"] = cur
                    break
            if sources["prebuilt"]:
                break

    if not sources["rom"]:
        for d in XDG_SEARCH_DIRS:
            if not os.path.isdir(d):
                continue
            def is_rom(full, f):
                low = f.lower()
                return ((fnmatch.fnmatch(low, "*npeb*00060*.rar") or fnmatch.fnmatch(low, "*npeb*00060*.zip") or
                         fnmatch.fnmatch(low, "*gti*club*.rar") or fnmatch.fnmatch(low, "*gti*club*.zip")) and
                        full != sources["prebuilt"])
            found = _find_first(d, 2, is_rom)
            if found:
                sources["rom"] = found
                break


def parse_inputs(raw):
    sources = {"prebuilt": "", "rom": ""}

    prebuilt = os.environ.get("GTI_PREBUILT")
    if prebuilt:
        res = resolve_path(prebuilt)
        if not res:
            die("GTI_PREBUILT no existe: %s" % prebuilt)
        if not classify_path(res, sources):
            die("GTI_PREBUILT no es un zip del recompilado ni un ROM válido: %s" % res)

    rom = os.environ.get("GTI_ROM")
    if rom:
        res = resolve_path(rom)
        if not res:
            die("GTI_ROM no existe: %s" % rom)
        if not classify_path(res, sources):
            sources["rom"] = res

    i = 0
    while i < len(raw):
        found = False
        for j in range(len(raw) - 1, i - 1, -1):
            cand = " ".join(raw[i:j + 1])
            res = resolve_path(cand)
            if res and classify_path(res, sources):
                i = j + 1
                found = True
                break
        if not found:
            res = resolve_path(raw[i])
            if res and classify_path(res, sources):
                i += 1
                found = True
        if not found:
            die("No reconozco el archivo: %s\n"
                "Pasá el zip del recompilado (con Racing Club+/Racing Club+.exe) y/o el .rar/.zip del ROM.\n"
                "Si el nombre tiene espacios o apóstrofo, ponelo entre comillas dobles." % raw[i])

    auto_detect_sources(sources)

    if not sources["prebuilt"]:
        die("No encuentro el recompilado con Racing Club+/Racing Club+.exe.\n"
            "El .rar/.zip del ROM solo no alcanza para el juego completo: necesitás el recompilado "
            "(o el EBOOT.elf/build).\n"
            "Pasalo así:\n"
            '  python3 build-flatpak.py "/ruta/Racing Club+ Instalador.zip" "/ruta/GTI Club...rar"')

    print("Recompilado: %s" % sources["prebuilt"])
    if sources["rom"]:
        print("ROM del juego: %s" % sources["rom"])
        print("  (no se usa: el recompilado ya trae el juego y los datos)")
    return sources


# ---------------------------------------------------- paquete del juego


def extract_prebuilt_from_zip(zip_path):
    shutil.rmtree(PREBUILT_DIR, ignore_errors=True)
    os.makedirs(PREBUILT_DIR, exist_ok=True)
    say("Extrayendo el juego compilado de %s" % os.path.basename(zip_path))
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        marker = None
        for n in names:
            nn = n.replace("\\", "/")
            if nn.endswith("Racing Club+/Racing Club+.exe"):
                marker = nn[:-len("Racing Club+.exe")]
                break
        if marker is None:
            die("no encuentro Racing Club+/Racing Club+.exe en el zip")

        count = 0
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            if not name.startswith(marker):
                continue
            rel = name[len(marker):]
            if not rel or rel.endswith("/"):
                continue
            out = os.path.join(PREBUILT_DIR, rel)
            parent = os.path.dirname(out)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with z.open(info) as r, open(out, "wb") as w:
                shutil.copyfileobj(r, w)
            mode = (info.external_attr >> 16) & 0o777
            if mode:
                os.chmod(out, mode | 0o600)
            if rel.endswith(".exe") or mode & 0o111:
                os.chmod(out, os.stat(out).st_mode | 0o111)
            count += 1
        print("  %d archivos" % count)


def copy_prebuilt_from_dir(src):
    say("Copiando el juego compilado desde %s" % src)
    shutil.rmtree(PREBUILT_DIR, ignore_errors=True)
    os.makedirs(PREBUILT_DIR, exist_ok=True)
    shutil.copytree(src, PREBUILT_DIR, dirs_exist_ok=True, symlinks=True)


def tune_prebuilt_ini():
    ini = os.path.join(PREBUILT_DIR, "gtiport.ini")
    if not os.path.isfile(ini):
        return
    # El ini del autor viene en 4K/fullscreen/72 Hz; en otra GPU eso puede
    # quedar en negro o comer CPU. Arrancamos en ventana 720p/60 y se cambia
    # desde el menú F1 del juego.
    #
    # AA/sharpen en 1 fuerza el present por shader. Con ambos en 0 se usa
    # glBlitFramebuffer directo, que en AMD/Mesa (y llvmpipe) deja la ventana
    # blanca; con el shader se ven los logos (aunque el hardware AMD siga
    # fallando por el renderer RSX).
    values = {
        "pantalla_completa": "0",
        "resolucion_interna": "1",
        "imagenes_por_segundo": "60",
        "pantalla_120hz": "0",
        "antialiasing": "1",
        "nitidez": "1",
        "filtrado_anisotropo": "0",
    }
    try:
        with open(ini, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines(True)
        out = []
        for line in lines:
            replaced = False
            for key, val in values.items():
                if re.match(r"^%s=" % re.escape(key), line):
                    out.append("%s=%s\n" % (key, val))
                    replaced = True
                    break
            if not replaced:
                out.append(line)
        with open(ini, "w", encoding="utf-8") as f:
            f.writelines(out)
    except OSError as e:
        print("aviso: no se pudo ajustar %s (%s)" % (ini, e), file=sys.stderr)


def sha1_of(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def verify_prebuilt():
    if not os.path.isfile(os.path.join(PREBUILT_DIR, "Racing Club+.exe")):
        die("Falta %s." % os.path.join(PREBUILT_DIR, "Racing Club+.exe"))
    if not os.path.isfile(os.path.join(PREBUILT_DIR, "juego", "EBOOT.elf")):
        die("Falta %s." % os.path.join(PREBUILT_DIR, "juego", "EBOOT.elf"))
    if not os.path.isdir(os.path.join(PREBUILT_DIR, "juego", "USRDIR", "data", "cars")):
        die("Falta %s." % os.path.join(PREBUILT_DIR, "juego", "USRDIR", "data", "cars"))
    if not os.path.isdir(os.path.join(PREBUILT_DIR, "juego", "USRDIR", "shadercache")):
        die("Falta %s." % os.path.join(PREBUILT_DIR, "juego", "USRDIR", "shadercache"))

    sha = sha1_of(os.path.join(PREBUILT_DIR, "juego", "EBOOT.elf"))
    if sha != EXPECTED_EBOOT_SHA1:
        die("El EBOOT.elf no es el oficial 1.02 (SHA1 %s, esperado %s)." % (sha, EXPECTED_EBOOT_SHA1))

    exe_size = os.path.getsize(os.path.join(PREBUILT_DIR, "Racing Club+.exe"))
    say("Juego compilado listo: %s" % PREBUILT_DIR)
    print("  Racing Club+.exe: %d MB" % (exe_size // 1024 // 1024))
    print("  EBOOT.elf: SHA1 correcto")
    print("  Datos y shadercache: presentes")

    tune_prebuilt_ini()


def prepare_prebuilt(path):
    if (os.path.isdir(path) and os.path.isdir(PREBUILT_DIR) and
            os.path.realpath(path) == os.path.realpath(PREBUILT_DIR)):
        verify_prebuilt()
        return
    if os.path.isdir(path):
        if os.path.isfile(os.path.join(path, "Racing Club+.exe")):
            copy_prebuilt_from_dir(path)
        elif os.path.isfile(os.path.join(path, "Racing Club", "Racing Club+.exe")):
            copy_prebuilt_from_dir(os.path.join(path, "Racing Club"))
        else:
            die("%s no contiene Racing Club+/Racing Club+.exe." % path)
    elif os.path.isfile(path):
        if path.lower().endswith(".zip"):
            extract_prebuilt_from_zip(path)
        else:
            die("El paquete debe ser un .zip del recompilado o una carpeta Racing Club+.")
    else:
        die("No encuentro %s." % path)
    verify_prebuilt()


# ------------------------------------------------------- runtimes de Flatpak


def flatpak_ref_installed(ref):
    return run(["flatpak", "info", ref], capture=True).returncode == 0


def flatpak_has_remote(scope, name):
    # `flatpak remotes` oculta los remotos desactivados salvo con
    # --show-disabled, y gticlub-local queda desactivado entre builds. Sin eso,
    # una segunda ejecución no encontraría el remoto y `remote-add` fallaría
    # con "Remote gticlub-local already exists". Flatpak antiguos no tienen
    # --show-disabled: se usa la lista normal como respaldo.
    p = run(["flatpak", "remotes", scope, "--show-disabled", "--columns=name"], capture=True)
    if p.returncode != 0:
        p = run(["flatpak", "remotes", scope, "--columns=name"], capture=True)
    if p.returncode != 0:
        return False
    return any(line.strip() == name for line in p.stdout.splitlines())


def install_flatpak_ref(ref):
    if flatpak_ref_installed(ref):
        return True

    remotes = ["flathub", "flathub-verified_floss", "flathub-floss", "fedora"]

    # Preferir la instalación de usuario: no necesita root y es la misma que usa
    # flatpak-builder --user.
    for remote in remotes:
        if flatpak_has_remote("--user", remote):
            print("Instalando %s desde %s (usuario)..." % (ref, remote))
            if run(["flatpak", "install", "-y", "--user", remote, ref]).returncode == 0:
                if flatpak_ref_installed(ref):
                    return True

    # Fedora suele configurar sus remotos a nivel de sistema, y --user no puede
    # usar un remoto de sistema. Probar después la instalación de sistema.
    for remote in remotes:
        if flatpak_has_remote("--system", remote):
            print("Instalando %s desde %s (sistema)..." % (ref, remote))
            if run(["flatpak", "install", "-y", remote, ref]).returncode == 0:
                if flatpak_ref_installed(ref):
                    return True

    # Último recurso: añadir Flathub como remoto de usuario e instalar ahí.
    if not flatpak_has_remote("--user", "flathub"):
        print("Añadiendo el remoto Flathub (usuario)...")
        if run(["flatpak", "remote-add", "--if-not-exists", "--user", "flathub",
                "https://flathub.org/repo/flathub.flatpakrepo"]).returncode == 0:
            print("Instalando %s desde flathub (usuario)..." % ref)
            if run(["flatpak", "install", "-y", "--user", "flathub", ref]).returncode == 0:
                if flatpak_ref_installed(ref):
                    return True

    print("error: no se pudo instalar %s" % ref, file=sys.stderr)
    print("  instalalo manualmente con:", file=sys.stderr)
    print("    flatpak install -y flathub %s %s %s" % (RUNTIME_REF, SDK_REF, WINE_REF), file=sys.stderr)
    print("  (o añadí Flathub a tu instalación de usuario y usá --user)", file=sys.stderr)
    return False


def install_runtimes():
    say("Comprobando los runtimes de Flatpak")
    if not install_flatpak_ref(RUNTIME_REF):
        raise SystemExit(1)
    if not install_flatpak_ref(SDK_REF):
        raise SystemExit(1)
    if not install_flatpak_ref(WINE_REF):
        raise SystemExit(1)


# ------------------------------------------- build, export e instalación


def flatpak_origin_of(ref):
    p = run(["flatpak", "info", "--user", "--show-origin", ref], capture=True)
    if p.returncode != 0:
        return ""
    text = p.stdout.strip()
    for line in text.splitlines():
        if line.strip().startswith("Origin:"):
            return line.split(":", 1)[1].strip()
    return text.splitlines()[-1].strip() if text else ""


# Remotos *-origin que dejó una instalación anterior hecha con
# `flatpak-builder --install`. Se borran después de reinstalar las refs desde
# gticlub-local, nunca antes: borrarlos primero dejaría a `flatpak update` con
# refs cuyo origen no existe.
def collect_stale_origins():
    origins = []
    p = run(["flatpak", "list", "--user", "--all", "--columns=ref"], capture=True)
    refs = p.stdout.splitlines() if p.returncode == 0 else []
    # `flatpak list --columns=ref` imprime las refs sin el prefijo de tipo
    # (io.github.nicobm.GtiClubRecomp/x86_64/master), al contrario que
    # `flatpak remote-ls`; se aceptan las dos formas.
    for ref in refs:
        ref = ref.strip()
        if not ref:
            continue
        plain = ref
        if plain.startswith("app/"):
            plain = plain[len("app/"):]
        elif plain.startswith("runtime/"):
            plain = plain[len("runtime/"):]
        if not (plain.startswith(APP_ID + "/") or plain.startswith(DEBUG_ID + "/")):
            continue
        origin = flatpak_origin_of(ref)
        if not origin or origin == "-" or origin == LOCAL_REMOTE:
            continue
        if not origin.endswith("-origin"):
            continue
        if origin not in origins:
            origins.append(origin)
    return origins


def build_flatpak():
    say("Construyendo %s (tarda unos minutos)" % APP_ID)
    repo = os.path.join(os.getcwd(), "repo")
    p = run(["flatpak-builder", "--user", "--force-clean", "--disable-rofiles-fuse",
             "--repo=" + repo, "build-dir", MANIFEST])
    if p.returncode != 0:
        die("La construcción del Flatpak falló.")


def _local_remote_refs():
    repo = os.path.join(os.getcwd(), "repo")
    refs = []
    p = run(["flatpak", "remote-ls", "--user", "--all", "--columns=ref", LOCAL_REMOTE], capture=True)
    if p.returncode == 0 and p.stdout.strip():
        for ref in p.stdout.splitlines():
            ref = ref.strip()
            if not ref:
                continue
            if ref.startswith("app/" + APP_ID + "/"):
                refs.append(ref)
            elif ref.startswith(APP_ID + "/"):
                refs.append("app/" + ref)
            elif ref.startswith("runtime/" + DEBUG_ID + "/"):
                refs.append(ref)
            elif ref.startswith(DEBUG_ID + "/"):
                refs.append("runtime/" + ref)
    else:
        # El remoto no se pudo listar: usar las refs que acaba de escribir la
        # exportación (repo/refs/heads/<kind>/<id>/<arch>/<branch>).
        for kind, app in (("app", APP_ID), ("runtime", DEBUG_ID)):
            base = os.path.join(repo, "refs", "heads", kind, app)
            if not os.path.isdir(base):
                continue
            for arch in sorted(os.listdir(base)):
                arch_dir = os.path.join(base, arch)
                if not os.path.isdir(arch_dir):
                    continue
                for branch in sorted(os.listdir(arch_dir)):
                    if os.path.isfile(os.path.join(arch_dir, branch)):
                        refs.append("%s/%s/%s/%s" % (kind, app, arch, branch))
    return refs


def install_user_app(with_debug, stale_origins):
    say("Instalando %s desde el remoto local %s" % (APP_ID, LOCAL_REMOTE))

    if run(["flatpak", "info", "--system", APP_ID], capture=True).returncode == 0:
        say("Aviso: hay una instalación del sistema anterior de %s." % APP_ID)
        print('Para que "flatpak run" use la de usuario, quitá la del sistema:')
        print("  flatpak uninstall --system %s" % APP_ID)
        print("  flatpak remote-delete --system --force %s" % LOCAL_REMOTE)

    repo_dir = os.path.join(os.getcwd(), "repo")
    repo_uri = Path(os.path.abspath(repo_dir)).as_uri()

    # No agregar --no-enumerate: flatpak oculta las refs de un remoto
    # no-enumerate en `flatpak remote-ls` salvo que tenga un xa.main-ref (ver
    # flatpak_dir_list_remote_refs), y `flatpak remote-add` no lo pone, así que
    # el remoto aparecería vacío. En cambio se desactiva después de instalar,
    # lo que también lo mantiene fuera de las tiendas y de las actualizaciones.
    if flatpak_has_remote("--user", LOCAL_REMOTE):
        p = run(["flatpak", "remote-modify", "--user", "--no-gpg-verify", "--no-use-for-deps",
                 "--enumerate", "--enable", "--url=" + repo_uri, LOCAL_REMOTE])
        if p.returncode != 0:
            die("No se pudo modificar el remoto local de usuario.")
    else:
        p = run(["flatpak", "remote-add", "--user", "--no-gpg-verify", "--no-use-for-deps",
                 LOCAL_REMOTE, repo_uri])
        if p.returncode != 0:
            die("No se pudo añadir el remoto local de usuario.")

    # Instalar la app, más el runtime de debug solo con --debug: instalar la app
    # no arrastra su extensión de debug.
    refs = []
    for ref in _local_remote_refs():
        is_debug = ref.startswith("runtime/" + DEBUG_ID + "/") or ref.startswith(DEBUG_ID + "/")
        if is_debug and not with_debug:
            continue
        refs.append(ref)

    if not refs:
        die("%s (%s) no ofrece %s.\n  comprobalo con: flatpak remote-ls --user %s" %
            (LOCAL_REMOTE, repo_uri, APP_ID, LOCAL_REMOTE))

    p = run(["flatpak", "install", "--user", "--reinstall", "--noninteractive", LOCAL_REMOTE] + refs)
    if p.returncode != 0:
        die("No se pudo instalar el Flatpak en el usuario.")

    p = run(["flatpak", "list", "--user", "--app", "--columns=application"], capture=True)
    apps = [line.strip() for line in p.stdout.splitlines()] if p.returncode == 0 else []
    if APP_ID not in apps:
        print("aviso: el Flatpak se construyó pero no aparece instalado en el usuario.", file=sys.stderr)

    # El runtime de debug es opcional: quitar el que haya dejado un build
    # anterior (o una instalación manual) para que deje de aparecer como
    # runtime fijado en `flatpak uninstall --unused`. Con --debug se conserva.
    if not with_debug:
        p = run(["flatpak", "list", "--user", "--all", "--columns=ref"], capture=True)
        if p.returncode == 0:
            for ref in p.stdout.splitlines():
                ref = ref.strip()
                plain = ref[len("runtime/"):] if ref.startswith("runtime/") else ref
                if not plain.startswith(DEBUG_ID + "/"):
                    continue
                print("Quitando el runtime de debug %s (usá --debug para conservarlo)..." % ref)
                run(["flatpak", "uninstall", "--user", "-y", "--noninteractive", ref], capture=True)

    # Los builds locales se actualizan ejecutando este script, no con
    # `flatpak update`.
    if run(["flatpak", "remote-modify", "--user", "--disable", LOCAL_REMOTE]).returncode != 0:
        print("aviso: no se pudo desactivar el remoto %s" % LOCAL_REMOTE, file=sys.stderr)

    # Ahora los antiguos remotos *-origin ya no tienen refs instaladas. --force
    # es lo que hace efectivo el borrado: sin él flatpak se niega (y pide
    # quitar las refs) cuando un remoto todavía tiene refs instaladas.
    for remote in stale_origins:
        if not flatpak_has_remote("--user", remote):
            continue
        p = run(["flatpak", "list", "--user", "--all", "--columns=origin"], capture=True)
        origins = [line.strip() for line in p.stdout.splitlines()] if p.returncode == 0 else []
        if remote in origins:
            print("aviso: %s sigue siendo el origen de una ref instalada; se conserva" % remote,
                  file=sys.stderr)
            continue
        print("Quitando el remoto Flatpak antiguo %s..." % remote)
        if run(["flatpak", "remote-delete", "--user", "--force", "--noninteractive",
                remote], capture=True).returncode != 0:
            print("aviso: no se pudo quitar el remoto Flatpak %s" % remote, file=sys.stderr)


def print_summary():
    print("""
Racing Club+ está instalado como Flatpak de usuario:

  flatpak run --user %s

Los datos, partidas y ajustes se guardan en:
  ~/.var/app/%s/data/racing-club/game

Para desinstalarlo:
  flatpak uninstall --user %s
  flatpak remote-delete --user --force %s
  rm -rf ~/.var/app/%s""" % (APP_ID, APP_ID, APP_ID, LOCAL_REMOTE, APP_ID))


# ---------------------------------------------------------------- principal


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    with_debug, raw = parse_args(argv)

    # En Fedora Atomic, flatpak-builder vive en un Toolbox. El --assumeyes
    # global hace que `toolbox create` descargue la imagen Fedora sin
    # preguntar. La instancia interna instala flatpak-builder con dnf si falta.
    if (not in_toolbox() and not in_container() and
            (not command_exists("flatpak") or not command_exists("flatpak-builder"))):
        if not command_exists("toolbox"):
            print("error: falta flatpak y/o flatpak-builder, y toolbox no está disponible.",
                  file=sys.stderr)
            print_install_hint()
            raise SystemExit(1)
        name = os.environ.get("GTI_TOOLBOX", "gticlub-recomp")
        if not toolbox_has_container(name):
            print("Creando el contenedor Toolbox %s..." % name)
            print("  (la imagen Fedora de Toolbox se descarga automáticamente si hace falta)")
            run(["toolbox", "--assumeyes", "create", "--container", name], check=True)
        print("Entrando en el contenedor Toolbox %s..." % name)
        # Pasar los argumentos otra vez: la instancia interna vuelve a parsearlos
        # y, si no, perdería --debug y las rutas.
        inner = (["--debug"] if with_debug else []) + ["--"] + raw
        os.execvp("toolbox", ["toolbox", "run", "--container", name, "--",
                              "env", "GTI_IN_TOOLBOX=1", SCRIPT_PATH] + inner)

    os.chdir(SCRIPT_DIR)

    if not command_exists("flatpak") or not command_exists("flatpak-builder"):
        if in_toolbox() and command_exists("dnf"):
            print("Instalando flatpak y flatpak-builder en el Toolbox...")
            if not install_flatpak_packages():
                print("error: no se pudo instalar flatpak/flatpak-builder automáticamente.",
                      file=sys.stderr)
                print_install_hint()
                raise SystemExit(1)
    if not command_exists("flatpak"):
        print("error: flatpak no está instalado.", file=sys.stderr)
        print_install_hint()
        raise SystemExit(1)
    if not command_exists("flatpak-builder"):
        print("error: flatpak-builder no está instalado.", file=sys.stderr)
        print_install_hint()
        raise SystemExit(1)
    # El propio script es Python; este chequeo queda por si se llama desde un
    # entorno sin intérprete (el lanzador del Flatpak también es Python).
    if not command_exists("python3") and not command_exists("python"):
        print("error: hace falta python3 para preparar el paquete y el remoto local.",
              file=sys.stderr)
        raise SystemExit(1)

    if not os.path.isfile(MANIFEST):
        die("No encuentro %s." % MANIFEST)
    if not os.path.isfile(os.path.join(REPO_DIR, "flatpak", "racing-club-launch")):
        die("No encuentro %s." % os.path.join(REPO_DIR, "flatpak", "racing-club-launch"))

    build_search_dirs()
    sources = parse_inputs(raw)
    prepare_prebuilt(sources["prebuilt"])

    install_runtimes()
    stale_origins = collect_stale_origins()
    build_flatpak()
    install_user_app(with_debug, stale_origins)
    print_summary()


if __name__ == "__main__":
    main()
