package com.filmfoundry.workflow

import com.filmfoundry.interchange.MaterialProducts
import com.filmfoundry.kernel.RgbVolume
import com.filmfoundry.kernel.materials.MaterialFamily
import com.filmfoundry.kernel.materials.MaterialView
import com.filmfoundry.kernel.materials.PhoneMaterialKernel
import com.filmfoundry.kernel.materials.PhoneMaterialObserve

/** Pixels owned by the caller. The app does not need the kernel type. */
data class StillPixels(val width: Int, val height: Int, val values: FloatArray)
/** A finished single sheet. Peel-apart keeps the donor sheet until the user peels it off. */
data class MaterialPicture(val image: StillPixels, val peelSheet: StillPixels?, val products: MaterialProducts) {
    val silverPlate get()=products.takeIf { it.bodies.singleOrNull()?.role=="silver_plate" }
}

/** One still, one material, one observed image. It does not create a roll. */
object ExperimentalMaterialShot {
    const val BASIC_LONG_EDGE = 1280
    data class Choice(val id: String, val zh: String, val en: String, val family: MaterialFamily,
                      val parameters: Map<String, Any?>, val steps: List<Pair<String, Map<String, Any?>>>) {
        val familyId get() = family.id
        val usesPack get()=family==MaterialFamily.PEEL || family==MaterialFamily.INSTANT
        val defaultPackSize get()=when(family) { MaterialFamily.PEEL->10;MaterialFamily.INSTANT->8;else->0 }
        val canChangeWhileShooting get()=family==MaterialFamily.SILVER || family==MaterialFamily.PAPER || family==MaterialFamily.CYANOTYPE
        val negativeResponse get()=when(family) {
            MaterialFamily.PAPER -> parameters["kind"]!="direct_positive"
            MaterialFamily.WET -> parameters["support"]=="glass_negative"
            MaterialFamily.CYANOTYPE,MaterialFamily.PLATINUM -> true
            else -> false
        }
        val pairedNegative get()=parameters["donor_mode"]=="silver_negative"
        val glassNegative get()=family==MaterialFamily.WET && negativeResponse
        fun familyName(zh: Boolean) = when (family) {
            MaterialFamily.PEEL -> if (zh) "撕拉片" else "Peel-apart"
            MaterialFamily.INSTANT -> if (zh) "拍立得" else "Integral instant"
            MaterialFamily.SILVER -> if (zh) "银版" else "Silver plate"
            MaterialFamily.PAPER -> if (zh) "相纸" else "Photographic paper"
            MaterialFamily.WET -> if (zh) "湿版" else "Wet plate"
            MaterialFamily.CYANOTYPE -> if (zh) "蓝晒" else "Cyanotype"
            MaterialFamily.PLATINUM -> if (zh) "铂钯" else "Platinum / palladium"
        }
    }

    val choices: List<Choice> = BuiltinSheetMaterials.choices.flatMap { stock ->
        val extra = when (stock.id) {
            "paper-direct_positive" -> stock.copy(id = "paper-flash", zh = "预闪直接正像纸", en = "Preflashed direct-positive paper",
                parameters = stock.parameters + ("preflash_dose" to .035))
            "cyanotype" -> stock.copy(id = "cyanotype-display", zh = "日照褪蓝", en = "Light-faded cyanotype",
                steps = stock.steps + ("display_fade" to mapOf("seconds" to 14400.0)))
            "platinum" -> stock.copy(id = "platinum-out", zh = "晒出型铂钯", en = "Printing-out platinum/palladium",
                parameters = stock.parameters + mapOf("humidity" to .8, "printout_strength" to 1.0),
                steps = stock.steps.filter { it.first != "develop" })
            else -> null
        }
        listOfNotNull(stock, extra)
    }

    /** The roll is page zero. Preserve catalogue order and group all variants. */
    val families: List<List<Choice>> = choices.groupBy { it.familyId }.values.toList()
    fun pageOf(choiceId: String?) = families.indexOfFirst { group -> group.any { it.id == choiceId } } + 1

    fun rotateClockwise(width: Int, height: Int, rgb: FloatArray, degrees: Int): StillPixels {
        require(rgb.size == width * height * 3)
        val turn = ((degrees % 360) + 360) % 360
        require(turn % 90 == 0) { "Rotation must be a quarter turn" }
        if (turn == 0) return StillPixels(width, height, rgb.copyOf())
        val outW = if (turn == 180) width else height
        val outH = if (turn == 180) height else width
        val out = FloatArray(rgb.size)
        for (y in 0 until height) for (x in 0 until width) {
            val dx: Int
            val dy: Int
            when (turn) {
                90 -> { dx = height - 1 - y; dy = x }
                180 -> { dx = width - 1 - x; dy = height - 1 - y }
                else -> { dx = y; dy = width - 1 - x }
            }
            val from = (y * width + x) * 3
            val to = (dy * outW + dx) * 3
            out[to] = rgb[from]; out[to + 1] = rgb[from + 1]; out[to + 2] = rgb[from + 2]
        }
        return StillPixels(outW, outH, out)
    }

    /** Box-filter the still down to the basic camera's long edge. Values stay in the caller's encoding. */
    fun fit(width: Int, height: Int, rgb: FloatArray, longEdge: Int = BASIC_LONG_EDGE): StillPixels {
        require(longEdge >= 2 && rgb.size == width * height * 3)
        if(maxOf(width,height)<=longEdge) return StillPixels(width,height,rgb.copyOf())
        return reduce(width,height,longEdge,{ _,_ -> }) { index,c -> rgb[index*3+c] }
    }

