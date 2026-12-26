# Telegram Android preview

`build.sh` cross-builds the full Telegram app and makes `TelegramAndroid.apk` for
arm64-v8a (Android 9 / API 28 and later). It runs on macOS and x86_64 Linux.
The APK uses the same local debug signing keystore in the scratch folder, even
when `CONFIGURATION=release` selects optimized Swift code. It is not a store
release or a production signing pipeline.

## Build host

- Swift.org Swift **6.4.4** for the host, plus the matching Android Swift SDK.
  On Mac the script looks in `~/Library/Developer/Toolchains` as before; on
  Linux put the installed Swift.org toolchain on `PATH`.
- Android SDK platform **36**, build tools **36.0.0**, and **NDK r30**
  (`30.0.16248370`), plus the SDK platform tools (`adb`) to install and test.
  Swift 6.4's Android SDK is built with NDK r30; use the matching C++ runtime
  rather than r28, which can fail to load the app. The r30 Linux NDK host
  binaries are x86_64; Linux ARM64 build hosts are not supported here.
- JDK 21, Rust **1.100.0** with the `aarch64-linux-android` target, `cargo-ndk`
  **4.1.2**, Python 3 and `zip`. On Linux install ImageMagick (`magick` or
  `convert`) for the same five launcher icon sizes; macOS keeps `sips`.
- The engine from [`tools/engine`](../../../tools/engine/README.md), prepared
  using its documented public `loom-macos-pin` Telegram-iOS sources if the
  private gitlink is unavailable. Follow that README for the staged engine
  and nested submodules, not a prebuilt engine from an unknown revision.

Install the matching Swift SDK using the checksum published in the
[Swift.org Android guide](https://www.swift.org/documentation/articles/swift-sdk-for-android-getting-started.html):

```sh
swift sdk install https://download.swift.org/swift-6.4.4-release/android-sdk/swift-6.4.4-RELEASE/swift-6.4.4-RELEASE_android.artifactbundle.tar.gz --checksum 02cbb6152920de71709c135d21e4b6797ee136825f834ed68396246f4a20f770
rustup toolchain install 1.100.0 --profile minimal
rustup target add aarch64-linux-android --toolchain 1.100.0
cargo +1.100.0 install cargo-ndk --version 4.1.2 --locked
```

With the official Android SDK command-line tools installed and licenses already
accepted for your SDK, install `platforms;android-36`, `build-tools;36.0.0`,
`ndk;30.0.16248370` and `platform-tools` with `sdkmanager`.

From the repository root after initializing its dependencies:

```sh
python3 -B tools/engine/stage.py ../telegram-engine
CONFIGURATION=release ENGINE=../telegram-engine packages/TelegramHost/Android/build.sh
```

The script uses `ANDROID_HOME` or `ANDROID_SDK_ROOT` if set; otherwise
`~/Library/Android/sdk` on Mac and `~/Android/Sdk` on Linux. `ANDROID_NDK_HOME`
can name a compatible NDK explicitly. On Linux, if `JAVA_HOME` is unset, it
uses the JDK that provides `javac` on `PATH`; on Mac it keeps the Homebrew
`openjdk@21` default. The Android Swift runtime is in the host's default Swift
SDK directory (Linux `$XDG_CONFIG_HOME/swiftpm/swift-sdks`, or
`~/.swiftpm/swift-sdks` when XDG is unset; Mac `~/Library/org.swift.swiftpm/swift-sdks`).
Use `SWIFT_RUNTIME` for a different runtime directory matching the installed SDK.
`JOBS`, `SCRATCH`, `RUSTUP_TOOLCHAIN`, `LOOM_ANDROID_HOST`, `PRODUCTS`, and
`SKIP_SWIFT` remain available. `SKIP_SWIFT=1` packages an already-built matching
product; it is not a new native build.

For preview testing, use a fresh installed sample app on an authorized arm64
phone or compatible emulator. `adb shell setprop debug.telegram.arguments --sample`
requests the made-up account. The sample seeding code is compiled in debug builds;
release sample support is tracked separately in [Loom #3887](https://github.com/TelegramMessenger/Loom/issues/3887).
A release APK that only compiles but cannot start the sample account is not a
verified sample-app result. Do not sign in with a real account just to exercise
this path, or include `TELEGRAM_API_ID` or `TELEGRAM_API_HASH` in a commit or QA artifact.

The Linux host/script regression is:

```sh
python3 -B packages/TelegramHost/Android/test_build.py
```

It runs the script against controlled SDK/compiler/package/signing boundaries,
with the actual Linux CPU/path discovery and ImageMagick resizing the original
project icon. It does not build, sign or install a real APK. A separate complete
native release APK build and real sample launch are required to qualify the port.
