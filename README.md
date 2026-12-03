# GTI Club+ for PC (native recompilation)

PC recompilation of *GTI Club + Rally Côte d'Azur* (PS3, `NPEB00060`): the PS3
code is translated to C++ and runs natively, with its own renderers (**Vulkan**,
Direct3D 11 or **OpenGL**) for the RSX and audio emulated on host threads. It
does not use RPCS3 to play.

**How it runs:** the result is a Windows executable (`Racing Club+.exe`). The
Flatpak runs it with the **Wine provided by its own runtime**
(`org.winehq.Wine`), **100 % Wayland**. You do not need Windows or Wine on the
host: the only supported distribution channel is the Flatpak.

**This repository contains no game files.** You need your own copy
(`EBOOT.BIN`/`EBOOT.elf` and `USRDIR/data`), the `.pkg` files from your PSN
purchase, or an already recompiled build. Do not redistribute `prebuilt/`,
`paquetes/`, `re/`, `capture/`, `src/recomp/full/` or data extracted from the
game.

> **Fork.** This project is based on the original recompilation work by
> ilesraider and contributors. This fork maintains the port, the Linux
> packaging and the tooling. Repository:
> [nicobm/gticlub-recomp](https://github.com/nicobm/gticlub-recomp).

## Table of contents

- [Status](#status)
- [Flatpak (only supported way)](#flatpak-only-supported-way)
- [Flatpak sandbox](#flatpak-sandbox)
- [Building from source](#building-from-source)
- [Game settings (`gtiport.ini`)](#game-settings-gtiportini)
- [Graphics](#graphics)
- [Performance](#performance)
- [Audio](#audio)
- [Controls](#controls)
- [Troubleshooting](#troubleshooting)
- [Repository layout](#repository-layout)
- [Documentation](#documentation)
- [Credits and legal](#credits-and-legal)

## Status

- **Offline:** playable (menus, car selection, races, replays).
- **Online/LAN:** the upstream code has online play, but this build does not
  expose the network stack to the game (`socket()` is stubbed) and the Flatpak
  is built **without network** (see [sandbox](#flatpak-sandbox)). The menu can
  appear, but it will not connect.
- **Flatpak:** the only supported way. `build.py` stages the inputs and runs
  `flatpak-builder`; if a dump is given, the game is generated and compiled
  **inside the flatpak-builder sandbox** (not on the host, not in the
  container), and the Flatpak is installed for the user.
- **Graphics:** **Vulkan by default** (the API that uses the least CPU, falling
  back to OpenGL when unavailable); Direct3D 11 and OpenGL 4.5 are also
  available. **SMAA 1x** or FXAA, **AMD FSR 1** upscaling, adaptive sharpening,
  anisotropic filtering up to 16x, and **shadows/reflections at 2x or 4x**
  resolution from the **F1** menu.
- **No shader hitches:** on start, a loading screen rebuilds every program
  (and Vulkan pipeline) used by earlier sessions.
- **Wayland only.** Wine uses its native Wayland driver; the Flatpak does not
  expose X11 or XWayland.
- **Audio:** the MultiStream mixer runs recompiled on a separate thread; the
  reverb's three hot SPU loops run natively (bit-exact, `REVCHECK=1` verifies).
- **Tooling:** the only entry point is **`build.py`**, in **Python 3**. The
  game build is **100 % offline**; the first run prepares the container and the
  system Flathub refs with network once. No `.bat`, `.sh`, `make` or native
  Linux build.

## Flatpak (only supported way)

### Requirements

- `toolbox` **or** `distrobox` (on Fedora atomic editions, Toolbox). The first
  run creates it and installs `flatpak`, `flatpak-builder` and the system
  Flathub refs **once**, with network. The desktop asks for authentication
  through polkit (no `sudo` in the terminal). After that the game build is
  offline. The build uses the **system** installation for the SDK/runtime
  (`flatpak-builder --system`); the app is installed per-user from the local
  remote.
- System refs (installed by the first run, or manually **once**):
  `org.freedesktop.Platform//26.08`, `org.freedesktop.Sdk//26.08`,
  `org.freedesktop.Platform.GL.default//26.08`,
  `org.winehq.Wine//stable-26.08` and
  `org.freedesktop.Sdk.Extension.mingw-w64//26.08`:

  ```sh
  flatpak install --system flathub \
      org.freedesktop.Platform//26.08 org.freedesktop.Sdk//26.08 \
      org.freedesktop.Platform.GL.default//26.08 \
      org.winehq.Wine//stable-26.08 \
      org.freedesktop.Sdk.Extension.mingw-w64//26.08
  ```
- **No network during the game build:** all sources are in the repository
  (`flatpak/sources/`), `flatpak-builder` runs with `--disable-download`, and
  the game has no network permission either. Only the one-time setup
  (container, `flatpak-builder`, missing system Flathub refs) uses network.
  `build.py` only reads the inputs from `~/Downloads`/`~/Documents` or the
  paths you pass; the **app** never reads those directories, it uses the
  Flatpak portal.

### One entry point

```sh
git clone https://github.com/nicobm/gticlub-recomp
cd gticlub-recomp
python3 build.py
```

With no arguments, `build.py` looks for the two inputs in **`~/Downloads`** and
**`~/Documents`** (the XDG user dirs):

1. the **already recompiled package** (`Racing Club+ Instalador.zip` or the
   `Racing Club+` folder), or
2. the **game dump**: the PSN `.pkg` files (game + update 1.02 + optional car
   pack) + the `.rap` licence, a `NPEB00060` folder already extracted, or the
   `.rar`/`.zip` dump (`GTI Club...NPEB-00060.rar`).

If it finds the installer, it packages it (the dump is not needed); if it only
finds the dump, it extracts it and compiles the game inside the Flatpak build
sandbox. There is no GUI: it is one script. You can also pass the inputs
directly:

```sh
# already recompiled package
python3 build.py "/path/to/Racing Club+ Instalador.zip"

# dump from your own copy (.pkg + .rap, any order)
python3 build.py --pkg game.pkg update-1.02.pkg --rap EP0101-NPEB00060_00-GTICLUB....rap

# the PSN .rar / .zip dump
python3 build.py "/path/to/GTI Club Rally Cote D'Azur PSN [NPEB-00060].rar"

# game already extracted from the .pkg files
python3 build.py --juego "/path/to/NPEB00060"

# a .exe compiled elsewhere; the Flatpak is installed without game data
python3 build.py --exe "/path/to/Racing Club+.exe"
```

What `build.py` does:

1. re-executes itself inside a rootless **Toolbox** (Fedora atomic) or
   **Toolbox/Distrobox** container;
2. installs (once, with network) `flatpak-builder` in the container and any
   missing Flathub refs in the **system** installation; the game build itself
   is offline;
3. stages the inputs and a copy of the source tree under `flatpak/stage/`;
4. runs `flatpak-builder --disable-download`: the **`racing-club-game` module**
   extracts the package, or, with a dump, decrypts the `EBOOT`, translates the
   PPU/SPU code to C++ and compiles `recomp_boot` (Windows `.exe`) with the
   SDK's mingw-w64 — all **inside the Flatpak build sandbox**;
5. exports the Flatpak to `repo/`;
6. installs it in the **user** installation from the local `gticlub-local`
   remote (left disabled; `flatpak update` has nothing to download).

Useful options: `--verbose`, `--clean`, `--debug` (installs the `.Debug`
runtime for `gdb`), `--no-install`, `--jobs N`, `--toolbox`/`--distrobox`.

At the end:

```sh
flatpak run --user io.github.nicobm.GtiClubRecomp
```

It also appears in the menu as **Racing Club+**.

### First run

If the Flatpak was built with the game data, the launcher copies it (~440 MB)
to:

```text
~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club/game
```

and prepares Wine in:

```text
~/.var/app/io.github.nicobm.GtiClubRecomp/data/wineprefix
```

If the Flatpak was built **without** game data (`--exe`), the first launch needs
the package: open the `.zip` with **Racing Club+** (right click → Open with),
or pass it through the document portal:

```sh
flatpak run --file-forwarding --user io.github.nicobm.GtiClubRecomp \
    @@ "/path/to/Racing Club+ Instalador.zip" @@
```

The package is copied into the app's private data directory; the original file
is untouched. The `.rar`/`.zip` of the ROM is not needed at runtime: use the
recompiled package or the dump at build time.

More details on permissions, updating and uninstalling: **[FLATPAK.md](FLATPAK.md)**
(Spanish).

## Flatpak sandbox

The manifest is deliberately minimal:

| Permission | For |
|---|---|
| `--socket=wayland` | display (no X11 or XWayland) |
| `--socket=pulseaudio` | sound |
| `--device=dri` | GPU |
| `--device=input` | gamepads |

What it does **not** have:

- `--share=network`: no network. The game cannot open sockets or play online.
- `--filesystem=home`: it cannot see your home directory.
- `--filesystem=host` (or any other host path): the sandbox has no filesystem
  rules; `--nofilesystem=host` makes the denial explicit. `~/Documents` and
  `~/Downloads` are not visible either (no permission is granted for them).
- `--allow=devel`: no debugger access in the shipped sandbox.

The game only writes to its own Flatpak data directory
(`~/.var/app/io.github.nicobm.GtiClubRecomp`), which Flatpak always allows.
A file passed with `flatpak run --file-forwarding` is exposed as a document
(`/run/user/.../doc/...`) only for that path; the launcher copies it into the
private directory.

## Building from source

`build.py` builds the full game as the `recomp_boot` target. The compilation
runs **inside the Flatpak build sandbox** with the SDK extension
`org.freedesktop.Sdk.Extension.mingw-w64`; it cross-compiles a Windows `.exe`.
There is no native Linux build and nothing is compiled on the host or in the
container. The manifest invokes the **same `build.py`** with `--module` inside
the sandbox: normal mode orchestrates, `--module` generates/compiles.

With a dump (or with `re/` and `src/recomp/full/`, `src/recomp/spu_gen/`
already generated), the `racing-club-game` module runs the whole chain:

```text
.pkg/.rap -> re/EBOOT.elf
          -> tools/prepare_re.py + tools/jumptables.py
          -> tools/ppc2cpp.py   (PPU -> C++)
          -> tools/spu2cpp.py   (SPU -> C++)
          -> cmake --target recomp_boot (mingw64)
          -> Racing Club+.exe
```

If you only want to recompile a `.exe` and package it separately, pass
`--exe`. The CMake targets are the same as before:

| Target | What it is |
|---|---|
| `recomp_boot` | The full game. Copied to `Racing Club+.exe`. |
| `gtiport` | PC port / model viewer. |
| `ep3tool` | `.ep3` package validator. |
| `spu_test`, `spu_diff` | SPU interpreter/recompiler tests. |
| `recomp_frame`, `recomp_probe`, `recomp_fmt` | Recomp debugging tools. |

### Build tools (Python)

| Script | What it does |
|---|---|
| `build.py` | The only entry point: stages, builds and installs the Flatpak. |
| `tools/ps3crypt.py` | Extracts `.pkg` and decrypts `EBOOT.BIN` with the `.rap` (Windows CNG or `python-cryptography`). |
| `tools/prepare_re.py`, `tools/ppc2cpp.py`, `tools/spu2cpp.py` | Generate the recompiled C++ from your own game. |
| `tools/accel_cmp.py` | Compares the port's acceleration with the original. |
| `tools/recomp_iter.py` | Grows translated ranges until the car runs. |
| `tools/recomp_frame_iter.py` | Adds entry points until the frame runs. |

## Game settings (`gtiport.ini`)

The file is read next to the executable. `build.py` sets it to **720p/60
windowed** for the first launch:

```ini
pantalla_completa=0
resolucion_interna=1
imagenes_por_segundo=60
pantalla_120hz=0
idioma=3
contador_fps=1
vsync=1
sonido=1
antialiasing=1
reescalado_fsr=1
detalle_sombras_reflejos=2
nitidez=1
modo_directo=0
filtrado_anisotropo=0
```

| Key | Values | Notes |
|---|---|---|
| `pantalla_completa` | 0 windowed, 1 borderless, 2 full screen | |
| `resolucion_interna` | 1 = 720p, 2 = 1440p, 3 = 4K | multiples of 1280x720 |
| `imagenes_por_segundo` | 60, 72, 120, 144 | 60 is the compatible one |
| `pantalla_120hz` | 0/1 | switches a non-60-multiple monitor to 120 Hz |
| `idioma` | 1..5 | English, French, Spanish, German, Italian |
| `contador_fps` | 0/1 | fps in the window title |
| `vsync` | 0/1 | swap interval |
| `sonido` | 0/1 | |
| `antialiasing` | 0 off, 1 FXAA, 2 SMAA | final-image antialiasing |
| `reescalado_fsr` | 0/1 | AMD FSR 1 (EASU) when the window is larger than the internal resolution |
| `detalle_sombras_reflejos` | 1 original, 2 x2, 3 x4 | shadow map and reflection cube faces |
| `nitidez` | 0..3 | sharpen on the *present* |
| `modo_directo` | 0/1 | streaming: 60 images, display at 120 Hz |
| `filtrado_anisotropo` | 0..4 | 4 = 16x |

**Important:** with `antialiasing=0` and `nitidez=0` the game uses
`glBlitFramebuffer` directly, which leaves the window blank on some AMD/Mesa
drivers. Leave at least one of them at 1 to force the shader *present*. The
launcher fixes it automatically when it finds both at 0.

After the first launch you can change everything from the game's **F1** menu.

## Graphics

- **Vulkan is the default** (it uses the least CPU; the game falls back to
  OpenGL on its own when Vulkan 1.3 is unavailable). Direct3D 11 and OpenGL 4.5
  are also available.
- The launcher still picks the sensible API for the machine: **OpenGL** on a
  `virtio-gpu`/virgl VM (no Vulkan unless Venus is enabled in QEMU) and
  **Vulkan** on a real GPU.
- **Wayland only:** the manifest does not expose X11 or XWayland, the launcher
  requires `WAYLAND_DISPLAY` and sets Wine's graphics driver to wayland
  (`HKCU\Software\Wine\Drivers\Graphics=wayland`), so it never tries X11.
- On a **virtio-gpu/virgl VM** it also forces `MESA_GL_VERSION_OVERRIDE=4.5`
  (virgl advertises 4.3 and the game requires 4.5 core) and disables the Vulkan
  ICDs.
- **Post-processing:** SMAA 1x or FXAA, AMD FSR 1 (EASU) upscaling, adaptive
  sharpening and anisotropic filtering are in **F1 → Gráficos**.
- **Shadows and reflections:** **F1 → Gráficos → Sombras y reflejos** selects
  Original, Alto (x2) or Ultra (x4). Higher settings need a faster GPU.
- **Choosing a renderer manually:** `--env=RACING_CLUB_RENDERER=gl`, `vulkan`,
  `d3d11` or `soft` (also `--env=RENDERER=...`). It takes precedence over the
  automatic choice and the F1 menu option.
- **Software** (slow but works): `--env=RACING_CLUB_RENDERER=soft` or
  `--env=RACING_CLUB_SOFTWARE_GL=1`.
- **Force virtio/virgl** if `/sys` is not readable: `--env=RACING_CLUB_VIRTIO=1`.
- **Shader preload:** on start a loading screen rebuilds the programs and
  Vulkan pipelines used by earlier sessions (`PRELOAD=0` turns it off). That
  moves the driver's compile cost out of the race (`PRELOADTEST=N` holds the
  loading screen for N seconds).
- **Shader cache:** `glcache/` is deleted only once (the author's cache is from
  another GPU). Force deletion with `--env=RACING_CLUB_RESET_GLCACHE=1`; keep
  the author's cache with `--env=RACING_CLUB_KEEP_GLCACHE=1`.

## Performance

The game advances its logic **per frame**. If a frame takes 50-90 ms, the car
accelerates/brakes by itself and the audio stutters with it. It is not a CPU
(or RAM) problem: on a `virtio-gpu`/virgl VM the bottleneck is usually the
**renderer**. On Intel hybrid CPUs (for example the i9 14900KS) the game
threads are kept on the performance cores.

How to measure it:

```sh
flatpak run --user \
  --env=SPUS=4 \
  --env=FPSLOG=1 \
  --env=SWAPLOG=1 \
  io.github.nicobm.GtiClubRecomp
```

and then:

```sh
grep -E '\[fps\]|\[pace\]|\[hitch\]|\[margin\]|\[slowdraw\]|\[rsxprof\]|\[rsx\] surface' \
  ~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club/game/recomp_log.txt | tail -100
```

Signs that the renderer is the bottleneck:

- Sustained `[fps]` below 60.
- `[margin] ... the RSX finished up to X ms after it` with X > 16.7 ms.
- `[pace]` with many frames over 25 ms.
- Repeated `[hitch] 67 ms without a flip` (4 lost 60 Hz frames).

### Try stable 30 fps

If the renderer cannot reach 60, forcing 30 Hz usually gives a much smoother
experience: the physics step is scaled (`60/30`) and the car keeps the correct
speed.

```sh
flatpak run --user \
  --env=GAMEHZ=30 \
  --env=SPUS=4 \
  io.github.nicobm.GtiClubRecomp
```

It is not 60 fps, but it stops going "fast-slow-fast". If 30 Hz is smooth, the
renderer is the limit.

### Levers to get closer to 60

- **Graphics API:** Vulkan is the default and the cheapest on the CPU; try
  `--env=RACING_CLUB_RENDERER=vulkan` or `d3d11` if the automatic choice is not
  the best for your GPU.
- **Game quality:** in the game menu look for quality, shadow and texture
  options (`SelectGame_Quality_Icon`, `m_uiShadowResolution`,
  `m_uiTextureQualityBias`). Lowering them greatly reduces virgl work. Set
  **Sombras y reflejos** back to Original on a slow GPU.
- **Display:** try `pantalla_completa=1` (borderless) or `2`, and `vsync=0` in
  `gtiport.ini`.
- **Pacing:** `VBLANKTIMER=1` (60 Hz timer instead of host vblank), `REFRESCO=0`
  (do not change the display mode), `FLIPNOW=1` (present without waiting for
  vblank; may tear).
- **Profiling:** `RSXPROF=1` prints `[rsxprof]` (ms/s of uploads, draws, ring
  waits). `[slowdraw]` warns when a frame uploads many textures, builds vertex
  streams or compiles programs.
- **Surfaces:** `[rsx] surface ...` shows the real sizes. If you see
  `2560x1440`/`5120x1440` for a 1280x720 output, the game is rendering with
  MSAA; forcing 1x or lowering the internal resolution requires recompiling the
  port.
- **Real GPU:** for sustained 60 fps, the most effective option is to run
  outside virgl (GPU passthrough or a machine with a real GPU).

## Audio

The game mixes with **MultiStream**: a recompiled SPU task produces 256-sample
blocks that the `cellAudio` thread copies into the ring and the port sends to
SDL (48 kHz stereo float). The reverb's three hot loops run natively; the
result is bit-exact (`REVCHECK=1` compares them against the SPU interpreter,
`REVNATIVE=0` disables the native paths).

Useful variables:

| Variable | Effect |
|---|---|
| `SPUS=3` or `SPUS=4` | geometry workers (the launcher uses `4`; the game only needs 3) |
| `SDL_AUDIO_DEVICE_SAMPLE_FRAMES=1024` / `2048` | device buffer (the launcher uses `1024`) |
| `SNDWAV=1` | writes `snd_out.f32` (raw PCM) for diagnostics |
| `SNDPROF=1` | SPU interpreter hotspots every 10 s |
| `SNDTRACE=1` | detailed audio task trace |
| `REVCHECK=1` | verifies the native reverb against the SPU code |
| `REVNATIVE=0` | forces the SPU reverb (no native loops) |

## Controls

| Key / gamepad | Action |
|---|---|
| Enter | START |
| X / Space | Cross |
| Esc | Circle |
| Arrows | menus |
| A / D | steering |
| W / S | accelerate / brake |
| F1 | port options (video/audio) |

Gamepads are detected through SDL3 (DualShock, Xbox, etc.). The camera
(EyeToy-style) is exposed through the host camera list.

## Troubleshooting

### The window is blank

- Make sure `gtiport.ini` has `antialiasing=1` or `nitidez>=1`.
- Delete the user's ini so the new one is copied:

```sh
rm -f ~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club/game/gtiport.ini
```

### No window / `No matching GL pixel format available`

- The Flatpak is **Wayland only**: you need a Wayland session (it does not
  include X11 or XWayland).
- On a VM, try `--env=RACING_CLUB_VIRTIO=1`.
- If the host exposes no 3D, use software: `--env=RACING_CLUB_SOFTWARE_GL=1`.

### First run asks for the game package

The Flatpak was built without game data (`--exe`). Open the recompiled package
with **Racing Club+** or use the document portal:

```sh
flatpak run --file-forwarding --user io.github.nicobm.GtiClubRecomp \
    @@ "/path/to/Racing Club+ Instalador.zip" @@
```

If it says the package is incomplete, use the **recompiled** package (it must
contain `juego/EBOOT.elf` and `juego/USRDIR`), not the raw PSN `.pkg`.

### `MESA: error: vdrm_device_connect failed` / `radv/amdgpu`

This is Vulkan noise (`radv`/Venus enumerate the virtio-gpu and fail). In
virtio/virgl mode the launcher already disables those ICDs
(`VK_DRIVER_FILES=/nonexistent`) and the game uses OpenGL. If it appears on a
real GPU, it is a GPU without Vulkan 1.3: the game falls back to OpenGL on its
own.

### Audio cuts out or clips

In this build audio is usually a symptom of the renderer: if frames take too
long, the mixer falls behind too. To confirm, look mainly at
`[pace]`/`[margin]` (see [Performance](#performance)).

1. Try `--env=SPUS=3` and `--env=SDL_AUDIO_DEVICE_SAMPLE_FRAMES=1024`.
2. Look at the `[snd]` lines in the log:

```sh
grep '\[snd\]' \
  ~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club/game/recomp_log.txt | tail -40
```

### Online / LAN

This build does not expose the network stack and the Flatpak has no network
permission. The menu may appear, but it will not connect. See
[Status](#status).

## Repository layout

| Path | Contents |
|---|---|
| `build.py` | The only build entry point: container, dump/package, Flatpak. |
| `src/formats/` | `.ep3`, Edge, RSX/GCM texture readers. |
| `src/game/` | Physics, vehicles and collisions of the PC port. |
| `src/render/` | OpenGL renderer of the PC port. |
| `src/recomp/` | PS3 system layer (LV2), SPU, RSX renderers, audio, settings. |
| `src/tools/` | `recomp_boot`, `ep3tool`, tests and tools. |
| `flatpak/` | Launcher, internal game module, `.desktop`, icon, metainfo and vendored sources. |
| `tools/*.py` | Reverse engineering, exporters, `ps3crypt.py` and generators. |
| `io.github.nicobm.GtiClubRecomp.yml` | Flatpak manifest (built from `flatpak/stage/`). |
| `flatpak/stage/`, `prebuilt/`, `paquetes/`, `re/`, `src/recomp/full/`, `src/recomp/spu_gen/` | Build stage, inputs and generated code (ignored by git). |
| `docs/` | Physics notes, PS3 imports and UI format. |

## Documentation

- [FLATPAK.md](FLATPAK.md): installation, permissions, portal, updating,
  uninstalling (Spanish).
- [NOTAS_NOCHE.md](NOTAS_NOCHE.md): reverse engineering, RSX, SPU, performance
  (Spanish).
- [docs/fase2_fisicas.md](docs/fase2_fisicas.md): physics model (Spanish).
- [docs/fase_recomp_imports.md](docs/fase_recomp_imports.md): PS3 imports
  (Spanish).
- [docs/formato_ui.md](docs/formato_ui.md): UI format (Spanish).

## Credits and legal

- Original recompilation and port: **ilesraider** and contributors. This
  repository is a fork maintained by **nicobm**.
- Vendored build dependencies: **zlib** (zlib license), **SDL3** (zlib
  license), **capstone** (BSD-3-Clause), **SMAA** and **AMD FidelityFX FSR 1**
  (MIT). Their sources/binaries live in `flatpak/sources/` and
  `third_party/`.
- *GTI Club + Rally Côte d'Azur* is by Konami / Sumo Digital. This project is
  not affiliated with or endorsed by them.
- No game files are distributed. Use your own legal copy.
- `prebuilt/`, `paquetes/`, `re/`, `capture/`, `reference/`,
  `src/recomp/full/`, `src/recomp/gen/` and `src/recomp/spu_gen/` are
  git-ignored and must not be uploaded.
