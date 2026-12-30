#!/bin/bash
# What in the iPhone's code the Mac doesn't know yet, by file. Without a word when there's nothing.
cd "$(dirname "$0")/.." || exit 1
export DEVELOPER_DIR="${DEVELOPER_DIR:-/Applications/Xcode.app/Contents/Developer}"
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
find "$PWD/Nasby" "$PWD/Shared" "$PWD/NasbyMac" -name '*.swift' > "$out/files"
nice -n 15 xcrun swiftc -typecheck -continue-building-after-errors -j6 -swift-version 6 -parse-as-library -D DEBUG \
  -target arm64-apple-macosx15.0 -sdk "$(xcrun --sdk macosx --show-sdk-path)" -module-name Nasby @"$out/files" > "$out/log" 2>&1
grep -E '^/.*error:' "$out/log" | sort -u | sed "s#$PWD/##" > "$out/errors"
if [ -n "$1" ]; then grep -E "$1" "$out/errors"; else cut -d: -f1 "$out/errors" | sort | uniq -c | sort -rn; fi
echo "$(wc -l < "$out/errors") errors"
[ ! -s "$out/errors" ]
