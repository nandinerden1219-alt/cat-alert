#!/bin/sh
# Builds "Face Alert.app" next to this folder. To change the cats, replace cats/happy.jpg and cats/angry.jpg first.
set -e
cd "$(dirname "$0")"
APP="../Face Alert.app/Contents"
mkdir -p "$APP/MacOS" "$APP/Resources"
for cat in happy angry; do xcrun swift cutout.swift "../cats/$cat.jpg" "$APP/Resources/$cat.png"; done
xcrun swiftc -O -swift-version 5 Pet.swift Guard.swift main.swift -o "$APP/MacOS/FaceAlert"
cat > "$APP/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>local.face-alert</string>
<key>CFBundleName</key><string>Face Alert</string>
<key>CFBundleExecutable</key><string>FaceAlert</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>NSHighResolutionCapable</key><true/>
<key>NSCameraUsageDescription</key><string>Танихгүй хүн ирснийг харахын тулд камер ашиглана.</string>
<key>NSDesktopFolderUsageDescription</key><string>Desktop дээрх face-alert хавтсаас скриптээ ажиллуулна.</string>
</dict></plist>
PLIST
codesign --force --sign - "../Face Alert.app"
