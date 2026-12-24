#!/bin/bash
set -euo pipefail

folder="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
build="$folder/build"
archive="$build/AgentRoom.xcarchive"
version="$(sed -n 's/^MARKETING_VERSION = //p' "$folder/Config.xcconfig")"
ipa="$build/AgentRoom-$version-ios-unsigned.ipa"

if ! xcodebuild -version; then
  echo "Full Xcode is required, on a Mac." >&2
  exit 1
fi

rm -rf "$archive" "$build/Payload" "$ipa"
mkdir -p "$build/Payload"

xcodebuild archive \
  -project "$folder/AgentRoom.xcodeproj" \
  -scheme AgentRoom \
  -configuration Release \
  -destination 'generic/platform=iOS' \
  -archivePath "$archive" \
  CODE_SIGNING_ALLOWED=NO \
  CODE_SIGNING_REQUIRED=NO \
  CODE_SIGN_IDENTITY=""

app="$archive/Products/Applications/AgentRoom.app"
if otool -L "$app/AgentRoom" | grep swiftWebKit | grep -v weak; then
  echo "The app would not start on an iPhone without that library." >&2
  exit 1
fi

cp -R "$app" "$build/Payload/"
(cd "$build" && zip -qry "$ipa" Payload)
rm -rf "$build/Payload"
echo "$ipa"
