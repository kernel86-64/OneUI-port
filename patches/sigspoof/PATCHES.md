# `services.jar` Smali Patches

`patches/sigspoof/services.jar` is the deodexed donor `SM-J730FM` (`J730FMXXU5CSEE`) `services.jar` with six targeted smali patches applied:

1. **microG Signature Spoofing** (`classes2.dex`: `com/android/server/pm/PackageManagerService.smali`)
   - Hooks `generatePackageInfo(...)` so packages holding `android.permission.FAKE_PACKAGE_SIGNATURE` with `<meta-data android:name="fake-signature" android:value="..." />` receive the spoofed signing certificate (required by microG `GmsCore`).

2. **Allow RRO Overlays on `com.android.systemui`** (`classes2.dex`: `com/android/server/pm/PackageManagerService$PackageManagerInternalImpl.smali`)
   - In `getOverlayPackages(int userId)`, removes Samsung's check that skipped non-`mIsSamsungThemeOverlay` RRO packages targeting `com.android.systemui`.
   - Enables `N7000PureBlackSystemui.apk` to theme the Quick Settings panel to true AMOLED `#000000`.

3. **Touchkey Button Backlight Auto-On/Timeout** (`classes2.dex`: `com/android/server/power/PowerManagerService.smali`)
   - In `updateInputDeviceLightStateLocked(...)`, changes dirty-flag mask `0x74123` → `0x74127` (adding `DIRTY_USER_ACTIVITY`) so capacitive menu/back key LEDs light up for 1.5 s on touch/button press and turn off automatically.

4. **Direct Sysfs Vibrator Backend** (`classes.dex`: `com/android/server/VibratorService.smali`)
   - Donor `libandroid_servers.so` only queries Samsung `ISecVibrator` (absent on Exynos 4210), causing `mHasVibrator = false`.
   - Keeps original `native` method declarations intact for JNI `RegisterNatives`, and redirects all 8 `vibratorExists`/`vibratorOn`/`vibratorOff` call sites to static helpers (`n7000VibratorExists`, `n7000VibratorOn`, `n7000VibratorOff`) writing directly to `/sys/class/timed_output/vibrator/enable`.

5. **Stop 5-Second Reconnect Loops to Debloated Knox/AT Daemons** (`classes.dex`: `SatsService$AtCmdHandler.smali`, `DirEncryptService.smali`; `classes2.dex`: `sdp/util/DaemonConnector.smali`)
   - Prevents `SatsServiceData`, `DirEncryptConnector` (`dir_enc_report`), and Knox SDP `DaemonConnector` from spinning infinite 5-second socket reconnect/exception loops in `system_server`.

6. **Synchronous Pre-UI First-Boot AOT `speed` Compilation** (`classes2.dex`: `com/android/server/pm/PackageManagerService.smali`)
   - In `updatePackagesIfNeeded()`, keeps `mOnBootDexOpt = false` so `installd` compiles one package at a time (`dalvik.vm.boot-dex2oat-threads=2`) instead of spawning two concurrent `dex2oat` processes that risk OOM on 771 MiB RAM.
   - In `performDexOptUpgrade(...)`, routes `DexoptOptions` creation through `createBootDexoptOptions(...)`, compiling all 32 core UI, SetupWizard, resident background, telephony, messaging, store, browser, weather, and microG packages to native Cortex-A9 `"speed"` during the pre-UI `"Starting Android / Optimizing app X of Y"` boot dialog before the home screen or SetupWizard appears.
