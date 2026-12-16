package com.filmfoundry.kernel

import com.filmfoundry.interchange.CoatingStack
import com.filmfoundry.interchange.ProcessSteps
import com.filmfoundry.interchange.SpecialStockPairs
import kotlin.math.exp
import kotlin.math.expm1
import kotlin.math.log10
import kotlin.math.min
import kotlin.math.pow

private typealias Fields = Map<*, *>

/** Three unit records. Compile the unexposed remainder once, then scale the response
 * by the latent silver image per pixel. Separate records can contribute to several dyes. */
class PhoneCoatingProcess private constructor(
    val paper: Boolean,
    val absorption: Array<FloatArray>,
    val supportFloor: FloatArray?,
    private val first: Float,
    private val conversion: FloatArray?,
    private val fogDose: Double,
    private val iodizing: Boolean,
    private val bleach: Float,
    private val fixed: Float,
    private val silverLeft: Float,
    private val residual: FloatArray,
    internal val wet: PhoneWetCoupling?
) {
    val model get() = when {
        paper -> "phone_silver_dye_bleach_v1"
        wet != null -> "phone_wet_external_coupler_v2"
        else -> "phone_external_coupler_v1"
    }

    private val fog=(-expm1(-fogDose)).toFloat()

    internal fun develop(p: PhoneProcessProgram.Pools, layer: Int, rate: Float) {
        val developed = if (wet != null) {
            val ready = p.activation.coerceIn(0f,1f)
            val inactive = if (rate==1f) wet.firstFog else (-expm1(-fogDose*rate)).toFloat()
            p.halide * (ready * rate.coerceIn(0f,1f) + (1f-ready) * inactive)
        } else if(conversion==null) p.halide * (p.activation * first * rate).coerceIn(0f,1f)
        else {
            val a=p.activation.coerceIn(0f,1f)
            val x=a*conversion.lastIndex
            val i=x.toInt().coerceAtMost(conversion.lastIndex-1)
            val local=(conversion[i]+(conversion[i+1]-conversion[i])*(x-i))*rate
            val inactive=if(rate==1f) fog else (-expm1(-fogDose*rate)).toFloat()
            p.halide*(a*local.coerceIn(0f,1f)+(1f-a)*inactive)
        }
        val remainder = p.halide - developed
        if (paper) {
            val silver=developed+p.silver
            val removed=min(p.dye,silver)*bleach
            p.dye-=removed
            val converted=if(iodizing) silver*bleach else removed
            p.silver=silver-converted
            p.bleached=(p.bleached+if(iodizing) converted else 0f)*(1f-fixed)
        } else {
            // Each column already includes selective re-exposure, coupling and clearing.
            p.dye = remainder
            p.silver = (p.silver + developed + remainder * (1f - residual[layer])) * silverLeft
            p.bleached=0f
        }
        p.halide = remainder * residual[layer] * (1f - fixed)
        p.activation = 0f
        p.coupler = 0f
    }

    companion object {
        private fun Fields.obj(key: String) = this[key] as? Fields ?: error("Missing $key")
        private fun Fields.n(key: String, default: Double, max: Double = 128.0): Double {
            val v = this[key] ?: return default
            require(v is Number && v.toDouble() in 0.0..max) { "Invalid $key" }
            return v.toDouble()
        }
        private fun vec(value: Any?, max: Double = 128.0): DoubleArray {
            require(value is List<*> && value.size == 3)
            return DoubleArray(3) { (value[it] as Number).toDouble().also { v -> require(v in 0.0..max) } }
        }

        private fun rows(film: Fields): List<Fields> {
            val stack = requireNotNull(CoatingStack.read(film["coating_stack"]))
            require(stack["exposure_basis"] in listOf(null,"physical"))
            val paper = SpecialStockPairs.paper(film)
            require(film["image_polarity"] == "positive" &&
                film["medium_process"] == (if (paper) "positive" else "slide") &&
                (paper || film["medium_family"] in listOf(null, "film"))) { "Unsupported coating identity" }
            val layers = (stack["layers"] as List<*>).map { it as Fields }
            val kinds = if (paper) listOf("emulsion","emulsion","emulsion","support")
                else listOf("emulsion","filter","emulsion","emulsion","support")
            require(layers.map { it["kind"] } == kinds)
            val emulsion = layers.filter { it["kind"]=="emulsion" }
            require(emulsion.map { it["record"] } == listOf("B","G","R"))
            require(emulsion.all { row -> row.keys.all { it in setOf("id","kind","record","speed_ev","sensitivity_rgb","preloaded_dyes") } &&
                ("preloaded_dyes" in row) == paper })
            require(layers.last().keys.all { it in setOf("id","kind","reflectance_rgb") } &&
                ("reflectance_rgb" in layers.last()) == paper)
            if (!paper) require(layers[1].keys.all { it in setOf("id","kind","density_rgb") })
            return layers
        }

        /** Ray direction is used both at capture and for in-bath selective lights. */
        private fun response(layers: List<Fields>, rear: Boolean, paperBase: DoubleArray?=null): Array<FloatArray> {
            val matrix=Array(3) { FloatArray(3) }
            val pass=DoubleArray(3) { 1.0 }
            val path=when {
                paperBase!=null -> layers + layers.dropLast(1).asReversed()
                rear -> layers.asReversed()
                else -> layers
            }
            for (row in path) {
                if (paperBase!=null && row["kind"]=="support") {
                    val reflectance=vec(row["reflectance_rgb"],1.0)
                    for (c in 0..2) pass[c]*=reflectance[c]*10.0.pow(-2.0*paperBase[c])
                    continue
                }
                if (row["kind"]=="filter") {
                    val density=vec(row["density_rgb"])
                    for (c in 0..2) pass[c]*=10.0.pow(-density[c])
                }
                if (row["kind"]!="emulsion") continue
                val index="RGB".indexOf(row["record"] as String)
                val speed=2.0.pow((row["speed_ev"] as? Number)?.toDouble() ?: 0.0)
                val sensitivity=vec(row["sensitivity_rgb"])
                // Evaluate the exposure at the middle of each dyed layer on both passes.
                val dye=if(paperBase!=null) row.obj("preloaded_dyes").values.single() as Fields else null
                val amount=dye?.n("equivalents_per_unit",0.0) ?: 0.0
                val density=dye?.let { vec(it["density_rgb"]) }
                for (c in 0..2) {
                    val half=if(density==null) 1.0 else 10.0.pow(-.5*amount*density[c])
                    matrix[index][c]+=(pass[c]*half*speed*sensitivity[c]).toFloat()
                    pass[c]*=half*half
                }
            }
            return matrix
        }

        fun sensitivity(film: Fields, rear: Boolean): Array<FloatArray>? {
            if (!SpecialStockPairs.external(film)) return null
            require(!rear || !SpecialStockPairs.paper(film)) { "反射支撑不能从背面曝光 / Opaque support" }
            require(film["color_process"] in listOf(null,"color") && film["spectral_exposure_profile"]==null &&
                film["spectral_material_profile"]==null && film["halide_pattern"]==null)
            val base=if(SpecialStockPairs.paper(film)) film["film_base_density_rgb"]?.let { vec(it) }
                ?: DoubleArray(3) else null
            return response(rows(film),rear,base)
        }

        fun initialDyes(film: Fields): FloatArray {
            val result=FloatArray(3)
            if (SpecialStockPairs.paper(film)) for (row in rows(film).take(3)) {
                val supply=row.obj("preloaded_dyes").values.single() as Fields
                result["RGB".indexOf(row["record"] as String)]=supply.n("equivalents_per_unit",0.0).toFloat()
            }
            return result
        }

        fun compile(film: Fields, develop: Map<String,Any?>, recordOptics: Boolean=false): PhoneCoatingProcess? {
            val external = SpecialStockPairs.external(film)
            if (!external && develop["coating_program"] == null) return null
            require(external && develop["coating_program"] != null) { "请同时选择配套材料与冲洗工艺 / Select the matching stock and process together" }
            require(develop["program_key"] in listOf(null,"auto") && develop["process_steps"]==null &&
                develop["chemistry"] in listOf(null,"native"))
            ProcessSteps.validateShared(develop)
            val layers=rows(film)
            val paper=SpecialStockPairs.paper(film)
            val program=develop.obj("coating_program")
            require(program.keys==setOf("objects","sequence","output_polarity") && program["output_polarity"]=="positive")
            val objects=program.obj("objects")
            require(objects.keys==setOf("working_baths","products","lights"))
            val baths=objects.obj("working_baths")
            val sequence=program["sequence"] as List<*>
            require(sequence.size in 3..24)
            val actions=sequence.map { entry ->
                val step=entry as Fields
                if ("light" in step) {
                    require(step.keys==setOf("light","side") && step["side"] in listOf("base","emulsion"))
                    "light"
                } else {
                    require(step.keys.all { it=="bath" || it=="conditions" })
                    baths.obj(step["bath"] as String)["action"] as String
                }
            }
            val schema=actions.joinToString(" ")
            val end="bleach_silver fix_halide"
            val selective="develop_silver light develop_color light develop_color"
            if (paper) require(schema=="develop_silver silver_dye_bleach fix_halide")
            else require(schema in setOf(
                "$selective develop_color condition_silver $end", "$selective develop_color $end",
                "$selective light develop_color $end", "$selective activate_remaining_halide develop_color $end",
                "develop_silver remove_silver light develop_color rehalogenate_and_bleach_dye light develop_color rehalogenate_and_bleach_dye light develop_color $end"))
            val overrides=(develop["bath_overrides"] as? List<*>).orEmpty().map { it as Fields }
            require(overrides.isEmpty() || paper && overrides.all { (it["bath"] as Number).toInt() in 1..3 })
            val front by lazy { response(layers,false) }
            val back by lazy { response(layers,true) }
            val matrix=Array(3) { FloatArray(3) }
            val support=if(paper) {
                for (row in layers.take(3)) {
                    val i="RGB".indexOf(row["record"] as String)
                    val dye=row.obj("preloaded_dyes").values.single() as Fields
                    val density=vec(dye["density_rgb"])
                    for(c in 0..2) matrix[c][i]=density[c].toFloat()
                }
                val reflectance=vec(layers.last()["reflectance_rgb"],1.0)
                FloatArray(3) { -log10(reflectance[it].coerceAtLeast(1e-8)).toFloat() }
            } else null
            val residual=FloatArray(3) { 1f }
            val active=FloatArray(3)
            var first=1f
            var conversion: FloatArray?=null
            var fogDose=0.0
            var iodizing=false
            var bleach=1f
            var fixed=1f
            var conditioned=0f
            var silverLeft=0f
            var bathIndex=0
            for ((index,raw) in sequence.withIndex()) {
                val step=raw as Fields
                val action=actions[index]
                if (action=="light") {
                    val dose=vec(objects.obj("lights")[step["light"]])
                    val sensitivity=if(step["side"]=="base") back else front
                    for(i in 0..2) {
                        val hit=(0..2).sumOf { c -> dose[c]*sensitivity[i][c] }
                        active[i]+= (residual[i]-active[i])*(1-exp(-hit)).toFloat()
                    }
                    continue
                }
                val bath=baths.obj(step["bath"] as String)
                bathIndex++
                val conditions=step["conditions"] as? Fields ?: emptyMap<String,Any?>()
                require(conditions.keys.all { it=="time_min" || it=="temperature_c" })
                val override=overrides.firstOrNull { (it["bath"] as Number).toInt()==bathIndex }
                val solution=override?.obj("solution")
                require(override==null || override["action"]==action)
                val sharedTime=develop.n("time_min",3.0)
                val sharedTemp=develop.n("temperature_c",24.0,60.0)
                val time=conditions.n("time_min",sharedTime)
                val temperature=conditions.n("temperature_c",sharedTemp,60.0)
                val minutes=override?.n("time_min",time) ?: time
                val temp=override?.n("temperature_c",temperature,60.0) ?: temperature
                require(minutes>=.1 && minutes<=120)
                val activity=(solution?.n("rate_per_minute",1.0) ?: 1.0)*
                    (solution?.n("q10",2.0) ?: 2.0).pow((temp-(solution?.n("reference_temperature_c",24.0) ?: 24.0))/10.0)
                // An uncalibrated program step denotes full conversion, without an implicit timer.
                val amount=if(solution==null && conditions.isEmpty() && develop["time_min"]==null &&
                    develop["temperature_c"]==null) 1f else (1-exp(-minutes*activity)).toFloat()
                require(amount.isFinite() && bath.keys.all { it in setOf("action","product","equivalents_per_pixel","nucleator_dose",
                    "condition_fraction","unconditioned_bleach_fraction","front_depth") })
                when(action) {
                    "develop_silver" -> {
                        first=amount
                        if(paper && solution!=null) {
                            val bathResponse=PhoneBathCharacter(develop+mapOf("temperature_c" to temp,
                                "time_min" to minutes),doseResponse=true)
                            // Selectivity acts on the reactive share only. Fog consumes inactive salt.
                            val exponent=bathResponse.gamma-1f
                            conversion=FloatArray(1025) { i ->
                                val a=i/1024f
                                val t=((a-.35f)/.65f).coerceIn(0f,1f)
                                first*(2f*a.coerceAtLeast(1e-6f)).pow(exponent)*
                                    (1f-bathResponse.compensation*.65f*t*t*(3f-2f*t))
                            }
                            val stress=1.0+4*bathResponse.exhaustion+.10*maxOf(temp-20,0.0)+
                                .5*maxOf(bathResponse.n("concentration",1.0)-1,0.0)+.35*maxOf(bathResponse.push,0.0)
                            fogDose=.002*stress*minutes*activity*film.n("chemical_fog_susceptibility",1.0,10.0)
                        }
                    }
                    "activate_remaining_halide" -> residual.copyInto(active)
                    "develop_color" -> {
                        val product=vec(objects.obj("products")[bath["product"]],32.0)
                        val fog=(1-exp(-bath.n("nucleator_dose",0.0))).toFloat()
                        // Divide the bath's per-pixel supply between the three unit records.
                        val supply=min(1.0,bath.n("equivalents_per_pixel",3.0)/3).toFloat()
                        for(i in 0..2) {
                            active[i]+=(residual[i]-active[i])*fog
                            val silver=active[i]*amount
                            residual[i]-=silver
                            active[i]=0f
                            for(c in 0..2) matrix[c][i]+=product[c].toFloat()*silver*supply
                        }
                    }
                    "rehalogenate_and_bleach_dye" -> {
                        val depth=bath.n("front_depth",0.0,1.0)
                        for(i in 0..2) if ((2.5-i)/3.0<depth) {
                            residual[i]=1f
                            active[i]=0f
                            for(c in 0..2) matrix[c][i]=0f
                        }
                    }
                    "condition_silver" -> conditioned=bath.n("condition_fraction",1.0,1.0).toFloat()
                    "bleach_silver" -> silverLeft=(1f-conditioned)*(1f-bath.n("unconditioned_bleach_fraction",1.0,1.0).toFloat())
                    "silver_dye_bleach" -> {
                        bleach=amount
                        iodizing=solution?.get("reagent")=="iodizing_dye_bleach"
                    }
                    "fix_halide" -> fixed=amount
                    "remove_silver" -> Unit // The first silver image clears before any dye-bearing silver forms.
                    else -> error("Unsupported coating action")
                }
            }
            // Only the full-conversion two-primary program has a closed
            // last stage. Other stock families retain their compiled program.
            val wet = if (recordOptics && !paper && schema=="$selective develop_color condition_silver $end" &&
                first==1f && fixed==1f && silverLeft==0f && sequence.none { "conditions" in (it as Fields) } &&
                develop["time_min"]==null && develop["temperature_c"]==null) {
                val rear = sequence[1] as Fields
                val face = sequence[3] as Fields
                val red = vec(objects.obj("lights")[rear["light"]])
                val blue = vec(objects.obj("lights")[face["light"]])
                val colors = listOf(2,4,5).map { baths.obj((sequence[it] as Fields)["bath"] as String) }
                if (rear["side"]=="base" && face["side"]=="emulsion" && red[1]==0.0 && red[2]==0.0 &&
                    blue[0]==0.0 && blue[1]==0.0 && colors.all { it.n("equivalents_per_pixel",3.0)>=3.0 } &&
                    colors.take(2).all { it.n("nucleator_dose",0.0)==0.0 } && colors.last().n("nucleator_dose",0.0)>=24.0) {
                    val base = film["film_base_density_rgb"]?.let { vec(it)[0] } ?: 0.0
                    fogDose = PhoneBathCharacter(develop.entries.associate { it.key.toString() to it.value },
                        doseResponse=true).fogDose * film.n("chemical_fog_susceptibility",1.0,10.0)
                    for (i in 0..2) {
                        val dye = vec(objects.obj("products")[colors[i]["product"]],32.0)
                        for (c in 0..2) matrix[c][i] = dye[c].toFloat()
                    }
                    PhoneWetCoupling(DoubleArray(3) { red[0]*back[it][0]*10.0.pow(-base) },
                        DoubleArray(3) { blue[2]*front[it][2] }, matrix[2][0], fogDose)
                } else null
            } else null
            return PhoneCoatingProcess(paper,matrix,support,first,conversion,fogDose,iodizing,bleach,fixed,silverLeft,residual,wet)
        }
    }
}
