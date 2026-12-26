#!/bin/bash
set -euo pipefail
unset CDPATH
here="$(cd "$(dirname "$0")" && pwd)"
host="$(dirname "$here")"
root="$(cd "$host/../.." && pwd)"
loom="$root/packages/Loom/Devkit/android"

swift_version=6.4.4-RELEASE
case "$(uname -s)" in
    Darwin)
        default_sdk="$HOME/Library/Android/sdk"
        default_java=/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home
        swift_path="$HOME/Library/Developer/Toolchains/swift-$swift_version.xctoolchain/usr/bin:"
        sdk_store="$HOME/Library/org.swift.swiftpm/swift-sdks"
        ndk_host=darwin-x86_64
        default_jobs=(sysctl -n hw.ncpu)
        resize=(sips)
        ;;
    Linux)
        [[ "$(uname -m)" == x86_64 ]] || { echo "Android NDK r30 requires an x86_64 Linux build host" >&2; exit 1; }
        default_sdk="$HOME/Android/Sdk"
        if [[ -z "${JAVA_HOME:-}" ]]; then
            javac_path="$(command -v javac)" || { echo "Install JDK 21 or set JAVA_HOME" >&2; exit 1; }
            default_java="$(dirname "$(dirname "$(readlink -f "$javac_path")")")"
        fi
        swift_path=""
        sdk_store="${XDG_CONFIG_HOME:+$XDG_CONFIG_HOME/swiftpm}"
        sdk_store="${sdk_store:-$HOME/.swiftpm}/swift-sdks"
        ndk_host=linux-x86_64
        default_jobs=(getconf _NPROCESSORS_ONLN)
        if command -v magick >/dev/null; then
            resize=(magick)
        elif command -v convert >/dev/null; then
            resize=(convert)
        else
            echo "Install ImageMagick to resize the Android icons" >&2; exit 1
        fi
        ;;
    *) echo "Android build hosts supported: macOS and x86_64 Linux" >&2; exit 1 ;;
esac

export ANDROID_HOME="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$default_sdk}}"
# Swift 6.4's Android runtime uses NDK r30 (including libc++_shared.so).
export ANDROID_NDK_HOME="${ANDROID_NDK_HOME:-$ANDROID_HOME/ndk/30.0.16248370}"
export JAVA_HOME="${JAVA_HOME:-$default_java}"
export RUSTUP_TOOLCHAIN="${RUSTUP_TOOLCHAIN:-1.100.0}"
export PATH="$swift_path$HOME/.cargo/bin:$JAVA_HOME/bin:$ANDROID_HOME/build-tools/36.0.0:$PATH"

configuration="${CONFIGURATION:-debug}"
scratch="${SCRATCH:-$host/.build/android}"
jobs="${JOBS:-$("${default_jobs[@]}")}"
[[ "$jobs" =~ ^[1-9][0-9]*$ ]] || { echo "JOBS must be a positive integer" >&2; exit 1; }
mkdir -p "$scratch"
scratch="$(cd "$scratch" && pwd)"

platform="$ANDROID_HOME/platforms/android-36/android.jar"
ndk="$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/$ndk_host"
sysroot="$ndk/sysroot/usr/lib/aarch64-linux-android"
runtime="${SWIFT_RUNTIME:-$sdk_store/swift-${swift_version}_android.artifactbundle/swift-android/swift-resources/usr/lib/swift-aarch64/android}"

[[ -x "$JAVA_HOME/bin/javac" ]] || { echo "$JAVA_HOME has no javac; install JDK 21 or set JAVA_HOME" >&2; exit 1; }
[[ -f "$platform" ]] || { echo "Install Android platform 36 in $ANDROID_HOME" >&2; exit 1; }
[[ -x "$ndk/bin/llvm-readelf" && -x "$ndk/bin/llvm-strip" && -d "$sysroot/28" ]] || { echo "Install Android NDK r30 for $ndk_host in $ANDROID_NDK_HOME" >&2; exit 1; }
[[ -f "$runtime/libswiftCore.so" ]] || { echo "Install the matching Swift $swift_version Android SDK or set SWIFT_RUNTIME" >&2; exit 1; }
for tool in "${resize[0]}" javac d8 aapt2 zip zipalign keytool apksigner; do
    command -v "$tool" >/dev/null || { echo "Missing Android build tool: $tool" >&2; exit 1; }
done

