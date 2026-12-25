#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
root="$HOME/.local/share/macbuild"
bin="$HOME/.local/bin"
version=$(cat version)
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
mkdir -p "$root/cli-versions" "$bin"
dest=$(mktemp -d "$root/cli-versions/$version.XXXXXXXX")
for f in releases.py import_tools.py run.py version channel release.pub; do
  install -m 644 "$f" "$dest/$f"
done
ditto Probe.icon "$dest/Probe.icon"
install -m 755 macbuild "$dest/macbuild"
[[ "$("$dest/macbuild" --version)" == "Macbuild $version" ]]
launcher=$(mktemp "$bin/.macbuild.XXXXXXXX")
cat > "$launcher" <<'LAUNCH'
#!/bin/bash
set -eu
root="$HOME/.local/share/macbuild"
read -r active < "$root/cli-current"
[[ "$active" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[a-zA-Z0-9]+$ ]]
exec "$root/cli-versions/$active/macbuild" "$@"
LAUNCH
chmod 755 "$launcher"
pointer=$(mktemp "$root/.current.XXXXXXXX")
printf '%s\n' "${dest##*/}" > "$pointer"
mv -f "$pointer" "$root/cli-current"
mv -f "$launcher" "$bin/macbuild"
printf 'Installed Macbuild %s at %s\n' "$version" "$bin/macbuild"
case ":$PATH:" in
  *":$bin:"*) ;;
  *) echo 'To use macbuild by name in your terminal, run  export PATH="$HOME/.local/bin:$PATH"' ;;
esac
exec "$bin/macbuild" setup
