#!/bin/sh
# The regular application install succeeds without this optional helper.
set -eu

destination=$1
[ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] || exit 0
sdk=$(xcrun --sdk macosx --show-sdk-path 2>/dev/null) || exit 0
[ -d "$sdk/System/Library/Frameworks/FoundationModels.framework" ] || exit 0

build_dir=$(mktemp -d "${TMPDIR:-/tmp}/du-mac-assistant.XXXXXX") || exit 0
trap 'rm -rf "$build_dir"' EXIT
trap 'exit 1' HUP INT TERM
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if xcrun --sdk macosx swiftc -sdk "$sdk" -target arm64-apple-macosx26.0 \
    -module-cache-path "$build_dir/modules" "$source_dir/mac_assistant.swift" \
    -o "$build_dir/docking-universal-mac-assistant" &&
    install -m 0755 "$build_dir/docking-universal-mac-assistant" "$destination/"; then
    printf '%s\n' 'Installed the optional on-device Mac assistant.'
else
    printf '%s\n' 'The optional Mac assistant could not be built. Built-in help is available.' >&2
fi