export LOOM_PORTABLE=1
export PYTHON="${PYTHON:-$(python3 -c 'import sys; print(sys.executable)')}"
export LOOM_ANDROID_HOST="${LOOM_ANDROID_HOST:-$loom/target/aarch64-linux-android/release}"
products="${PRODUCTS:-}"

if [[ "${SKIP_SWIFT:-0}" != 1 ]]; then
    export TELEGRAM_ENGINE="${ENGINE:-${TELEGRAM_ENGINE:?Stage the engine with tools/engine/stage.py and name its folder in ENGINE}}"
fi
if [[ -n "${TELEGRAM_ENGINE:-${ENGINE:-}}" ]]; then
    export TELEGRAM_ENGINE="$(cd "${ENGINE:-$TELEGRAM_ENGINE}" && pwd)"
    export CLIENT_NATIVE_LIBRARY="$TELEGRAM_ENGINE/native/target/aarch64-linux-android/release"
fi
build=(swift build --package-path "$host" --scratch-path "$scratch/swift" --swift-sdk "swift-${swift_version}_android" --triple aarch64-unknown-linux-android28 --toolset "$host/Android/toolset.json" -c "$configuration" --product Telegram)

if [[ "${SKIP_SWIFT:-0}" != 1 ]]; then
    (cd "$TELEGRAM_ENGINE/native" && cargo ndk -t arm64-v8a --platform 28 build --release --lib -j "$jobs")
    (cd "$loom" && cargo ndk -t arm64-v8a --platform 28 build --release --locked -p loomhost -j "$jobs")
    "${build[@]}" --jobs "$jobs"
fi
if [[ -z "$products" ]]; then products="$("${build[@]}" --show-bin-path)"; fi
[[ -f "$products/libTelegram.so" ]] || { echo "$products has no libTelegram.so"; exit 1; }

apk="$scratch/apk"
rm -rf "$apk"
mkdir -p "$apk/lib" "$apk/assets" "$apk/classes" "$apk/icons"

python3 -B -I "$root/skins/pack.py" --official
python3 -B "$here/pack.py" files --products "$products" --configuration "$configuration" --folder "$apk/app" --archive "$apk/assets/app.tar"
python3 -B "$here/pack.py" libraries --readelf "$ndk/bin/llvm-readelf" --system "$sysroot/28" --search "$products" --search "$LOOM_ANDROID_HOST" --search "$runtime" --search "$sysroot" --output "$apk/lib/arm64-v8a" "$LOOM_ANDROID_HOST/libloomhost.so" "$products/libTelegram.so"

icon="$root/Telegram-Mac/Assets.xcassets/AppIcon.appiconset/Logo_512.png"
for density in mdpi:48 hdpi:72 xhdpi:96 xxhdpi:144 xxxhdpi:192; do
    mkdir -p "$apk/icons/mipmap-${density%:*}"
    target="$apk/icons/mipmap-${density%:*}/icon.png"
    if [[ "${resize[0]}" == sips ]]; then
        sips -Z "${density#*:}" "$icon" --out "$target" > /dev/null
    else
        "${resize[@]}" "$icon" -resize "${density#*:}x${density#*:}" "$target"
    fi
done
find "$loom/java" -name '*.java' -print0 | xargs -0 javac --release 11 -Xlint:-options -classpath "$platform" -d "$apk/classes"
find "$apk/classes" -name '*.class' -print0 | xargs -0 d8 --min-api 28 --lib "$platform" --output "$apk"
aapt2 compile --dir "$here/res" -o "$apk/res.zip"
aapt2 compile --dir "$apk/icons" -o "$apk/icons.zip"
aapt2 link "$apk/res.zip" "$apk/icons.zip" -I "$platform" --manifest "$here/AndroidManifest.xml" -A "$apk/assets" -0 tar -o "$apk/base.apk"
(cd "$apk" && zip -q -0 base.apk classes.dex && zip -q -1 base.apk lib/arm64-v8a/*.so)
zipalign -f -p 4 "$apk/base.apk" "$apk/aligned.apk"
[[ -f "$scratch/debug.jks" ]] || keytool -genkeypair -keystore "$scratch/debug.jks" -storepass android -keypass android -alias androiddebugkey -keyalg RSA -validity 3650 -dname 'CN=Android Debug'
apksigner sign --ks "$scratch/debug.jks" --ks-pass pass:android --out "$scratch/TelegramAndroid.apk" "$apk/aligned.apk"
apksigner verify "$scratch/TelegramAndroid.apk"
rm -f "$apk/base.apk" "$apk/aligned.apk"
echo "$scratch/TelegramAndroid.apk"
