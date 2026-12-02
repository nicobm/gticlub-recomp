# GTI Club+ for PC (native recompilation)

PC recompilation of *GTI Club + Rally Côte d'Azur* (PS3, `NPEB00060`): the PS3
code is translated to C++ and runs natively, with its own **OpenGL** renderer
for the RSX and audio emulated on host threads. It does not use RPCS3 to play.

**How it runs:** the result is a Windows executable (`Racing Club+.exe`). The
Flatpak runs it with the **Wine provided by its own runtime**
(`org.winehq.Wine`), **100 % Wayland**. You do not need Windows or Wine on the
host: the only supported distribution channel is the Flatpak.

**This repository contains no game files.** You need your own copy
(`EBOOT.BIN`/`EBOOT.elf` and `USRDIR/data`) or an already recompiled build. Do
not redistribute `prebuilt/`, `re/`, `capture/`, `src/recomp/full/` or data
extracted from the game.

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
- **Online/LAN:** this build has no network stack. The menu exists, but
  `socket()` fails and `sceNpManagerGetStatus` reports "offline". The Flatpak is
  also built **without network** (see [sandbox](#flatpak-sandbox)).
- **Flatpak + Wine:** the only supported way. `build-flatpak.py` packages the
  already recompiled `Racing Club+.exe`; Wine comes from the Flatpak's
  `org.winehq.Wine` runtime, not from the host.
- **Audio:** the MultiStream mixer runs recompiled on a separate thread.
- **Graphics:** Wayland only. Wine uses its native Wayland driver; the Flatpak
  does not expose X11. The launcher picks **OpenGL** on a VM with
  `virtio-gpu`/virgl and **Vulkan** on a real GPU (falling back to OpenGL when
  Vulkan is unavailable).
- **Tooling:** all tooling is **Python 3**. No `.bat`, `.sh`, `make` or other
  scripting languages: the game is C++ and everything else is Python.

## Flatpak (only supported way)

Requirements:

- A package with the **already recompiled** game (`Racing Club+.exe` +
  `juego/`), for example `Racing Club+ Instalador.zip`, or the `Racing Club+`
  folder.
- `flatpak` and `flatpak-builder` on the host, or Toolbox. If missing, the
  script enters (or creates) the `gticlub-recomp` container and installs them
  inside it with `sudo dnf`. Without Toolbox it only prints your package
  manager's command.
- User runtimes: `org.freedesktop.Platform//26.08`,
  `org.freedesktop.Sdk//26.08` and `org.winehq.Wine//stable-26.08`. The script
  installs them for the user if they are missing.

```sh
git clone https://github.com/nicobm/gticlub-recomp
cd gticlub-recomp
python3 build-flatpak.py
flatpak run --user io.github.nicobm.GtiClubRecomp
```

If the zip is not in `~/Downloads` or `~/Documents`, pass the path:

```sh
python3 build-flatpak.py "/path/to/Racing Club+ Instalador.zip"
```

The ROM `.rar`/`.zip` is optional and may be passed in any order:

```sh
python3 build-flatpak.py "/path/to/Racing Club+ Instalador.zip" "/path/to/GTI Club....rar"
```

What `build-flatpak.py` does:

1. Classifies the arguments (recompiled package / ROM).
2. Extracts `Racing Club+/` into `prebuilt/` (ignored by git).
3. Verifies `Racing Club+.exe`, `juego/EBOOT.elf` (official SHA1), `data` and
   `shadercache`.
4. Checks/installs the required runtimes (Platform, SDK and Wine) without sudo.
5. Builds the Flatpak with `flatpak-builder --user` and exports it to `repo/`.
6. Installs it for the user from the local `gticlub-local` remote, separate
   from Flathub, and leaves it disabled.

`flatpak-builder` may split debug symbols into
`io.github.nicobm.GtiClubRecomp.Debug`. You do not need it to play: the script
does not install it and removes any left over by a previous build. Use
`--debug` if you want it for `gdb`:

```sh
python3 build-flatpak.py --debug
```

The first run copies the game (~440 MB) to:

```text
~/.var/app/io.github.nicobm.GtiClubRecomp/data/racing-club/game
```

and creates the Wine prefix in:

```text
~/.var/app/io.github.nicobm.GtiClubRecomp/data/wineprefix
```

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
| `--share=ipc` | shared memory |
| `--allow=devel` | debuggers/profilers (`gdb`, optional) |

What it does **not** have:

- `--share=network`: no network. The game cannot open sockets or play online;
  this matches the fact that this build does not implement a network stack.
- `--filesystem=home`: it cannot see your home directory (`~/Documents`,
  `~/Downloads`, etc.).
- `--filesystem=host` (or any other host path): `--nofilesystem=host` makes
  that explicit.

The game only writes to its own Flatpak data directory
(`~/.var/app/io.github.nicobm.GtiClubRecomp`), which Flatpak always allows.

## Building from source

The full game (`Racing Club+.exe`) is built as the `recomp_boot` target. To
generate it you need the recompiled sources from `EBOOT.elf`, which are **not
in the repository** because they are data derived from the game
(`src/recomp/full/`, `src/recomp/gen/`, `src/recomp/spu_gen/`).

The way to generate the recompiled build from your own copy is the installer
(it compiles with mingw because the port is a Windows `.exe`; the Flatpak runs
it with Wine). It decrypts `EBOOT.BIN` with your `.rap` licence, generates the
recompiled code, compiles it and leaves `Racing Club+.exe` + `juego/` +
`dev_flash/`. `--keep` preserves `re/`, `src/recomp/full/` and `build-inst/`
to rebuild faster.

- Windows: `Instalar Racing Club+.exe` (graphical) or
  `python instalar.py --pkg ...` (console).
- Instructions: **[LEEME_INSTALADOR.md](LEEME_INSTALADOR.md)** (Spanish).

### Building with `build.py`

```sh
python3 build.py                    # recomp_boot target (the game)
python3 build.py --target gtiport   # PC port / model viewer
python3 build.py --clean            # wipe the build directory
```

The port is compiled as a Windows `.exe` with the bundled **llvm-mingw**
toolchain (`toolchain/` or
`~/.local/share/retcomm/toolchains/cmake-clang-v1/latest`) plus CMake/Ninja.
There is no native Linux build: the Flatpak packages that `.exe` and runs it
with Wine. You can also pick the toolchain explicitly:

```sh
python3 build.py --toolchain "C:\path\to\toolchain"
```

Equivalent to:

```sh
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build --target recomp_boot -j
```

### CMake targets

| Target | What it is |
|---|---|
| `recomp_boot` | The full game. Copied to `Racing Club+.exe`. |
| `gtiport` | PC port / model viewer. |
| `ep3tool` | `.ep3` package validator. |
| `spu_test`, `spu_diff` | SPU interpreter/recompiler tests. |
| `recomp_frame`, `recomp_probe`, `recomp_fmt` | Recomp debugging tools. |
| `instalador` | Graphical launcher for the Windows installer. |

### Development tools (Python)

| Script | What it does |
|---|---|
| `build-flatpak.py` | Packages and installs the Flatpak. |
| `build.py` | Builds with CMake. |
| `instalar.py` | Console installer (generates the recompiled build). |
| `instalador.py` | Graphical installer (Windows). |
| `tools/accel_cmp.py` | Compares the port's acceleration with the original. |
| `tools/recomp_iter.py` | Grows translated ranges until the car runs. |
| `tools/recomp_frame_iter.py` | Adds entry points until the frame runs. |

## Game settings (`gtiport.ini`)

The file is read next to the executable. `build-flatpak.py` sets it to
**720p/60 windowed** for the first launch:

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
nitidez=1
modo_directo=0
filtrado_anisotropo=0
```

| Key | Values | Notes |
|---|---|---|
| `pantalla_completa` | 0 windowed, 1 borderless, 2 full screen | |
| `resolucion_interna` | 1 = 720p, 2, 3 | multiples of 1280x720 |
| `imagenes_por_segundo` | 60, 72, 120, 144 | 60 is the compatible one |
| `pantalla_120hz` | 0/1 | switches a non-60-multiple monitor to 120 Hz |
| `idioma` | 1..5 | English, French, Spanish, German, Italian |
| `contador_fps` | 0/1 | fps in the window title |
| `vsync` | 0/1 | swap interval |
| `sonido` | 0/1 | |
| `antialiasing` | 0/1 | FXAA on the *present* |
| `nitidez` | 0..3 | sharpen on the *present* |
| `modo_directo` | 0/1 | streaming: 60 images, display at 120 Hz |
| `filtrado_anisotropo` | 0..4 | 4 = 16x |

**Important:** with `antialiasing=0` and `nitidez=0` the game uses
`glBlitFramebuffer` directly, which leaves the window blank on some AMD/Mesa
drivers. Leave at least one of them at 1 to force the shader *present*. The
launcher fixes it automatically when it finds both at 0.

After the first launch you can change it from the game's **F1** menu.

## Graphics

- The port can render with **OpenGL 4.5**, DirectX 11 or **Vulkan 1.3**. The
  launcher picks automatically based on the GPU:
  - **virtio-gpu/virgl** (VM): **OpenGL**;
  - **real GPU**: **Vulkan** (falls back to OpenGL if unavailable).
- **Wayland only:** the manifest does not expose X11 or XWayland, the launcher
  requires `WAYLAND_DISPLAY` and sets Wine's graphics driver to wayland
  (`HKCU\Software\Wine\Drivers\Graphics=wayland`), so it never tries X11.
- On a **virtio-gpu/virgl VM** it also forces `MESA_GL_VERSION_OVERRIDE=4.5`
  (virgl advertises 4.3 and the game requires 4.5 core) and disables the Vulkan
  ICDs: the VM has no Vulkan unless Venus is enabled in QEMU.
- **Choosing a renderer manually:** `--env=RACING_CLUB_RENDERER=gl`, `vulkan`,
  `d3d11` or `soft` (also `--env=RENDERER=...`). It takes precedence over the
  automatic choice and the F1 menu option.
- **Software** (slow but works): `--env=RACING_CLUB_RENDERER=soft` or
  `--env=RACING_CLUB_SOFTWARE_GL=1`.
- **Force virtio/virgl** if `/sys` is not readable: `--env=RACING_CLUB_VIRTIO=1`.
- **Shader cache:** `glcache/` is deleted only once (the author's cache is from
  another GPU). Deleting it on every launch would lose the cache regenerated
  for your GPU and everything would be slow. Force deletion:
  `--env=RACING_CLUB_RESET_GLCACHE=1`. Keep the author's cache:
  `--env=RACING_CLUB_KEEP_GLCACHE=1`.

## Performance

The game advances its logic **per frame**. If a frame takes 50-90 ms, the car
accelerates/brakes by itself and the audio stutters with it. It is not a CPU
(or RAM) problem: on a `virtio-gpu`/virgl VM the bottleneck is usually the
**renderer**.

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

- **Game quality:** in the game menu look for quality, shadow and texture
  options (`SelectGame_Quality_Icon`, `m_uiShadowResolution`,
  `m_uiTextureQualityBias`). Lowering them greatly reduces virgl work.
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
  port (there is no `gtiport.ini` option).
- **Real GPU:** for sustained 60 fps in this scene, the most effective option is
  to run outside virgl (GPU passthrough or a machine with a real GPU). The
  author runs it at 60 on a native GPU; virgl adds a lot of per-call latency.

## Audio

The game mixes with **MultiStream**: a recompiled SPU task produces 256-sample
blocks that the `cellAudio` thread copies into the ring and the port sends to
SDL (48 kHz stereo float).

Useful variables:

| Variable | Effect |
|---|---|
| `SPUS=3` or `SPUS=4` | geometry workers (the launcher uses `4`; the game only needs 3) |
| `SDL_AUDIO_DEVICE_SAMPLE_FRAMES=1024` / `2048` | device buffer (the launcher uses `1024`) |
| `SNDWAV=1` | writes `snd_out.f32` (raw PCM) for diagnostics |
| `SNDPROF=1` | SPU interpreter hotspots every 10 s |
| `SNDTRACE=1` | detailed audio task trace |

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

Gamepads are detected through SDL3 (DualShock, Xbox, etc.).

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

This build does not implement a network stack and the Flatpak has no network
permission. The menu may appear, but it will not connect. See
[Status](#status).

## Repository layout

| Path | Contents |
|---|---|
| `src/formats/` | `.ep3`, Edge, RSX/GCM texture readers. |
| `src/game/` | Physics, vehicles and collisions of the PC port. |
| `src/render/` | OpenGL renderer of the PC port. |
| `src/recomp/` | PS3 system layer (LV2), SPU, RSX OpenGL, audio, settings. |
| `src/tools/` | `recomp_boot`, `ep3tool`, tests and tools. |
| `flatpak/` | Launcher (Python), `.desktop`, icon and metainfo for the Flatpak. |
| `tools/*.py` | Reverse engineering, exporters and utilities. |
| `build-flatpak.py` | Flatpak packaging and installation. |
| `build.py` | CMake build. |
| `instalar.py` / `instalador.py` | Console / graphical installer. |
| `prebuilt/` | Recompiled game (ignored by git). |
| `docs/` | Physics notes, PS3 imports and UI format. |

## Documentation

- [FLATPAK.md](FLATPAK.md): installation, permissions, updating, uninstalling (Spanish).
- [LEEME_INSTALADOR.md](LEEME_INSTALADOR.md): Windows installer (Spanish).
- [NOTAS_NOCHE.md](NOTAS_NOCHE.md): reverse engineering, RSX, SPU, performance (Spanish).
- [docs/fase2_fisicas.md](docs/fase2_fisicas.md): physics model (Spanish).
- [docs/fase_recomp_imports.md](docs/fase_recomp_imports.md): PS3 imports (Spanish).
- [docs/formato_ui.md](docs/formato_ui.md): UI format (Spanish).

## Credits and legal

- Original recompilation and port: **ilesraider** and contributors. This
  repository is a fork maintained by **nicobm**.
- *GTI Club + Rally Côte d'Azur* is by Konami / Sumo Digital. This project is
  not affiliated with or endorsed by them.
- No game files are distributed. Use your own legal copy.
- `prebuilt/`, `re/`, `capture/`, `reference/`, `src/recomp/full/`,
  `src/recomp/gen/` and `src/recomp/spu_gen/` are git-ignored and must not be
  uploaded.
