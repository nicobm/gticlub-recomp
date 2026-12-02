# Racing Club+ como Flatpak

`build-flatpak.py` empaqueta el **juego ya recompilado** (`Racing Club+.exe` +
`juego/`) en un Flatpak que lo ejecuta con **Wine** sobre **Wayland**. El Wine
lo aporta el runtime `org.winehq.Wine` del propio Flatpak: no se instala Wine
en el host. No compila el recomp de nuevo, no usa RPCS3 y no necesita el
toolchain de mingw.

El paquete del recompilado incluye:

```
Racing Club+/Racing Club+.exe
Racing Club+/juego/EBOOT.elf
Racing Club+/juego/USRDIR/data
Racing Club+/juego/USRDIR/shadercache
Racing Club+/dev_flash/...
Racing Club+/dev_hdd0/...
Racing Club+/glcache/...
Racing Club+/gtiport.ini
```

El script extrae solo esa carpeta del zip, verifica el `EBOOT.elf` oficial
(SHA1 `e9faf331...`) y la empaqueta. `Racing Club+.exe` es el juego completo
(menú, carreras, opciones).

## Requisitos

- Un zip con el juego recompilado (`Racing Club+ Instalador.zip`) en XDG
  Downloads o Documents, o pasarle la ruta. El `.rar`/`.zip` del ROM es
  opcional; se acepta e ignora si el paquete ya trae el juego.
- `flatpak` y `flatpak-builder` en el host. En Fedora Atomic el script entra
  (o crea) el contenedor Toolbox `gticlub-recomp` y los instala dentro con
  `sudo dnf`; usá `GTI_TOOLBOX=otro-nombre` para elegir otro contenedor. Sin
  Toolbox (Debian, Arch, Alpine, Fedora normal, ...) no toca el host: imprime
  el comando del gestor de paquetes detectado.
- Los runtimes de **usuario** de Flathub:
  - `org.freedesktop.Platform//26.08`
  - `org.freedesktop.Sdk//26.08` (solo para `flatpak-builder`)
  - `org.winehq.Wine//stable-26.08` (el Wine que ejecuta el juego)

El script los instala en el usuario si faltan; **no pide sudo**.

## Uso

```sh
python3 build-flatpak.py
```

Si el zip no está en Downloads/Documents:

```sh
python3 build-flatpak.py "/ruta/Racing Club+ Instalador.zip"
```

o una carpeta ya extraída:

```sh
python3 build-flatpak.py "/ruta/Racing Club+"
```

El script también acepta el `.rar`/`.zip` del ROM, en **cualquier orden**:

```sh
python3 build-flatpak.py "/ruta/Racing Club+ Instalador.zip" "/ruta/GTI Club...rar"
python3 build-flatpak.py "/ruta/GTI Club...rar" "/ruta/Racing Club+ Instalador.zip"
```

El ROM es **opcional**: el zip del recompilado ya trae el juego y los datos.
El script lo detecta, lo muestra y lo ignora si ya hay
`Racing Club+/Racing Club+.exe`.

Si no pasás nada, busca en XDG Downloads/Documents:

- el zip `Racing Club+*.zip` (recompilado);
- el `.rar`/`.zip` del ROM (`NPEB00060` o `GTI Club`).

El script:

1. Clasifica los argumentos (zip del recompilado / ROM) en cualquier orden.
2. Extrae `Racing Club+/` del zip a `prebuilt/` (ignorado por git) si hace
   falta.
3. Verifica `Racing Club+.exe`, `juego/EBOOT.elf` (SHA1 oficial), `data` y
   `shadercache`.
4. Comprueba/instala los runtimes de usuario de Flathub (sin sudo).
5. Construye el Flatpak con `flatpak-builder --user` y lo exporta a `repo/`
   (ignorado por git).
6. Lo instala en tu usuario desde el remoto local `gticlub-local`, separado
   de Flathub, y lo deja desactivado.

El remoto local queda desactivado después de instalar: como la app se
construye localmente, `flatpak update` no tiene nada que descargar. Para
actualizarla, volvé a ejecutar `build-flatpak.py`.

`flatpak-builder` puede separar los símbolos de depuración en
`io.github.nicobm.GtiClubRecomp.Debug`. No hace falta para jugar: el script no
lo instala y quita el que haya dejado un build anterior. Si lo querés para
`gdb`, ejecutá:

```sh
python3 build-flatpak.py --debug
```

Al terminar:

```sh
flatpak run --user io.github.nicobm.GtiClubRecomp
```

También aparece en el menú como **Racing Club+**.

## Primera ejecución

El lanzador (Python) copia el juego (~440 MB) a:

```
~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club/game
```

y prepara el prefijo de Wine en:

```
~/.var/app/io.github.nicobm.GtiClubRecomp/data/wineprefix
```

El `gtiport.ini` del paquete viene en 4K/fullscreen/72 Hz. El script lo ajusta
a **ventana 720p/60** para el primer arranque; después se cambia desde el menú
**F1** del juego. Si ya tenías un `gtiport.ini` en el directorio de datos y no
quieres esperar, borralo para que se copie el nuevo:

```sh
rm -f ~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club/game/gtiport.ini
```

Las partidas y ajustes se quedan en `racing-club/game`. Para borrarlos:

```sh
rm -rf ~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club
```

## Permisos del sandbox

El manifiesto es 100 % Wayland y lo más cerrado posible:

