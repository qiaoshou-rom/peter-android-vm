#!/bin/bash
set -e; cd "$(dirname "$0")"
export JAVA_HOME="$PWD/../runtime/java"; export PATH="$JAVA_HOME/bin:$PATH"
BT="$PWD/../runtime/android-sdk/build-tools/34.0.0"; AJ="$PWD/../runtime/android-sdk/platforms/android-30/android.jar"
mkdir -p build/classes build/dex build/lib/arm64-v8a
B="$PWD/../runtime/translator-spike/bridge/0.4.9+digitalis.8d41ecf7/system/lib64/arm64"
clang --target=aarch64-linux-android26 -fuse-ld=lld -nostdlib -O2 -fPIC -shared -o build/lib/arm64-v8a/libpeterarm64.so guest.c -L"$B" -llog -lc -ldl
javac -source 8 -target 8 -bootclasspath "$AJ" -d build/classes src/com/peter/arm64/MainActivity.java
"$BT/d8" --lib "$AJ" --min-api 26 --output build/dex build/classes/com/peter/arm64/MainActivity.class
"$BT/aapt2" link -o build/unsigned.apk -I "$AJ" --manifest AndroidManifest.xml --min-sdk-version 26 --target-sdk-version 30
(cd build && zip -q unsigned.apk -j dex/classes.dex && zip -q unsigned.apk lib/arm64-v8a/libpeterarm64.so)
"$BT/zipalign" -f 4 build/unsigned.apk build/aligned.apk
cp -n ../testapp/build/debug.keystore build/debug.keystore 2>/dev/null || true
"$BT/apksigner" sign --ks build/debug.keystore --ks-pass pass:android --key-pass pass:android --out build/peter-arm64.apk build/aligned.apk
"$BT/apksigner" verify build/peter-arm64.apk && unzip -l build/peter-arm64.apk | grep -E 'so|dex'
