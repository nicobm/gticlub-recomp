# Racing Club+ como Flatpak

`build.py` es el único punto de entrada. Prepara las entradas y ejecuta
`flatpak-builder`; el juego se genera y compila **dentro del sandbox de
flatpak-builder** (nunca en el host ni en el contenedor) con la extensión
`org.freedesktop.Sdk.Extension.mingw-w64`, y el Flatpak resultante se instala
en el **usuario** sobre la base `org.winehq.Wine`. El build del juego es
**100 % offline**; la primera ejecución prepara el contenedor y los refs de
Flathub en el sistema (con red, una sola vez).

El Flatpak es **100 % Wayland**, **sin red**, **sin acceso al home**, a
`~/Documentos` ni a `~/Descargas`. Los ficheros del juego que no van dentro del
paquete se importan por el **portal de documentos** de Flatpak
(`--file-forwarding`), que expone solo la ruta que elegís.

## Requisitos

- Un contenedor de build (`toolbox` en Fedora atomic, `distrobox` en el
  resto). La primera ejecución lo crea e instala `flatpak-builder` dentro.
- Refs de **sistema** instalados **una sola vez** (con red; nunca de usuario).
  `build.py` los instala solo si faltan. La autenticación la pide el
  escritorio por polkit (diálogo de GNOME), no `sudo` en la terminal:
  - `org.freedesktop.Platform//26.08`
  - `org.freedesktop.Sdk//26.08`
  - `org.freedesktop.Platform.GL.default//26.08`
  - `org.winehq.Wine//stable-26.08` (el Wine que ejecuta el juego)
  - `org.freedesktop.Sdk.Extension.mingw-w64//26.08` (toolchain del build)

  ```sh
  flatpak install --system flathub \
      org.freedesktop.Platform//26.08 org.freedesktop.Sdk//26.08 \
      org.freedesktop.Platform.GL.default//26.08 \
      org.winehq.Wine//stable-26.08 \
      org.freedesktop.Sdk.Extension.mingw-w64//26.08
  ```
- **Nada de red durante el build del juego:** las fuentes están vendorizadas en
  `flatpak/sources/`, `flatpak-builder` corre con `--disable-download` y el
  juego no tiene permiso de red. Solo la preparación inicial (contenedor,
  `flatpak-builder` y refs que falten) usa red.

## Uso

```sh
python3 build.py
```

Sin argumentos, `build.py` busca automáticamente en **`~/Descargas`** y
**`~/Documentos`** (los XDG user dirs), sin abrir ninguna interfaz gráfica:

1. **Paquete ya recompilado**: `Racing Club+ Instalador.zip` o la carpeta
   `Racing Club+/` (`Racing Club+.exe` + `juego/`).
2. **Dump del juego**: los `.pkg` de PSN (juego + actualización 1.02 + pack de
   coches opcional) y la licencia `.rap`, una carpeta `NPEB00060` ya extraída, o
   el `.rar`/`.zip` del dump (`GTI Club Rally Cote D'Azur PSN [NPEB-00060].rar`).

Si encuentra el instalador, lo empaqueta (el dump no hace falta); si solo
encuentra el dump, lo extrae y compila el juego dentro del sandbox de Flatpak.
**No hay GUI**: es un solo script. También podés pasar las rutas explícitamente.

También se pueden pasar las rutas directamente (en cualquier orden):

```sh
# paquete recompilado
python3 build.py "/ruta/Racing Club+ Instalador.zip"

# dump: .pkg + .rap
python3 build.py --pkg juego.pkg actualizacion-1.02.pkg \
    --rap EP0101-NPEB00060_00-GTICLUB....rap

# juego ya extraído de los .pkg
python3 build.py --juego "/ruta/NPEB00060"

# .rar/.zip del dump de PSN
python3 build.py "/ruta/GTI Club Rally Cote D'Azur PSN [NPEB-00060].rar"

# solo el ejecutable (sin datos del juego)
python3 build.py --exe "/ruta/Racing Club+.exe"

# la forma que usa `flatpak run --file-forwarding`
python3 build.py @@ "/ruta/Racing Club+ Instalador.zip" @@
```