    /** Read only the source rows needed by one output row. Retain the box filter
     * and sum encoded Float samples in exactly the original order. */
    fun fitArgb(width: Int,height: Int,longEdge: Int=BASIC_LONG_EDGE,read: (Int,Int,IntArray)->Unit): StillPixels {
        return fitArgbRows(width,height,longEdge,0,null,read)
    }

    fun fitArgbRows(width: Int,height: Int,longEdge: Int,start: Int,rows: Int?,
                    read: (Int,Int,IntArray)->Unit): StillPixels {
        var first=0
        var band=IntArray(0)
        return reduce(width,height,longEdge,{ y,count ->
            if(band.size<width*count) band=IntArray(width*count)
            first=y*width
            read(y,count,band)
        },start,rows) { index,c -> ((band[index-first] ushr (16-8*c)) and 255)/255f }
    }

    /** RAW and gain-map samples are already linear. Read a contiguous group of
     * source rows only once. Keep the full-frame grid even at band boundaries. */
    fun fitLinearRows(width: Int,height: Int,edge: Int,start: Int,rows: Int,
                      read: (Int,Int)->FloatArray): StillPixels {
        val target=SheetSize.fit(width,height,edge)
        require(rows>0 && start in 0..target.height-rows)
        val first=(start.toLong()*height/target.height).toInt()
        val last=((start+rows).toLong()*height/target.height).toInt()
        val rgb=read(first,last-first)
        require(rgb.size.toLong()==3L*width*(last-first))
        if(target.width==width && target.height==height) return StillPixels(width,rows,rgb)
        return reduce(width,height,edge,{ _,_-> },start,rows) { i,c -> rgb[(i-first*width)*3+c] }
    }

    private inline fun reduce(width: Int,height: Int,longEdge: Int,
        begin: (Int,Int)->Unit,start: Int=0,rows: Int?=null,sample: (Int,Int)->Float): StillPixels {
        require(width>0 && height>0 && longEdge>=2)
        val scale=maxOf(1.0,maxOf(width,height).toDouble()/longEdge)
        val outW = maxOf(1, (width / scale).toInt())
        val outH = maxOf(1, (height / scale).toInt())
        val count=rows ?: outH
        require(start>=0 && count>0 && start<=outH-count)
        val out = FloatArray(outW * count * 3)
        for(y in start until start+count) {
            val y0 = y * height / outH
            val y1 = maxOf(y0 + 1, (y + 1) * height / outH)
            begin(y0,y1-y0)
            for(x in 0 until outW) {
                val x0=x*width/outW;val x1=maxOf(x0+1,(x+1)*width/outW)
                var r=0.0;var g=0.0;var b=0.0;var n=0
                for(yy in y0 until y1) for(xx in x0 until x1) {
                    val i=yy*width+xx
                    r+=sample(i,0);g+=sample(i,1);b+=sample(i,2);n++
                }
                val o=((y-start)*outW+x)*3
                out[o]=(r/n).toFloat();out[o+1]=(g/n).toFloat();out[o+2]=(b/n).toFloat()
            }
        }
        return StillPixels(outW, count, out)
    }

    fun choice(id: String)=choices.firstOrNull { it.id==id } ?: error("Unknown sheet material")

    fun develop(image: StillPixels, choiceId: String, seed: Long = 1L,
                invertPhoto: Boolean=choice(choiceId).negativeResponse): MaterialPicture {
        val source=RgbVolume(image.width,image.height,linearRgb=image.values)
        val light=if(invertPhoto) com.filmfoundry.kernel.materials.SheetLight.inverted(source) else source
        val stock=choice(choiceId)
        return form(light,stock,seed,initialRecord(stock,invertPhoto))
    }

    internal fun initialRecord(stock: Choice,invert: Boolean)=mapOf("invert_photo" to invert,
        "phone_negative_image" to (stock.negativeResponse xor invert))

    internal fun form(light: RgbVolume, choice: Choice, seed: Long, record: Map<String,Any?>,
                      groupId: String=java.util.UUID.randomUUID().toString(),check: ()->Unit={},
                      firstRow: Int=0,fullHeight: Int=light.height,showDonor: Boolean=true): MaterialPicture {
        val steps=if(choice.pairedNegative) choice.steps+("clear_donor" to emptyMap<String,Any?>()) else choice.steps
        val formed=PhoneMaterialKernel.formRows(choice.family,light,choice.parameters,groupId,seed,steps,firstRow,fullHeight,check)
        val provenance=com.filmfoundry.interchange.RecipeJson.objectMap(formed.provenanceJson)
        val process=(provenance["process"] as Map<*,*>).entries.associate { it.key as String to it.value }
        val updated=provenance+("process" to (process+record))+("phone_material_choice" to choice.id)
        val products=MaterialProducts(groupId,formed.bodies,com.filmfoundry.interchange.RecipeJson.text(updated))
        val print=products.bodies.first { it.role!="donor_residue" && it.role!="silver_negative" }
        val cover=products.bodies.firstOrNull { it.role=="donor_residue" || it.role=="silver_negative" }
        fun pixels(body: com.filmfoundry.interchange.MaterialBody): StillPixels {
            val angle=if(choice.family==MaterialFamily.SILVER) Math.toRadians(25.0) else 0.0
            val observed=PhoneMaterialObserve.observe(body,MaterialView(viewDirection=listOf(kotlin.math.sin(angle),0.0,kotlin.math.cos(angle))),check)
            return StillPixels(observed.width,observed.height,observed.linearRgb)
        }
        return MaterialPicture(pixels(print),if(showDonor) cover?.let(::pixels) else null,products)
    }
}
