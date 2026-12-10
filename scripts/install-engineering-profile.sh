#!/usr/bin/env bash
set -euo pipefail
command -v apt-get >/dev/null || { echo 'Debian/Ubuntu profile only.' >&2; exit 2; }
[[ $EUID -eq 0 ]] || { echo 'Run with sudo inside a guest.' >&2; exit 2; }
apt-get update
apt-get install -y freecad openscad librecad blender kicad qgis paraview gmsh octave python3-numpy python3-scipy python3-matplotlib
echo 'Installed available open engineering packages; availability varies by distro release.'