`build.py` corre en el host y sí busca en `~/Descargas`/`~/Documentos` cuando
no le pasás rutas. La **app** no lee esos directorios: si el Flatpak se
construyó sin datos, el lanzador los pide por el portal de Flatpak.

Qué hace:

1. Se reejecuta dentro del contenedor (Toolbox en Fedora atomic; Toolbox o
   Distrobox en el resto). La primera vez lo crea, instala `flatpak-builder` y
   los refs de Flathub que falten **en el sistema** (con red). Después el build
   del juego es offline. El build usa la instalación **system** para el
  SDK/runtime (`flatpak-builder --system`); la app se instala en el usuario
  desde el remoto local.
2. Prepara `flatpak/stage/input/` (paquete, dump o `.exe`) y
   `flatpak/stage/src/` (código del juego).
3. Ejecuta `flatpak-builder --disable-download`. El módulo
   `racing-club-game` corre **dentro del sandbox**:
   - paquete recompilado: lo extrae y verifica;
   - dump: extrae los `.pkg`, descifra el `EBOOT` con el `.rap`, traduce
     PPU/SPU a C++ (`tools/prepare_re.py`, `ppc2cpp.py`, `spu2cpp.py`) y
     compila `recomp_boot` con mingw64;
   - `.exe`: lo usa tal cual.
4. Exporta a `repo/` y lo instala en el usuario desde el remoto local
   `gticlub-local`, que queda **desactivado**: como la app se construye
   localmente, `flatpak update` no tiene nada que descargar. Para actualizarla,
   volvé a ejecutar `build.py`.

No hay un segundo build: `build.py` es el único archivo. En el host orquesta
(contenedor, stage, `flatpak-builder`); dentro del sandbox, el manifiesto lo
vuelve a llamar como `python3 build.py --module` para generar y compilar el
juego.

Al terminar:

```sh
flatpak run --user io.github.nicobm.GtiClubRecomp
```

También aparece en el menú como **Racing Club+**.

### Opciones

| Opción | Efecto |
|---|---|
| `--verbose` | muestra todo el build (por defecto, una línea por fase) |
| `--clean` | ignora la caché (build completo) |
| `--debug` | instala el runtime `.Debug` (símbolos para `gdb`) |
| `--no-install` | construye el Flatpak pero no lo instala |
| `--no-verify` | no comprueba el SHA1 oficial del `EBOOT` (solo desarrollo) |
| `--jobs N` | trabajos en paralelo |
| `--toolbox` / `--distrobox` | fuerza el backend |
| `--pkg`, `--rap`, `--juego`, `--exe` | entradas explícitas |

## Primera ejecución

Si el Flatpak se construyó con los datos del juego, el lanzador los copia
(~440 MB) a:

```text
~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club/game
```

y prepara el prefijo de Wine en:

```text
~/.var/app/io.github.nicobm.GtiClubRecomp/data/wineprefix
```

Si se construyó **sin** datos (`--exe`), la primera ejecución pide el paquete.
Se lo puede abrir con **Racing Club+** (clic derecho → Abrir con) o pasarlo por
el portal:

```sh
flatpak run --file-forwarding --user io.github.nicobm.GtiClubRecomp \
    @@ "/ruta/Racing Club+ Instalador.zip" @@
```

El paquete se copia a la carpeta privada de la app; el original no se toca. El
`.rar`/`.zip` del ROM no se usa en ejecución: el dump se usa en el build.

El `gtiport.ini` del paquete viene en 4K/fullscreen/72 Hz. `build.py` lo ajusta
a **ventana 720p/60** para el primer arranque; después se cambia desde el menú
**F1** del juego. Si ya tenías un `gtiport.ini` en la carpeta de datos y no
querés esperar, borralo para que se copie el nuevo:

```sh
rm -f ~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club/game/gtiport.ini
```

Las partidas y ajustes se quedan en `racing-club/game`. Para borrarlos:

```sh
rm -rf ~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club
```

## Permisos del sandbox

El manifiesto (`io.github.nicobm.GtiClubRecomp.yml`) es 100 % Wayland y lo más
cerrado posible:

| Permiso | Para qué |
|---|---|
| `--socket=wayland` | pantalla (no hay X11 ni XWayland) |
| `--socket=pulseaudio` | sonido |
| `--device=dri` | GPU |
| `--device=input` | mandos |

