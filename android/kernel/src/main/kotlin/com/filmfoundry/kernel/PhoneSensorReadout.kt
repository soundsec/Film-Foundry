package com.filmfoundry.kernel

import kotlin.math.log10
import kotlin.math.pow
import kotlin.math.round

/** V7 samples the linear sensor before any scanner RAW encoding. */
internal class PhoneSensorReadout(field: (String)->Any?, private val matrix: Array<FloatArray>?,
    private val curves: Array<List<Pair<Float,Float>>>?) {
    private fun number(value: Any?, key: String, range: ClosedFloatingPointRange<Double>): Double {
        val n=(value as? Number)?.toDouble()
        require(n!=null && n in range) { "Invalid scanner.$key" }
        return n
    }
    private fun int(value: Any?,key: String, min: Int,max: Int): Int {
        val n=number(value,key,min.toDouble()..max.toDouble())
        require(n==n.toInt().toDouble()) { "Expected integer scanner.$key" }
        return n.toInt()
    }
    val gainEv=number(field("sensor_gain_ev") ?: 0,"sensor_gain_ev",-16.0..16.0)
    private val gain=2.0.pow(gainEv).toFloat()
    val dark=number(field("dark_signal") ?: 0,"dark_signal",0.0..1.0).toFloat()
    val bits=int(field("readout_bits") ?: 0,"readout_bits",0,24)
    private val maximum=((1 shl bits)-1).toFloat()
    val spill=number(field("stray_light_fraction") ?: 0,"stray_light_fraction",0.0..1.0).toFloat()
    val radius=int(field("stray_light_radius_px") ?: 8,"stray_light_radius_px",1,512)
    private val space=field("base_reference_space") ?: "recorded_rgb"
    private val picked=field("base_reference_rgb")?.let { rgb ->
        require(rgb is List<*> && rgb.size==3 && space in listOf("linear_sensor","recorded_rgb")) { "Invalid scanner base reference" }
        FloatArray(3) {
            val sample=number(rgb[it],"base_reference_rgb",0.0..1.0)
            require(sample>0) { "Base samples must be positive" }
            sample.toFloat().coerceAtLeast(1e-6f)
        }
    }
    private fun decode(c: Int, code: Float): Float {
        val points=curves?.get(c) ?: return code
        val increasing=points.last().second>points.first().second
        require(points.first().first==0f && points.last().first==1f &&
            points.all { it.second in 0f..1f } && points.zipWithNext().all { (a,b) ->
                if (increasing) b.second>a.second else b.second<a.second
            }) { "Re-sample the base in linear RGB. The device curve cannot be inverted." }
        val index=points.indexOfFirst { if(increasing) it.second>=code else it.second<=code }
        if(index<0) return 1f
        if(index==0) return 1e-6f
        val a=points[index-1]; val b=points[index]
        return (a.first+(code-a.second)/(b.second-a.second)*(b.first-a.first)).coerceIn(1e-6f,1f)
    }
    fun anchor(nominal: FloatArray, removeBase: Boolean): FloatArray {
        if (!removeBase || picked==null) return nominal
        return if (space=="linear_sensor") picked else FloatArray(3) { decode(it,picked[it]) }
    }
    fun read(rgb: FloatArray, light: FloatArray, meter: SensorMeter?=null) {
        val m=matrix
        for(i in rgb.indices step 3) {
            val r=rgb[i]*light[0];val g=rgb[i+1]*light[1];val b=rgb[i+2]*light[2]
            for(c in 0..2) {
                val signal=if (m!=null) m[c][0]*r+m[c][1]*g+m[c][2]*b else when(c) { 0->r;1->g;else->b }
                require(signal.isFinite()) { "Invalid linear scanner signal" }
                val clipped=((signal+dark)*gain).coerceIn(1e-6f,1f)
                rgb[i+c]=if(bits==0) clipped else (round(clipped*maximum)/maximum).coerceAtLeast(1e-6f)
            }
            meter?.pixel(rgb,i)
        }
    }
    fun record(reflected: Boolean=false)=mapOf("model" to "phone_linear_sensor_v7",
        "matrix" to if(matrix==null) "identity" else "rgb_response_3x3_v1",
        "device_curve" to if(curves==null) "none" else "raw_encoding_only",
        "order" to listOf(if(reflected) "backed_reflection" else "illuminated_transmission","local_scatter","response_matrix","dark_signal","sensor_gain","sensor_clip","quantization"),
        "sensor_gain_ev" to gainEv,"dark_signal" to dark,"readout_bits" to bits,
        "stray_light_fraction" to spill,"stray_light_radius_px" to if(spill==0f) 0 else radius)

    fun readings(meter: SensorMeter,blank: FloatArray,anchor: FloatArray,removeBase: Boolean): Map<String,Any?> {
        val pick=removeBase && picked!=null
        val reference=if(pick) anchor else blank
        val readings=meter.record(reference,if(pick) "eyedropper_rgb" else "modeled_blank",
            if(pick) "user_supplied" else "same_capture")
        if(removeBase) readings["balance_exposure"]=if(pick) "user_supplied" else "nominal_lamp"
        return mapOf("capture_measurement" to readings,"same_exposure_blank_rgb" to blank.toList(),
            "scanner_saturation_fraction" to meter.saturation,"scanner_floor_fraction" to meter.floor) +
            if(removeBase) mapOf("base_anchor_rgb" to anchor.toList(),
                "base_balance_source" to if(pick) "eyedropper_rgb" else "generated_clear_base") else emptyMap()
    }
}

/** Per observation, including streamed rows. Only measurements are retained. */
internal class SensorMeter {
    private var pixels=0L
    private val high=LongArray(4)
    private val low=LongArray(4)
    private val min=FloatArray(3) { 1f }
    private val max=FloatArray(3)
    val saturation get()=high[3].toDouble()/pixels
    val floor get()=low[3].toDouble()/pixels
    fun pixel(rgb: FloatArray,i: Int) {
        pixels++
        var hi=false;var lo=false
        for(c in 0..2) {
            val v=rgb[i+c]
            if(v>=1f) { high[c]++;hi=true }
            if(v<=1e-6f) { low[c]++;lo=true }
            if(v<min[c]) min[c]=v
            if(v>max[c]) max[c]=v
        }
        if(hi) high[3]++
        if(lo) low[3]++
    }
    fun record(ref: FloatArray,source: String,exposure: String)=mutableMapOf<String,Any?>(
        "domain" to "linear_sensor","pixels" to pixels,"reference_rgb" to ref.toList(),
        "reference_source" to source,"reference_exposure" to exposure,
        "at_ceiling_rgb" to high.take(3),"at_floor_rgb" to low.take(3),
        "reference_at_ceiling_rgb" to ref.map { it>=1f },"reference_at_floor_rgb" to ref.map { it<=1e-6f },
        "min_net_density_rgb" to List(3) { log10(ref[it])-log10(max[it]) },
        "max_net_density_rgb" to List(3) { log10(ref[it])-log10(min[it]) })
}
