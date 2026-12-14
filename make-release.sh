#!/usr/bin/env bash
# Build the release files in dist/, with SHA-256 checksums:
#   pi-weather-station-<version>.tar.gz          the software (what install.sh runs from)
#   full-station-stl-<version>.zip               every print for the full station
#   lite-station-stl-<version>.zip               every print for the Lite station
#   lite-firmware-<version>.zip                  the files to copy onto the Pico 2 W
# .github/workflows/release.yml runs this when a v* tag is pushed and attaches the files
# to a GitHub release.
set -Eeuo pipefail
cd "$(dirname "$0")"
version=$(cat VERSION)
name="pi-weather-station-$version"
rm -rf dist && mkdir -p "dist/$name"

git ls-files -z | grep -zv '^\.github/' | xargs -0 -I{} cp --parents {} "dist/$name/"
tar --owner=0 --group=0 --sort=name -C dist -czf "dist/$name.tar.gz" "$name"
rm -rf "dist/$name"

# zip_set <zip name> <folder name inside the zip> <files...>
zip_set() {
  local zip=$1 dir=$2; shift 2
  local tmp; tmp=$(mktemp -d)
  mkdir -p "$tmp/$dir"
  cp "$@" "$tmp/$dir/"
  ( cd "$tmp" && TZ=UTC find "$dir" -exec touch -t 202001010000 {} + && zip -qrX "$OLDPWD/dist/$zip" "$dir" )
  rm -rf "$tmp"
}
S=hardware/3d-print/stl
notes=$(mktemp -d)
mkdir -p "$notes/full" "$notes/lite"
cat > "$notes/full/PRINT.txt" <<'EOF'
Full station prints (sizes in mm, files in print orientation, no supports):
  shield-louver        x6
  shield-cap           x1
  shield-base          x1
  box-bracket          x1
  mast-wedge           x3
  anemometer-adapter   x1
  display-tray         x1  (optional indoor display)
  display-cover        x1  (optional clear cover for it, clear PETG, top face down)
  display-light-tunnel x1  (part of the cover: load with display-cover as one object, tubes in black)
Material, settings and assembly: docs/full/assembly.md and hardware/3d-print/README.md
weather-station-parts.f3d is the Fusion design.
The full-plate-*.3mf files have the parts already arranged on a 256 x 256 mm bed:
  plate 1 (white): 4 louvers         plate 2 (white): 2 louvers + shield-base
  plate 3 (white): cap + anemometer-adapter
  plate 4 (black): box-bracket + 3 mast-wedges + display-tray
  plate 5 (clear PETG, tubes black with an AMS): display-cover + its light tunnel
EOF
cat > "$notes/lite/PRINT.txt" <<'EOF'
Lite station prints (sizes in mm, files in print orientation, no supports):
  lite-pod             x1
  lite-base            x1
  shield-louver        x4
  shield-cap           x1
  solar-mount          x1  (solar build only: holds the Harbor Freight 57681 panel)
  display-tray         x1  (the indoor Pi Zero 2 W + Rainbow HAT)
  display-cover        x1  (optional clear cover for it, clear PETG, top face down)
  display-light-tunnel x1  (part of the cover: load with display-cover as one object, tubes in black)
Round pole (25-50 mm) instead of a wall or 4x4? Print these instead of lite-pod and
solar-mount, and use two 1/2 in hose clamps for each:
  lite-pod-pole        x1
  solar-mount-pole     x1  (solar build only)
White PETG or ASA for the shield parts. Build guide: docs/lite/README.md
The lite-plate-*.3mf files have the parts already arranged on a 256 x 256 mm bed:
  plate 1 (white): 4 louvers   plate 2 (white): cap + lite-base
  plate 3 (any colour, e.g. black): lite-pod + solar-mount
  or, for a pole, lite-plate-3-pole-pod-mount-black: lite-pod-pole + solar-mount-pole
EOF
zip_set "full-station-stl-$version.zip" "full-station-stl-$version" \
  "$S/shared/shield-louver.stl" "$S/shared/shield-cap.stl" "$S/full/shield-base.stl" "$S/full/box-bracket.stl" \
  "$S/full/mast-wedge.stl" "$S/full/anemometer-adapter.stl" "$S/shared/display-tray.stl" "$S/shared/display-cover.stl" "$S/shared/display-light-tunnel.stl" \
  hardware/3d-print/fusion/weather-station-parts.f3d hardware/3d-print/plates/full/*.3mf \
  "$notes/full/PRINT.txt"
zip_set "lite-station-stl-$version.zip" "lite-station-stl-$version" \
  "$S/lite/lite-base.stl" "$S/lite/lite-pod.stl" "$S/shared/shield-louver.stl" "$S/shared/shield-cap.stl" \
  "$S/lite/solar-mount.stl" "$S/lite/lite-pod-pole.stl" "$S/lite/solar-mount-pole.stl" "$S/shared/display-tray.stl" "$S/shared/display-cover.stl" "$S/shared/display-light-tunnel.stl" \
  hardware/3d-print/plates/lite/*.3mf "$notes/lite/PRINT.txt"
zip_set "lite-firmware-$version.zip" "lite-firmware-$version" \
  firmware/pico/main.py firmware/pico/bme688.py firmware/pico/bme280.py firmware/pico/mqtt_lite.py \
  firmware/pico/config_example.py firmware/pico/README.md
rm -rf "$notes"

( cd dist && for f in *.tar.gz *.zip; do sha256sum "$f" > "$f.sha256"; done && cat ./*.sha256 )
