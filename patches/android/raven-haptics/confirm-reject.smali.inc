.method public static getVibrationForHapticFeedback(I)Landroid/os/VibrationEffect;
    .registers 6

    # Pixel cs40l25 supports CLICK(1), TICK(7) and LOW_TICK(8).
    # Provide short distinct feedback for the standard Android result constants.
    const/16 v0, 0x10
    if-eq p0, v0, :raven_confirm
    const/16 v0, 0x11
    if-ne p0, v0, :raven_default

    invoke-static {}, Landroid/os/VibrationEffect;->startComposition()Landroid/os/VibrationEffect$Composition;
    move-result-object v0
    const/16 v1, 0x8
    const v2, 0x3e23d70a    # 0.16f
    const/4 v3, 0x0
    invoke-virtual {v0, v1, v2, v3}, Landroid/os/VibrationEffect$Composition;->addPrimitive(IFI)Landroid/os/VibrationEffect$Composition;
    const/16 v3, 0x23
    invoke-virtual {v0, v1, v2, v3}, Landroid/os/VibrationEffect$Composition;->addPrimitive(IFI)Landroid/os/VibrationEffect$Composition;
    goto :raven_result

    :raven_confirm
    invoke-static {}, Landroid/os/VibrationEffect;->startComposition()Landroid/os/VibrationEffect$Composition;
    move-result-object v0
    const/4 v1, 0x7
    const v2, 0x3e4ccccd    # 0.20f
    const/4 v3, 0x0
    invoke-virtual {v0, v1, v2, v3}, Landroid/os/VibrationEffect$Composition;->addPrimitive(IFI)Landroid/os/VibrationEffect$Composition;
    const/4 v1, 0x1
    const v2, 0x3e6147ae    # 0.22f
    const/16 v3, 0x1a
    invoke-virtual {v0, v1, v2, v3}, Landroid/os/VibrationEffect$Composition;->addPrimitive(IFI)Landroid/os/VibrationEffect$Composition;

    :raven_result
    invoke-virtual {v0}, Landroid/os/VibrationEffect$Composition;->compose()Landroid/os/VibrationEffect;
    move-result-object v0
    return-object v0

    :raven_default
