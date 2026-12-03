#!/usr/bin/env python3
"""Lanzador de Racing Club+ dentro del Flatpak.

El Flatpak no tiene acceso al home, a ~/Descargas ni a ~/Documentos: los datos
del juego se importan por el portal de documentos de Flatpak
(`flatpak run --file-forwarding ... @@ paquete @@`, o abriendo el paquete con
"Racing Club+") y se copian a la carpeta de datos privada de la app. A partir de ahi el juego corre con el Wine del
runtime, 100 % Wayland y sin red.

Uso:
  racing-club-launch.py                  # juega (pide el paquete la 1. vez)
  racing-club-launch.py --import PAQUETE # importa un .zip/.7z/.rar o carpeta
  racing-club-launch.py -- --opcion-del-juego

El paquete puede venir del portal: `flatpak run --file-forwarding ... @@ RUTA @@`.
"""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

APP_ID = "io.github.nicobm.GtiClubRecomp"
SRC_GAME = "/app/share/racing-club/game"
SRC_EXE = "/app/share/racing-club/Racing Club+.exe"
EXPECTED_EBOOT_SHA1 = "e9faf331b52770164be0c19f427c10aef747776d"

DATA_HOME = os.environ.get("XDG_DATA_HOME") or os.path.join(
    os.path.expanduser("~"), ".var", "app", APP_ID, "data")
BASE_DIR = os.path.join(DATA_HOME, "racing-club")
GAME_DIR = os.path.join(BASE_DIR, "game")
PREFIX_DIR = os.path.join(DATA_HOME, "wineprefix")


def say(msg):
    print("Racing Club+: " + msg, flush=True)


def warn(msg):
    print("Racing Club+: " + msg, file=sys.stderr, flush=True)


# ------------------------------------------------------------------ ficheros


def copiar_sin_pisar(src, dst):
    """`cp -rn`: copia lo que falta y no toca ajustes ni partidas existentes."""
    os.makedirs(dst, exist_ok=True)
    for entry in os.scandir(src):
        target = os.path.join(dst, entry.name)
        if entry.is_dir(follow_symlinks=False):
            copiar_sin_pisar(entry.path, target)
        elif not os.path.exists(target):
            try:
                if entry.is_symlink():
                    os.symlink(os.readlink(entry.path), target)
                else:
                    shutil.copy2(entry.path, target)
            except OSError:
                pass


def chmod_u_w(root):
    for cur, dirs, files in os.walk(root):
        for name in dirs + files:
            try:
                mode = os.stat(os.path.join(cur, name)).st_mode
                os.chmod(os.path.join(cur, name), mode | 0o200)
            except OSError:
                pass


