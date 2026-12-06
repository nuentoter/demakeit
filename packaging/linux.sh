#!/bin/sh
set -eu

app_dir="${XDG_DATA_HOME:-$HOME/.local/share}/demakeit-studio"
bin_dir="$HOME/.local/bin"
launch="$bin_dir/demakeit-studio"
managed="$app_dir/.demakeit-install"

if [ "${1:-}" = "--uninstall" ]; then
    if [ -f "$managed" ]; then
        rm -rf -- "$app_dir"
    fi
    if [ -L "$launch" ] && [ "$(readlink "$launch")" = "$app_dir/DemakeItStudio" ]; then
        rm -- "$launch"
    fi
    printf '%s\n' 'DemakeIt Studio uninstalled.'
    exit 0
fi

if [ "$#" -ne 0 ]; then
    printf '%s\n' 'Usage: sh DemakeItStudio-Linux-x64.run [--uninstall]' >&2
    exit 2
fi
if [ "$(uname -s)" != "Linux" ] || [ "$(uname -m)" != "x86_64" ]; then
    printf '%s\n' 'This installer requires x86-64 Linux.' >&2
    exit 1
fi
if [ -e "$app_dir" ] && { [ -L "$app_dir" ] || [ ! -f "$managed" ]; }; then
    printf 'Install directory already exists and is not managed by this installer: %s\n' "$app_dir" >&2
    exit 1
fi
if { [ -e "$launch" ] || [ -L "$launch" ]; } &&
   { [ ! -L "$launch" ] || [ "$(readlink "$launch")" != "$app_dir/DemakeItStudio" ]; }; then
    printf 'An unrelated launcher already exists: %s\n' "$launch" >&2
    exit 1
fi

mkdir -p -- "$(dirname "$app_dir")" "$bin_dir"
stage="$(mktemp -d "$(dirname "$app_dir")/.demakeit-install.XXXXXXXX")"
trap 'rm -rf -- "$stage"' EXIT HUP INT TERM
tail -n +@PAYLOAD_LINE@ "$0" | tar -xzf - -C "$stage"
test -x "$stage/DemakeItStudio/DemakeItStudio"
touch "$stage/DemakeItStudio/.demakeit-install"
if [ -d "$app_dir" ]; then
    mv -- "$app_dir" "$stage/previous"
fi
if ! mv -- "$stage/DemakeItStudio" "$app_dir"; then
    if [ -d "$stage/previous" ]; then
        mv -- "$stage/previous" "$app_dir"
    fi
    exit 1
fi
ln -sfn -- "$app_dir/DemakeItStudio" "$launch"
printf 'Installed DemakeIt Studio. To open it, run:\n  "%s" --open\n' "$launch"
exit 0
