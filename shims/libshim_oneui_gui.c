/*
 * Minimal ARMv7 C shim wrapping base LineageOS 16.0 libgui.so (renamed to libgu0.so)
 * to export the two Samsung One UI symbols expected by donor libandroid_runtime.so.
 */

int _ZN7android16ScreenshotClient13captureZorderERKNS_2spINS_7IBinderEEENS_4RectEjjS5_bjPNS1_INS_13GraphicBufferEEE(void) {
    /* -ENOSYS: unsupported on legacy Mali-400 SurfaceFlinger */
    return -38;
}

int _ZN7android21SurfaceComposerClient17setUserIdToRecordERKNS_7String8Ei(void) {
    /* NO_ERROR */
    return 0;
}