Y **no** tiene:

- `--share=network`: sin red. El juego no puede abrir sockets ni conectar
  online. Tampoco puede descargar nada.
- `--filesystem=home`: no ve tu carpeta personal (`~/Documentos`,
  `~/Descargas`, etc.).
- `--filesystem=host`: tampoco ve el resto del sistema. No hay ninguna regla
  `--filesystem`: el manifiesto solo deja explícito `--nofilesystem=host`.
  `~/Documentos` y `~/Descargas` tampoco se ven (no hay permiso para ello).
- `--allow=devel`: no hay acceso a depuradores en el sandbox distribuido.

El juego solo escribe en su propio directorio de datos de Flatpak
(`~/.var/app/io.github.nicobm.GtiClubRecomp`), permitido por defecto.

### El portal

La app no abre un selector propio: usa el **portal de documentos** de Flatpak.
El portal corre **fuera** del sandbox y a la app solo le entrega el fichero
elegido, como documento en `/run/user/.../doc/...`. El lanzador lo copia a su
carpeta privada y el documento se puede revocar cuando termine.

Desde una terminal:

```sh
flatpak run --file-forwarding --user io.github.nicobm.GtiClubRecomp \
    @@ "/ruta/Racing Club+ Instalador.zip" @@
```

También podés abrir el `.zip` con **Racing Club+** (clic derecho → Abrir con):
el escritorio le pasa el fichero por el mismo portal. `--file-forwarding` es el
portal de documentos: no hace falta darle a la app `--filesystem=home`.

### Depurar con gdb

`build.py --debug` instala el runtime `.Debug`, que `flatpak-builder` separa del
build. No hace falta para jugar. El sandbox distribuido **no** incluye
`--allow=devel`; si querés usar `gdb`, agregalo a mano una vez:

```sh
flatpak override --user --allow=devel io.github.nicobm.GtiClubRecomp
flatpak run --user --command=sh io.github.nicobm.GtiClubRecomp
```

## Actualizar

- **Juego / código:** volvé a ejecutar `python3 build.py` (con el paquete, el
  dump o el `.exe`). El build sigue siendo offline.
- **Wine / runtime:** el Flatpak usa la base `org.winehq.Wine//stable-26.08`;
  una versión nueva del runtime se instala con `flatpak update` (eso sí usa
  red). El juego se reconstruye con `build.py`.
- **Datos del juego:** si el Flatpak trae datos nuevos, el lanzador copia solo
  lo que falta; no pisa ajustes ni partidas. Para reimportar desde cero, borrá
  `~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club`.

## Si venís de la versión anterior

La versión anterior usaba `build-flatpak.py`. Ahora todo pasa por `build.py`,
que busca las entradas en `~/Descargas`/`~/Documentos` o en las rutas que le
pases. Quitá una posible instalación de sistema para que `flatpak run` elija la
de usuario:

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

- No hace falta instalar Wine, mingw, CMake, Ninja, SDL3 ni zlib en el host ni
  en el contenedor: el build corre **dentro del sandbox de flatpak-builder**
  (con la extensión mingw del SDK) y el juego usa el Wine del runtime. SDL3 y
  capstone se usan desde binarios vendorizados en `flatpak/sources/`.
- No hace falta RPCS3: el paquete recompilado ya trae el `EBOOT.elf` oficial y
  el `Racing Club+.exe` compilado.
- El lanzador elige el **renderizador** según la GPU: **OpenGL** en una VM con
  `virtio-gpu`/virgl y **Vulkan** en una GPU real (si Vulkan 1.3 no está
  disponible, el juego vuelve solo a OpenGL). En virtio/virgl aplica
  `MESA_GL_VERSION_OVERRIDE=4.5` (virgl anuncia 4.3 y el juego pide 4.5 core)
  y apaga los ICDs de Vulkan. Para elegir a mano:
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
  sola vez** y el juego regenera los shaders para tu GPU. Para forzar el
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
  de tu carpeta de usuario y volvé a arrancar:
  ```sh
  rm -f ~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club/game/gtiport.ini
  ```
- El Flatpak contiene datos de tu copia del juego. Es para uso personal: no
  redistribuyas el paquete ni `prebuilt/`.
