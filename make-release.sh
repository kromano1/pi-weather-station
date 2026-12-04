#!/usr/bin/env bash
# Build dist/pi-weather-station-<version>.tar.gz and its SHA-256 checksum.
set -Eeuo pipefail
cd "$(dirname "$0")"
version=$(cat VERSION)
name="pi-weather-station-$version"
rm -rf dist && mkdir -p "dist/$name"
git ls-files -z | grep -zv '^\.github/' | xargs -0 -I{} cp --parents {} "dist/$name/"
tar --owner=0 --group=0 --sort=name -C dist -czf "dist/$name.tar.gz" "$name"
rm -rf "dist/$name"
( cd dist && sha256sum "$name.tar.gz" > "$name.tar.gz.sha256" )
cat "dist/$name.tar.gz.sha256"
