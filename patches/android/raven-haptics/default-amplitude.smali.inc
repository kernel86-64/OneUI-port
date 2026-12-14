.method public final changeAmplitude(F)V
    .registers 7

    # Resolve default waveform amplitude against the right One UI slider.
    # Explicit amplitudes, API primitives, alarms and custom effects are preserved.
    const/high16 v0, -0x40800000    # -1.0f
    cmpl-float v0, p1, v0
    if-nez v0, :raven_amplitude_ready
    iget-object v0, p0, Lcom/android/server/vibrator/Step;->conductor:Lcom/android/server/vibrator/VibrationStepConductor;
    iget-object v1, v0, Lcom/android/server/vibrator/VibrationStepConductor;->mVibration:Lcom/android/server/vibrator/HalVibration;
    iget-object v1, v1, Lcom/android/server/vibrator/Vibration;->callerInfo:Lcom/android/server/vibrator/VibrationSession$CallerInfo;
    iget-object v1, v1, Lcom/android/server/vibrator/VibrationSession$CallerInfo;->attrs:Landroid/os/VibrationAttributes;
    invoke-virtual {v1}, Landroid/os/VibrationAttributes;->getUsage()I
    move-result v1
    iget-object v0, v0, Lcom/android/server/vibrator/VibrationStepConductor;->vibrationSettings:Lcom/android/server/vibrator/VibrationSettings;
    const/16 v2, 0x12
    if-eq v1, v2, :raven_touch
    const/16 v3, 0x52
    if-eq v1, v3, :raven_subtype
    const/16 v3, 0x62
    if-eq v1, v3, :raven_subtype
    const/16 v2, 0x21
    if-eq v1, v2, :raven_alert
    const/16 v2, 0x31
    if-ne v1, v2, :raven_amplitude_ready

    :raven_alert
    const v4, 0x461c4000    # 10000.0f
    goto :raven_magnitude

    :raven_subtype
    invoke-virtual {v0, v1}, Lcom/android/server/vibrator/VibrationSettings;->getCurrentIntensity(I)I
    move-result v1
    if-gez v1, :raven_amplitude_ready
    const/4 v2, 0x3
    invoke-static {v1, v2}, Ljava/lang/Math;->min(II)I
    move-result v1
    int-to-float p1, v1
    const v1, 0x3e19999a    # 0.15f
    mul-float/2addr p1, v1
    goto :raven_amplitude_ready

    :raven_touch
    const v4, 0x469c4000    # 20000.0f

    :raven_magnitude
    invoke-virtual {v0, v2}, Lcom/android/server/vibrator/VibrationSettings;->getCurrentMagnitude(I)I
    move-result v0
    const/4 v1, 0x0
    invoke-static {v0, v1}, Ljava/lang/Math;->max(II)I
    move-result v0
    const/16 v1, 0x2710
    invoke-static {v0, v1}, Ljava/lang/Math;->min(II)I
    move-result v0
    int-to-float p1, v0
    div-float/2addr p1, v4

    :raven_amplitude_ready