def _extraer_zip(zip_path, dest):
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p not in ("", ".", "..")]
            if not parts:
                continue
            out = os.path.join(dest, *parts)
            if name.endswith("/"):
                os.makedirs(out, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(info) as r, open(out, "wb") as w:
                shutil.copyfileobj(r, w)


def _extraer_con_7z(path, dest):
    seven = shutil.which("7z") or shutil.which("7zz") or "/app/bin/7z"
    if not os.path.isfile(seven):
        raise RuntimeError("hace falta 7z para abrir " + os.path.basename(path))
    r = subprocess.run([seven, "x", "-y", "-o" + dest, path], stdout=subprocess.DEVNULL,
                       stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        raise RuntimeError("7z no pudo extraer el paquete: " + (r.stderr or "").strip())


def _buscar_raiz(root):
    """Carpeta que contiene juego/EBOOT.elf (o Racing Club+.exe)."""
    candidatos = []
    for cur, dirs, files in os.walk(root):
        if os.path.basename(cur) == "juego" and "EBOOT.elf" in files:
            candidatos.append(os.path.dirname(cur))
        elif "Racing Club+.exe" in files and os.path.isdir(os.path.join(cur, "juego")):
            candidatos.append(cur)
    if not candidatos:
        return root
    candidatos.sort(key=lambda p: (p.count(os.sep), p))
    return candidatos[0]


def importar(src):
    """Copia un paquete (zip/7z/rar o carpeta) a GAME_DIR sin pisar lo del usuario."""
    os.makedirs(BASE_DIR, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="import-", dir=BASE_DIR)
    try:
        say("importando " + os.path.basename(src) + " (una vez)...")
        if os.path.isdir(src):
            shutil.copytree(src, tmp, dirs_exist_ok=True, symlinks=True)
        elif zipfile.is_zipfile(src):
            _extraer_zip(src, tmp)
        else:
            _extraer_con_7z(src, tmp)
        root = _buscar_raiz(tmp)
        if not os.path.isfile(os.path.join(root, "juego", "EBOOT.elf")) and \
                not os.path.isfile(os.path.join(root, "juego", "USRDIR", "EBOOT.BIN")):
            raise RuntimeError("el paquete no contiene juego/EBOOT.elf (usa el paquete recompilado)")
        os.makedirs(GAME_DIR, exist_ok=True)
        copiar_sin_pisar(root, GAME_DIR)
        chmod_u_w(GAME_DIR)
        say("juego importado en " + GAME_DIR)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _valido(path):
    return (os.path.isfile(os.path.join(path, "juego", "EBOOT.elf")) and
            os.path.isdir(os.path.join(path, "juego", "USRDIR", "data")))


def verificar_eboot():
    path = os.path.join(GAME_DIR, "juego", "EBOOT.elf")
    if not os.path.isfile(path):
        return
    if os.environ.get("RACING_CLUB_SKIP_VERIFY") == "1":
        return
    import hashlib
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    if h.hexdigest() != EXPECTED_EBOOT_SHA1:
        warn("el EBOOT.elf no es el oficial 1.02 (SHA1 %s)." % h.hexdigest())
        warn("si es tu copia, arranca con --env=RACING_CLUB_SKIP_VERIFY=1.")


def asegurar_juego(pedido):
    # 1) Datos incluidos en el Flatpak al construirlo (build.py con paquete o dump).
    if _valido(SRC_GAME) and not _valido(GAME_DIR):
        say("copiando el juego a la carpeta de datos (primera vez)...")
        copiar_sin_pisar(SRC_GAME, GAME_DIR)
        chmod_u_w(GAME_DIR)

    # 2) Importar lo que venga por el portal / argumento.
    if not _valido(GAME_DIR):
        path = pedido
        if not path and os.environ.get("RACING_CLUB_PACKAGE"):
            path = os.environ["RACING_CLUB_PACKAGE"]
        if not path:
            warn("faltan los datos del juego.")
            warn("abri el paquete con Racing Club+ (boton derecho > Abrir con),")
            warn("o pasa la ruta por el portal:")
            warn("  flatpak run --file-forwarding %s @@ /ruta/RacingClubPlus-Instalador.zip @@" % APP_ID)
            return 1
        try:
            importar(path)
        except (OSError, RuntimeError, zipfile.BadZipFile) as exc:
            warn("no pude importar el paquete: %s" % exc)
            return 1

    if not _valido(GAME_DIR):
        warn("el juego sigue incompleto: falta juego/EBOOT.elf o juego/USRDIR/data.")
        return 1
    verificar_eboot()

    # SDL3 va como DLL junto al .exe (build.py la copia a /app/share/.../game).
    os.makedirs(GAME_DIR, exist_ok=True)
    if os.path.isdir(SRC_GAME):
        for name in os.listdir(SRC_GAME):
            if name.lower().endswith(".dll"):
                try:
                    shutil.copy2(os.path.join(SRC_GAME, name), os.path.join(GAME_DIR, name))
                except OSError:
                    pass

    # 3) El .exe compilado viaja en /app (build.py) o viene en el paquete.
    exe = os.path.join(GAME_DIR, "Racing Club+.exe")
    if os.path.isfile(SRC_EXE):
        try:
            if (not os.path.isfile(exe) or
                    os.path.getsize(exe) != os.path.getsize(SRC_EXE)):
                shutil.copy2(SRC_EXE, exe)
        except OSError as exc:
            warn("no pude copiar el ejecutable: %s" % exc)
    if not os.path.isfile(exe):
        warn("falta Racing Club+.exe: el paquete debe traerlo o compilalo con build.py.")
        return 1
    return 0


# ------------------------------------------------------------------ ajustes


def arreglar_ini(ini):
    """Con AA y nitidez en 0 el present directo deja la ventana en blanco."""
    try:
        lines = open(ini, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return
    tiene_aa0 = any(line.strip() == "antialiasing=0" for line in lines)
    tiene_ni0 = any(line.strip() == "nitidez=0" for line in lines)
    if not (tiene_aa0 and tiene_ni0):
        return
    say("activando present por shader (evita ventana blanca)...")
    out = ["antialiasing=1" if line.startswith("antialiasing=") else line for line in lines]
    try:
        open(ini, "w", encoding="utf-8").write("\n".join(out) + "\n")
    except OSError:
        pass


def es_virtio():
    if os.environ.get("RACING_CLUB_VIRTIO", "0") == "1":
        return True
    for uevent in glob.glob("/sys/class/drm/card*/device/uevent"):
        try:
            if "virtio" in open(uevent, encoding="utf-8", errors="replace").read().lower():
                return True
        except OSError:
            pass
    return False


def elegir_renderizador(is_virtio):
    renderer = os.environ.get("RACING_CLUB_RENDERER") or os.environ.get("RENDERER") or ""
    if os.environ.get("RACING_CLUB_SOFTWARE_GL", "0") == "1":
        return "soft"
    if renderer:
        return renderer
    return "gl" if is_virtio else "vulkan"


# ------------------------------------------------------------------ principal


def main(argv):
    pedido = ""
    game_args = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":
            game_args = argv[i + 1:]
            break
        if arg == "@@":
            i += 1
            continue
        if arg in ("--import", "--package"):
            if i + 1 >= len(argv):
                warn("%s necesita una ruta." % arg)
                return 2
            pedido = argv[i + 1]
            i += 2
            continue
        if arg in ("-h", "--help"):
            print(__doc__.strip())
            return 0
        if arg.startswith("-"):
            warn("opcion desconocida: %s (las opciones del juego van despues de --)" % arg)
            return 2
        pedido = arg
        i += 1

    os.makedirs(BASE_DIR, exist_ok=True)
    if asegurar_juego(pedido) != 0:
        return 1

    if not os.environ.get("WAYLAND_DISPLAY"):
        warn("hace falta una sesion Wayland (este Flatpak no incluye X11).")
        return 1

    ini = os.path.join(GAME_DIR, "gtiport.ini")
    if os.path.isfile(ini):
        arreglar_ini(ini)

    os.environ["WINEPREFIX"] = PREFIX_DIR
    os.environ["WINEARCH"] = "win64"
    os.environ["WINEDEBUG"] = os.environ.get("RACING_CLUB_WINEDEBUG") or "-all"
    os.environ["SPUS"] = os.environ.get("SPUS") or "4"
    os.environ["SDL_AUDIO_DEVICE_SAMPLE_FRAMES"] = os.environ.get(
        "SDL_AUDIO_DEVICE_SAMPLE_FRAMES") or "1024"
    os.environ.pop("DISPLAY", None)      # solo Wayland

    is_virtio = es_virtio()
    renderer = elegir_renderizador(is_virtio)
    soft_gl = False
    if renderer == "soft":
        for key in ("MESA_GL_VERSION_OVERRIDE", "MESA_LOADER_DRIVER_OVERRIDE", "GALLIUM_DRIVER"):
            os.environ.pop(key, None)
        os.environ["LIBGL_ALWAYS_SOFTWARE"] = "1"
        soft_gl = True
        game_renderer = "gl"
    elif renderer == "gl":
        for key in ("MESA_LOADER_DRIVER_OVERRIDE", "GALLIUM_DRIVER", "LIBGL_ALWAYS_SOFTWARE"):
            os.environ.pop(key, None)
        if is_virtio:
            os.environ.setdefault("MESA_GL_VERSION_OVERRIDE", "4.5")
            os.environ.setdefault("VK_DRIVER_FILES", "/nonexistent")
        game_renderer = "gl"
    elif renderer in ("vulkan", "d3d11"):
        for key in ("MESA_LOADER_DRIVER_OVERRIDE", "GALLIUM_DRIVER", "LIBGL_ALWAYS_SOFTWARE"):
            os.environ.pop(key, None)
        game_renderer = renderer
    else:
        warn("renderizador desconocido '%s' (usa gl, vulkan, d3d11 o soft)." % renderer)
        return 1
    os.environ["RENDERER"] = game_renderer

    if game_renderer == "gl":
        say("OpenGL por software (llvmpipe)." if soft_gl else
            "OpenGL por hardware (virtio/virgl)." if is_virtio else "OpenGL por hardware.")
    elif game_renderer == "vulkan":
        say("Vulkan (vuelve a OpenGL si no esta disponible).")
    else:
        say("DirectX 11 (vuelve a OpenGL si no esta disponible).")

    glcache = os.path.join(GAME_DIR, "glcache")
    marca = os.path.join(GAME_DIR, ".glcache-cleaned")
    if os.environ.get("RACING_CLUB_RESET_GLCACHE", "0") == "1":
        shutil.rmtree(glcache, ignore_errors=True)
        open(marca, "a").close()
    elif os.environ.get("RACING_CLUB_KEEP_GLCACHE", "0") != "1" and not os.path.exists(marca):
        shutil.rmtree(glcache, ignore_errors=True)
        open(marca, "a").close()

    if game_renderer == "vulkan":
        overrides = "mscoree=d;mshtml=d"
    else:
        overrides = "mscoree=d;mshtml=d;winevulkan=d;vulkan-1=d"
    os.environ["WINEDLLOVERRIDES"] = os.environ.get("RACING_CLUB_WINEDLLOVERRIDES") or overrides

    wine = "/app/bin/wine" if os.access("/app/bin/wine", os.X_OK) else "wine"
    wineboot = "/app/bin/wineboot" if os.access("/app/bin/wineboot", os.X_OK) else "wineboot"
    if not os.path.isdir(os.path.join(PREFIX_DIR, "drive_c")):
        say("preparando el prefijo de Wine (primera vez)...")
        try:
            subprocess.run([wineboot, "-u"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, check=False)
        except OSError:
            pass
    try:
        subprocess.run([wine, "reg", "add", r"HKCU\Software\Wine\Drivers",
                        "/v", "Graphics", "/d", "wayland", "/f"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    except OSError:
        pass
    say("Wine sobre Wayland.")

    os.chdir(GAME_DIR)
    exe = os.path.join(GAME_DIR, "Racing Club+.exe")
    argv = [wine, exe] + game_args
    if os.sep in wine:
        os.execv(wine, argv)
    else:
        os.execvp(wine, argv)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
