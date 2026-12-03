# Fuentes vendorizadas (build 100 % offline)

El build no descarga nada: `flatpak-builder` corre con `--disable-download` y
estos ficheros viajan en el repositorio. Versiones fijadas y SHA-256:

| Fichero | Version | Licencia | SHA-256 |
|---|---|---|---|
| `zlib-1.3.1.tar.gz` | zlib 1.3.1 | zlib | `9a93b2b7dfdac77ceba5a558a580e74667dd6fede4585b91eefb60f03b72df23` |
| `SDL3-devel-3.4.20-mingw.tar.gz` | SDL 3.4.20 (release oficial, MinGW x86_64) | zlib | `d2d3bf3fb97a90b22e908a306d7362631ef1bab229d988fe6669595dc29cd9ed` |
| `capstone-5.0.7-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl` | capstone 5.0.7 (rueda oficial de PyPI) | BSD-3-Clause | `b809a9654844ce0d35099121a851ddd2ab2689df1ff6687037babcedcaae6391` |

- zlib se compila porque no hay un binario oficial de Windows.
- SDL3 se usa tal cual: el paquete `SDL3-devel-...-mingw` trae headers,
  `libSDL3.dll.a`, la config de CMake y `SDL3.dll`. El `.dll` se copia junto al
  `.exe` del juego.
- capstone solo lo usa la traduccion PPU -> C++ cuando se construye desde el
  dump; el `cleanup` del manifiesto lo quita del Flatpak final.

Si actualizas una version, cambia el `path` del manifiesto y el SHA-256 de esta
tabla.
