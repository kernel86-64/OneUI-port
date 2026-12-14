    # Convert only a single short default-amplitude UI step, after adaptation
    # removed any zero-duration padding and established the actual motor ID.
    if-eqz v2, :raven_tick_done
    instance-of v5, v2, Landroid/os/CombinedVibration$Stereo;
    if-eqz v5, :raven_tick_done
    iget-object v5, v0, Lcom/android/server/vibrator/Vibration;->callerInfo:Lcom/android/server/vibrator/VibrationSession$CallerInfo;
    iget-object v5, v5, Lcom/android/server/vibrator/VibrationSession$CallerInfo;->attrs:Landroid/os/VibrationAttributes;
    invoke-virtual {v5}, Landroid/os/VibrationAttributes;->getUsage()I
    move-result v5
    const/16 v6, 0x12
    if-eq v5, v6, :raven_tick_usage
    const/16 v6, 0x52
    if-eq v5, v6, :raven_tick_usage
    const/16 v6, 0x62
    if-ne v5, v6, :raven_tick_done

    :raven_tick_usage
    iget-object v6, v1, Lcom/android/server/vibrator/VibrationStepConductor;->vibrationSettings:Lcom/android/server/vibrator/VibrationSettings;
    invoke-virtual {v6, v5}, Lcom/android/server/vibrator/VibrationSettings;->getCurrentIntensity(I)I
    move-result v6
    if-lez v6, :raven_tick_done

    move-object v5, v2
    check-cast v5, Landroid/os/CombinedVibration$Stereo;
    invoke-virtual {v5}, Landroid/os/CombinedVibration$Stereo;->getEffects()Landroid/util/SparseArray;
    move-result-object v5
    invoke-virtual {v5}, Landroid/util/SparseArray;->size()I
    move-result v7
    const/4 v8, 0x1
    if-ne v7, v8, :raven_tick_done
    const/4 v7, 0x0
    invoke-virtual {v5, v7}, Landroid/util/SparseArray;->keyAt(I)I
    move-result v9
    invoke-virtual {v5, v7}, Landroid/util/SparseArray;->valueAt(I)Ljava/lang/Object;
    move-result-object v5
    instance-of v7, v5, Landroid/os/VibrationEffect$Composed;
    if-eqz v7, :raven_tick_done
    check-cast v5, Landroid/os/VibrationEffect$Composed;
    invoke-virtual {v5}, Landroid/os/VibrationEffect;->isTimelineAnchored()Z
    move-result v7
    if-nez v7, :raven_tick_done
    invoke-virtual {v5}, Landroid/os/VibrationEffect$Composed;->getRepeatIndex()I
    move-result v7
    if-gez v7, :raven_tick_done
    invoke-virtual {v5}, Landroid/os/VibrationEffect$Composed;->getSegments()Ljava/util/List;
    move-result-object v5
    invoke-interface {v5}, Ljava/util/List;->size()I
    move-result v7
    if-ne v7, v8, :raven_tick_done
    const/4 v7, 0x0
    invoke-interface {v5, v7}, Ljava/util/List;->get(I)Ljava/lang/Object;
    move-result-object v5
    instance-of v7, v5, Landroid/os/vibrator/StepSegment;
    if-eqz v7, :raven_tick_done
    check-cast v5, Landroid/os/vibrator/StepSegment;
    invoke-virtual {v5}, Landroid/os/vibrator/StepSegment;->getAmplitude()F
    move-result v7
    const/high16 v8, -0x40800000    # -1.0f
    cmpl-float v7, v7, v8
    if-nez v7, :raven_tick_done
    invoke-virtual {v5}, Landroid/os/vibrator/StepSegment;->getDuration()J
    move-result-wide v7
    const-wide/16 v10, 0x7
    cmp-long v5, v7, v10
    if-nez v5, :raven_tick_done

    iget-object v5, v1, Lcom/android/server/vibrator/VibrationStepConductor;->mDeviceAdapter:Lcom/android/server/vibrator/DeviceAdapter;
    iget-object v5, v5, Lcom/android/server/vibrator/DeviceAdapter;->mAvailableVibrators:Landroid/util/SparseArray;
    invoke-virtual {v5, v9}, Landroid/util/SparseArray;->get(I)Ljava/lang/Object;
    move-result-object v5
    instance-of v7, v5, Lcom/android/server/vibrator/VintfHalVibrator$DefaultHalVibrator;
    if-eqz v7, :raven_tick_done
    check-cast v5, Lcom/android/server/vibrator/VintfHalVibrator$DefaultHalVibrator;
    iget-object v5, v5, Lcom/android/server/vibrator/VintfHalVibrator$DefaultHalVibrator;->mVibratorInfo:Landroid/os/VibratorInfo;
    const/4 v7, 0x7
    invoke-virtual {v5, v7}, Landroid/os/VibratorInfo;->isPrimitiveSupported(I)Z
    move-result v5
    if-eqz v5, :raven_tick_done

    # Map LOW/MEDIUM/HIGH to 0.30/0.45/0.60 and cap future higher values.
    const/4 v5, 0x3
    invoke-static {v5, v6}, Ljava/lang/Math;->min(II)I
    move-result v6
    int-to-float v6, v6
    const v5, 0x3e19999a    # 0.15f
    mul-float/2addr v6, v5
    add-float/2addr v6, v5
    invoke-static {}, Landroid/os/VibrationEffect;->startComposition()Landroid/os/VibrationEffect$Composition;
    move-result-object v5
    const/4 v8, 0x0
    invoke-virtual {v5, v7, v6, v8}, Landroid/os/VibrationEffect$Composition;->addPrimitive(IFI)Landroid/os/VibrationEffect$Composition;
    move-result-object v5
    invoke-virtual {v5}, Landroid/os/VibrationEffect$Composition;->compose()Landroid/os/VibrationEffect;
    move-result-object v5
    invoke-static {}, Landroid/os/CombinedVibration;->startParallel()Landroid/os/CombinedVibration$ParallelCombination;
    move-result-object v6
    invoke-virtual {v6, v9, v5}, Landroid/os/CombinedVibration$ParallelCombination;->addVibrator(ILandroid/os/VibrationEffect;)Landroid/os/CombinedVibration$ParallelCombination;
    move-result-object v6
    invoke-virtual {v6}, Landroid/os/CombinedVibration$ParallelCombination;->combine()Landroid/os/CombinedVibration;
    move-result-object v2

    :raven_tick_done
