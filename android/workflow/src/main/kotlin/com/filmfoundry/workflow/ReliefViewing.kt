package com.filmfoundry.workflow

import com.filmfoundry.interchange.OpticalPreview
import com.filmfoundry.kernel.PhoneRelief

/** A view-only session. Capture, development and the static scanner never depend on viewer pose. */
class ReliefViewing private constructor(private val surface: PhoneRelief, rotation: Int) :
    SurfaceViewing(surface.width, surface.height, rotation) {
    constructor(preview: OpticalPreview, film: Map<String, Any?> = emptyMap(), rotation: Int = 0,
                check: () -> Unit = {}) : this(PhoneRelief(preview.archive, film, check), rotation)

    val recorded get() = surface.recorded
    val retention get() = surface.retention
    val assumedSize get() = surface.assumedSize
    @Volatile var enhanced = false

    override fun render(pose: PlatePose, linear: FloatArray, check: () -> Unit) =
        surface.render(pose.light, pose.eye, enhanced, linear, check)
}