| Permiso | Para qué |
|---|---|
| `--socket=wayland` | pantalla (no hay X11 ni XWayland) |
| `--socket=pulseaudio` | sonido |
| `--device=dri` | GPU |
| `--device=input` | mandos |
| `--share=ipc` | memoria compartida |
| `--allow=devel` | depuración con `gdb` (opcional) |

Y **no** tiene:

- `--share=network`: sin red. El juego no puede abrir sockets ni conectar
  online (esta build no implementa la pila de red). Tampoco puede descargar
  nada.
- `--filesystem=home`: no ve tu carpeta personal (`~/Documentos`,
  `~/Descargas`, etc.).
- `--filesystem=host`: tampoco ve el resto del sistema (`/`, `/usr`, otros
  usuarios...). `--nofilesystem=host` lo deja explícito.

El juego solo escribe en su propio directorio de datos de Flatpak
(`~/.var/app/io.github.nicobm.GtiClubRecomp`), permitido por defecto.

Si alguna vez necesitás depurar con `gdb`, el runtime `--debug` y
`--allow=devel` ya vienen preparados; no hace falta abrir red ni el home.

## Si venís de la versión anterior

La versión anterior instalaba el port `gtiport` en el sistema. Ahora el juego
completo se instala en el **usuario**, sin sudo. Quitá la instalación de
sistema una vez para que `flatpak run` no elija la vieja:

```sh
flatpak uninstall --system io.github.nicobm.GtiClubRecomp
flatpak remote-delete --system --force gticlub-local
```

## Desinstalar

```sh
flatpak uninstall --user io.github.nicobm.GtiClubRecomp
flatpak remote-delete --user --force gticlub-local
rm -rf ~/.var/app/io.github.nicobm.GtiClubRecomp
```

## Notas

- No hace falta instalar `net.rpcs3.RPCS3`: el paquete del recompilado ya trae
  el `EBOOT.elf` oficial y el `Racing Club+.exe` compilado.
- No hace falta mingw, CMake, Ninja, SDL3 ni zlib: el juego ya está compilado.
- El `.rar`/`.zip` del ROM no se usa para este camino: el paquete del
  recompilado ya trae `juego/EBOOT.elf` y `juego/USRDIR`. Se acepta como
  argumento para que puedas pasarlo, pero no se extrae.
- El lanzador elige el **renderizador** según la GPU: **OpenGL** en una VM
  con `virtio-gpu`/virgl y **Vulkan** en una GPU real (si Vulkan 1.3 no está
  disponible, el juego vuelve solo a OpenGL). En virtio/virgl aplica
  `MESA_GL_VERSION_OVERRIDE=4.5` (virgl anuncia 4.3 y el juego pide 4.5
  core) y apaga los ICDs de Vulkan, porque la VM no tiene Vulkan salvo que se
  habilite Venus en QEMU. Para elegir a mano:
  `--env=RACING_CLUB_RENDERER=gl`, `vulkan`, `d3d11` o `soft` (también se
  acepta `--env=RENDERER=...`); tiene prioridad sobre el menú F1. Para forzar
  software:
  ```sh
  flatpak run --user --env=RACING_CLUB_RENDERER=soft \
      io.github.nicobm.GtiClubRecomp
  ```
  No uses `flatpak override`: cambia la configuración para todas las
  ejecuciones. Los `--env` de una sola corrida son suficientes.
- El `glcache` del paquete es de la GPU del autor; el lanzador lo borra **una
  sola vez** y el juego regenera los shaders para tu GPU. Si se borrara en
  cada arranque, se perdería esa caché y todo iría lento. Para forzar el
  borrado: `--env=RACING_CLUB_RESET_GLCACHE=1`. Para conservar incluso el del
  autor: `--env=RACING_CLUB_KEEP_GLCACHE=1`.
- El juego es un `.exe` de Windows: SDL crea el contexto con **WGL**, que Wine
  traduce con su driver **Wayland** nativo. El manifiesto solo expone
  `--socket=wayland` y el lanzador fija
  `HKCU\Software\Wine\Drivers\Graphics=wayland` en el prefijo, así que Wine
  nunca prueba X11. Si no hay sesión Wayland, avisa y no arranca.
- El modo virtio/virgl se activa solo si
  `/sys/class/drm/card0/device/uevent` contiene `virtio`; si el sandbox no
  puede leerlo, forzalo con `--env=RACING_CLUB_VIRTIO=1`. Si la VM no tiene
  3D (sin virgl), usá `--env=RACING_CLUB_SOFTWARE_GL=1`: funciona con
  llvmpipe, pero es lento.
- El script ajusta `gtiport.ini` a 720p/60 con `antialiasing=1` y `nitidez=1`.
  Eso fuerza el *present* por shader; con ambos en 0 el juego usa
  `glBlitFramebuffer`, que en AMD/Mesa deja la ventana en blanco. El
  antialiasing anisotrópico queda en 0 para aliviar el software. Después se
  cambia desde el menú **F1**.
- Si después de actualizar el Flatpak seguís viendo todo blanco, borrá el ini
  de tu carpeta de usuario y volvé a arrancar para que se copie el nuevo:
  ```sh
  rm -f ~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club/game/gtiport.ini
  ```
- Si el host no expone 3D al invitado (por ejemplo, virtio-gpu sin virgl),
  el modo software muestra los logos pero es lento. El rendimiento por
  hardware depende de que el host de la VM tenga virgl o passthrough.
- El Flatpak contiene datos de tu copia del juego. Es para uso personal: no
  redistribuyas el paquete ni `prebuilt/`.
