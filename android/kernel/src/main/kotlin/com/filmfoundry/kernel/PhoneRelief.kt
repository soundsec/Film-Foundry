package com.filmfoundry.kernel

import com.filmfoundry.interchange.DataKernel
import com.filmfoundry.interchange.DevelopedOpticalArchive
import com.filmfoundry.interchange.FilmRebateGeometry
import kotlin.math.*

/** Prepared front-surface viewer for a bounded optical proxy. One serial renderer per viewer. */
class PhoneRelief private constructor(archive: DevelopedOpticalArchive, originalFilm: Map<*, *>,
                                      check: () -> Unit, frontOnly: Boolean) {
    constructor(archive: DevelopedOpticalArchive, originalFilm: Map<*, *> = emptyMap<String, Any?>(),
                check: () -> Unit = {}) : this(archive,originalFilm,check,false)

    companion object {
        fun frontSurface(archive: DevelopedOpticalArchive,film: Map<*, *>,check: () -> Unit) =
            PhoneSceneTransmission.FrontReflection(PhoneRelief(archive,film,check,true))
    }

    val width = archive.opticalDensityRgb.shape[1]
    val height = archive.opticalDensityRgb.shape[0]
    val recorded = archive.emulsionGeometry != null
    val retention: Double
    val assumedSize: Boolean
    private val pitch: Double
    private val count = width * height
    private val backdrop: FloatArray?
    private val coverage: FloatArray?
    private val alphaSquared: FloatArray
    private val gradient: FloatArray
    private val normals: FloatArray
    private var preparedGain = 0f

    init {
        val metadata = archive.metadata
        PhoneReflection.requireFilm(metadata)
        val process = metadata["film_process_model"] as? Map<*, *>
        val saved = process?.get("relief_response")
        val response = requireNotNull(if (saved != null) PhoneReliefResponse.parse(saved)
            else PhoneReliefResponse.stock(originalFilm, metadata)) { "Unsupported film relief response" }
        val dry = archive.emulsionGeometry?.values
        val dryRecord = process?.get(DataKernel.EMULSION_GEOMETRY_KEY) as? Map<*, *>
        retention = (dryRecord?.get("relief_retention") as? Number)?.toDouble() ?: response.retention
        val geometry = process?.get(DataKernel.MATERIAL_GEOMETRY_KEY) as? Map<*, *>
        val length = (geometry?.get("frame_long_edge_mm") as? Number)?.toDouble()?.takeIf { it.isFinite() && it > 0 }
        assumedSize = length == null
        val gateW = FilmRebateGeometry.gateRows(metadata, width, columns = true).count()
        val gateH = FilmRebateGeometry.gateRows(metadata, height).count()
        pitch = 1000.0 * (length ?: 36.0) / max(gateW, gateH)

        val density = archive.opticalDensityRgb.values
        val base = archive.clearBaseOpticalDensityRgb
        backdrop = if (frontOnly) null else FloatArray(3 * count)
        val holes = ScanPerforations.from(metadata, width, height) { y ->
            density.copyOfRange(y * width * 3, (y + 1) * width * 3)
        }
        coverage = holes?.fractions(0, height)?.also { mask ->
            for (p in mask.indices) mask[p] = 1f - mask[p]
        }
        val thickness = FloatArray(count)
        alphaSquared = FloatArray(count)
        val proxyAlpha = (.1 * response.roughness / .08).coerceIn(.025, 1.0).toFloat()
        val clearT = FloatArray(3) { 10.0.pow(-(base?.get(it) ?: 0f).toDouble()).toFloat() }
        for (p in 0 until count) {
            if (p % width == 0) check()
            val cover = coverage?.get(p) ?: 1f
            var absorbed = 0f
            if (backdrop != null || dry == null) for (c in 0..2) {
                val i = p * 3 + c
                val t = 10.0.pow(-density[i].toDouble()).toFloat()
                // Neutral, dim backing seen through two film passes, in the native polarity.
                if (backdrop != null) backdrop[i] = .22f * t * t * cover
                if (dry == null) absorbed += 1f - min(1f, t / max(clearT[c], 1e-30f))
            }
            // Stored heights already include retention. Three equivalents span the density proxy.
            thickness[p] = (dry?.get(2 * p) ?: (absorbed * retention).toFloat()) * cover
            val alpha = dry?.get(2 * p + 1) ?: proxyAlpha
            alphaSquared[p] = alpha * alpha
        }
        normals = FloatArray(3 * count)
        val slopes = slopes(thickness, check)
        // The live path uses physical slopes only. Prepare them off the camera worker.
        gradient = if(frontOnly) {
            prepareNormals(1f,check,slopes)
            FloatArray(0)
        } else slopes
    }

    private fun slopes(z: FloatArray, check: () -> Unit): FloatArray {
        val sigma = 12.0 / pitch
        val radius = min(max(width, height), ceil(3 * sigma).toInt())
        // Skip the convolution if even its nearest neighbour has negligible weight.
        if (radius > 0 && exp(-.5 / (sigma * sigma)) > 1e-8) {
            val weights = DoubleArray(radius * 2 + 1) { exp(-.5 * ((it - radius) / sigma).pow(2)) }
            val sum = weights.sum()
            for (i in weights.indices) weights[i] /= sum
            val tmp = FloatArray(count)
            fun smooth(values: FloatArray) {
                for (y in 0 until height) {
                    check()
                    for (x in 0 until width) {
                        var v = 0.0
                        for (d in -radius..radius)
                            v += weights[d + radius] * values[y * width + (x + d).coerceIn(0, width - 1)]
                        tmp[y * width + x] = v.toFloat()
                    }
                }
                for (y in 0 until height) {
                    check()
                    for (x in 0 until width) {
                        var v = 0.0
                        for (d in -radius..radius)
                            v += weights[d + radius] * tmp[(y + d).coerceIn(0, height - 1) * width + x]
                        values[y * width + x] = v.toFloat()
                    }
                }
            }
            smooth(z)
            coverage?.copyOf()?.let { mask ->
                smooth(mask)
                for (i in z.indices) z[i] /= max(mask[i], 1e-12f)
            }
        }
        val out = FloatArray(count * 2)
        val scale = (1.0 / (8.0 * pitch)).toFloat()
        for (y in 0 until height) {
            check()
            val top = max(0, y - 1) * width
            val mid = y * width
            val bot = min(height - 1, y + 1) * width
            for (x in 0 until width) {
                val p = mid + x
                val left = max(0, x - 1)
                val right = min(width - 1, x + 1)
                // Air has no normal and must not create a cliff at the perforation.
                fun at(i: Int) = if (coverage?.get(i) == 0f) z[p] else z[i]
                val tl = at(top + left); val tr = at(top + right)
                val bl = at(bot + left); val br = at(bot + right)
                out[p * 2] = (tl - tr + 2 * (at(mid + left) - at(mid + right)) + bl - br) * scale
                out[p * 2 + 1] = (bl - tl + 2 * (at(bot + x) - at(top + x)) + br - tr) * scale
            }
        }
        return out
    }

    private fun prepareNormals(gain: Float, check: () -> Unit, slopes: FloatArray = gradient) {
        if (preparedGain == gain) return
        preparedGain = 0f
        for (p in 0 until count) {
            if (p % width == 0) check()
            val x = slopes[2 * p] * gain
            val y = slopes[2 * p + 1] * gain
            val nz = 1f / sqrt(1f + x * x + y * y)
            normals[p * 3] = x * nz
            normals[p * 3 + 1] = y * nz
            normals[p * 3 + 2] = nz
        }
        preparedGain = gain
    }

    /** Unit directions in film space, x right, y up. Directional GGX with correlated Smith masking. */
    fun render(light: DoubleArray, eye: DoubleArray, enhanced: Boolean, rgb: FloatArray, check: () -> Unit = {}) {
        require(rgb.size == 3 * count && backdrop != null)
        require(light[2] > 0 && eye[2] > 0)
        prepareNormals(if (enhanced) 8f else 1f, check)
        val lx = light[0].toFloat(); val ly = light[1].toFloat(); val lz = light[2].toFloat()
        val vx = eye[0].toFloat(); val vy = eye[1].toFloat(); val vz = eye[2].toFloat()
        val len = sqrt((lx + vx).pow(2) + (ly + vy).pow(2) + (lz + vz).pow(2))
        val hx = (lx + vx) / len; val hy = (ly + vy) / len; val hz = (lz + vz) / len
        val c = (lx * hx + ly * hy + lz * hz).coerceIn(0f, 1f)
        val strength = reflectedPower(c)
        for (y in 0 until height) {
            check()
            for (p in y * width until (y + 1) * width) {
                val i = 3 * p
                val nx = normals[i]; val ny = normals[i + 1]; val nz = normals[i + 2]
                val l = nx * lx + ny * ly + nz * lz
                val v = nx * vx + ny * vy + nz * vz
                val glint = specular(p,l,v,nx*hx+ny*hy+nz*hz,strength)
                for (k in i..i + 2) rgb[k] = backdrop[k] * lz + glint
            }
        }
    }

    private fun reflectedPower(c: Float): Float {
        val ct = sqrt(1f - (1f - c * c) / 2.25f)
        val rs = (c - 1.5f * ct) / (c + 1.5f * ct)
        val rp = (1.5f * c - ct) / (1.5f * c + ct)
        return .35f * .5f * (rs * rs + rp * rp)
    }

    private fun specular(p: Int, l: Float, v: Float, half: Float, strength: Float): Float {
        if (l <= 0f || v <= 0f) return 0f
        val h = min(1f,half)
        val a = alphaSquared[p]
        val d = 1f - (1f - a) * h * h
        val smith = l * sqrt(a + (1f - a) * v * v) + v * sqrt(a + (1f - a) * l * l)
        return strength * a * l / (2f * d * d * smith) * (coverage?.get(p) ?: 1f)
    }

    /** Live viewing has a finite viewpoint so the reflected lamp travels across the sheet. */
    internal fun front(light: DoubleArray, eye: DoubleArray, weight: Float, out: FloatArray,
                       x0: Int, x1: Int, y0: Int, y1: Int, check: () -> Unit) {
        require(out.size == count && weight in 0f..1f && light[2] > 0 && eye[2] > 0)
        val lx=light[0].toFloat(); val ly=light[1].toFloat(); val lz=light[2].toFloat()
        // Distance to the centre is two long edges. Positions use pixel centres and y up.
        val distance=2f*max(width,height)
        val ex=eye[0].toFloat()*distance+(width-1)*.5f
        val ey=eye[1].toFloat()*distance-(height-1)*.5f
        val ez=eye[2].toFloat()*distance
        for (y in y0 until y1) {
            check()
            val dy=ey+y
            val yz=dy*dy+ez*ez
            val lightYZ=dy*ly+ez*lz
            for (x in x0 until x1) {
                val p=y*width+x
                val i=p*3
                if(coverage!=null && coverage[p]==0f) { out[p]=0f;continue }
                val nx=normals[i]; val ny=normals[i+1]; val nz=normals[i+2]
                val dx=ex-x
                val inv=1f/sqrt(dx*dx+yz)
                val l=nx*lx+ny*ly+nz*lz
                val v=(nx*dx+ny*dy+nz*ez)*inv
                if(l<=0f || v<=0f) { out[p]=0f;continue }
                // |L+V| = 2 L·H. Neither the view nor the half vector needs a per-pixel buffer.
                val length=sqrt(2f+2f*((lx*dx+lightYZ)*inv).coerceIn(-1f,1f))
                out[p]=if(length<=1e-6f) 0f else
                    specular(p,l,v,(l+v)/length,reflectedPower(.5f*length))*weight
            }
        }
    }
}
