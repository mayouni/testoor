#!/usr/bin/env bash
# Testoor's release: the program for every platform, one archive for each, and SHA256SUMS, in dist/.
# Run it from a clean checkout of the commit to release:   tools/release.sh
# It needs zig 0.15.2, git, GNU tar, gzip, sha256sum and python (for the Windows zip).
set -euo pipefail
cd "$(dirname "$0")/.."

version=$(sed -n 's/^pub const version = "\(.*\)";.*/\1/p' build.zig)
[ -n "$version" ] || { echo "release: no version in build.zig" >&2; exit 1; }
if [ -n "$(git status --porcelain)" ]; then
  echo "release: the tree has uncommitted changes; release from a clean checkout" >&2
  exit 1
fi
commit=$(git rev-parse HEAD)
stamp=$(git log -1 --format=%ct)

rm -rf zig-out/release dist
zig build release -j1
mkdir -p dist

for dir in zig-out/release/*/; do
  target=$(basename "$dir")
  name="testoor-$version-$target"
  mkdir -p "dist/$name"
  cp "$dir"testoor* "dist/$name/"
  cp README.md LICENSE "dist/$name/"
  (
    cd dist
    case "$target" in
      *windows)
        "${PYTHON:-python}" -I -m zipfile -c "$name.zip" "$name"
        ;;
      *)
        # the folder and the program are executable, the two texts are not; owner and time fixed
        opts=(--format=ustar --owner=0 --group=0 --numeric-owner --mtime="@$stamp")
        tar "${opts[@]}" --no-recursion --mode=0755 -cf "$name.tar" "$name" "$name/testoor"
        tar "${opts[@]}" --mode=0644 -rf "$name.tar" "$name/README.md" "$name/LICENSE"
        gzip -9n "$name.tar"
        ;;
    esac
    rm -rf "$name"
  )
done

(cd dist && sha256sum ./*.zip ./*.tar.gz | sed -E 's|^([0-9a-f]+) [ *]\./|\1  |' > SHA256SUMS)
echo "testoor $version from $commit"
cat dist/SHA256SUMS
