package com.filmfoundry.interchange

import kotlin.math.roundToInt

/** One view onto continuous film. Each entering piece retains its original frame index. */
class FilmStripWindow(val frame: Int, val width: Int, val offset: Double) {
    init { require(width > 0 && offset.isFinite() && offset in -0.5..0.5) }
    val shift = (width * offset).roundToInt()
    val adjacent = (frame + if (shift > 0) -1 else 1).coerceIn(0, 9999)
    fun fromAdjacent(x: Int) = x - shift !in 0 until width
    fun localX(x: Int): Int = Math.floorMod(x - shift, width)
}

/** The gate keeps the exposure number; the factory plate repeats every eight perforations. */
class FilmFactoryWindow(gate: FilmStripWindow, val halfFrame: Boolean) {
    val part=if(halfFrame) Math.floorMod(gate.frame-1,2) else 0
    val origin=part*gate.width
    val plate=if(halfFrame) FilmStripWindow((gate.frame+1)/2,2*gate.width,gate.offset/2) else gate
}

/** Same Code 128 C symbol widths and batch/frame namespace as contracts/edge_barcode.py. */
object FilmEdgeCode {
    private val widths = """
212222 222122 222221 121223 121322 131222 122213 122312 132212 221213
221312 231212 112232 122132 122231 113222 123122 123221 223211 221132
221231 213212 223112 312131 311222 321122 321221 312212 322112 322211
212123 212321 232121 111323 131123 131321 112313 132113 132311 211313
231113 231311 112133 112331 132131 113123 113321 133121 313121 211331
231131 213113 213311 213131 311123 311321 331121 312113 312311 332111
314111 221411 431111 111224 111422 121124 121421 141122 141221 112214
112412 122114 122411 142112 142211 241211 221114 413111 241112 134111
111242 121142 121241 114212 124112 124211 411212 421112 421211 212141
214121 412121 111143 111341 131141 114113 114311 411113 411311 113141
114131 311141 411131 211412 211214 211232
    """.trimIndent().trim().split(Regex("\\s+"))

    fun payload(batch: Int, frame: Int): String {
        require(batch in 0..4095 && frame in 0..9999)
        return batch.toString().padStart(4,'0') + frame.toString().padStart(4,'0')
    }

    fun pattern(batch: Int, frame: Int): EdgeMarkPattern {
        val row=code(payload(batch,frame),10)
        return EdgeMarkPattern.fromCells(row.size,9,BooleanArray(row.size*9) { row[it % row.size] })
    }

    fun modules(digitCount: Int,quiet: Int)=quiet*2+11*(digitCount/2+2)+13

    // Long symbols are not constrained by the 128-column stencil file format.
    internal fun code(digits: String,quiet: Int): BooleanArray {
        val pairs=digits.chunked(2).map(String::toInt)
        val checksum = (105 + pairs.mapIndexed { index, pair -> (index + 1) * pair }.sum()) % 103
        val row=BooleanArray(modules(digits.length,quiet))
        var x=quiet
        for (value in listOf(105) + pairs + checksum + 106) {
            val symbol = if (value == 106) "2331112" else widths[value]
            for ((i, width) in symbol.withIndex()) repeat(width.digitToInt()) { row[x++] = i % 2 == 0 }
        }
        return row
    }
}

/** Factory lettering and code stay in 4–82%; the lower frame mark has its own 84–99% slot. */
class RegisteredFilmPlate(private val name: String, batch: Int, val frame: Int, val codeStyle: String,
    marker: String, leftward: Boolean, private val top: EdgeMarkPattern?, private val bottom: EdgeMarkPattern?,
    private val flipTop: Boolean, private val flipBottom: Boolean, seed: Int=0, composition: EdgeComposition?=null,
    labels: Map<String,String> = emptyMap(),pitchMm: Double=36.0,half: Int?=null) {
    val generatedCode = if(composition==null && bottom!=null) null else when(codeStyle) {
        "code128c" -> FilmEdgeCode.pattern(batch,frame)
        "blocks" -> tracks(batch,frame,seed)
        else -> null
    }
    val generatedSides = if (composition?.free != null) listOf("top" to composition.free.top, "bottom" to composition.free.bottom)
        .filter { (_, row) -> row.any { it.kind == "barcode" && it.placements(frame).isNotEmpty() } }.map { it.first }
        else if(generatedCode==null) emptyList() else if(composition==null) listOf("bottom")
        else listOf("top" to composition.top, "bottom" to composition.bottom).filter { (_,row) -> row.any { it.kind=="barcode" } }.map { it.first }
    private val free = composition?.free?.let { plate ->
        fun resolve(component: FreeEdgePlate.Component, owner: Int): SlotRaster = when (component.kind) {
            "field" -> SlotRaster.text(labels[component.option].orEmpty(),plate.font)
            "text" -> SlotRaster.text(component.option.ifBlank { name }, plate.font)
            "stencil" -> SlotRaster.pattern(EdgeMarkPattern.decode(component.option))
            "barcode" -> if(component.option=="code128c") {
                val bits=FilmEdgeCode.code(component.digits(batch,owner),component.quiet)
                SlotRaster(bits.size,1) { x,_->bits[x] }
            } else SlotRaster.pattern(when (component.option) {
                "legacy" -> FactoryLabelPattern.create("FF", batch).let { original ->
                    EdgeMarkPattern.fromCells(128, 9, BooleanArray(128 * 9) { i -> original.ink(92 + (i % 128) / 4, i / 128) })
                }
                "blocks" -> tracks(batch, owner, seed)
                else -> motifs(batch, owner, seed, component.option)
            })
            "direction" -> directionStencil(component.option, leftward)
            "number" -> {
                val number = if (component.option == "previous_A_arrow") (frame - 1).coerceAtLeast(0) else frame
                val digits = SlotRaster.text(number.toString() + if ('A' in component.option) "A" else "", plate.font)
                if ("arrow" !in component.option) digits else {
                    val arrow = directionStencil("arrow", leftward)
                    val h = maxOf(4, digits.h / 2)
                    SlotRaster(digits.w, digits.h + 1 + h) { x, y ->
                        if (y < digits.h) digits.ink(x, y)
                        else y > digits.h && arrow.ink(x * arrow.w / digits.w, (y - digits.h - 1) * arrow.h / h)
                    }
                }
            }
            else -> error("Unsupported mobile plate component")
        }
        FreeBand(plate.top,frame,flipTop,pitchMm,half,::resolve) to FreeBand(plate.bottom,frame,flipBottom,pitchMm,half,::resolve)
    }
    private val upperBand: ComposedBand?
    private val lowerBand: ComposedBand?
    private val number=frame.toString()
    private val frameMark: EdgeMarkPattern
    init {
        val symbol=when(marker) {
            "triangle" -> listOf("1000000","1110000","1111100","1111111","1111100","1110000","1000000")
            "outline_pentagon" -> listOf("1111000","1000100","1000010","1000001","1000010","1000100","1111000")
            "none" -> emptyList()
            else -> listOf("0001000","0000100","0000010","1111111","0000010","0000100","0001000")
        }
        fun band(slots: List<EdgeSlot>, stencil: EdgeMarkPattern?, flip: Boolean, font: String) =
            ComposedBand(slots,flip) { kind ->
                when(kind) {
                    "barcode" -> generatedCode?.let { SlotRaster.pattern(it) }
                    "direction" -> if(symbol.isEmpty()) null else SlotRaster(7,7) { x,y -> symbol[y][if(leftward) 6-x else x]=='1' }
                    "text" -> stencil?.let { SlotRaster.pattern(it) } ?: SlotRaster.text(name,font)
                    else -> SlotRaster.text(number,font)
                }
            }
        upperBand=composition?.let { band(it.top,top,flipTop,it.font) }
        lowerBand=composition?.let { band(it.bottom,bottom,flipBottom,it.font) }
        val digits=number.length*6-1
        val symbolWidth=if(symbol.isEmpty()) 0 else 9
        val width=digits+symbolWidth
        frameMark=EdgeMarkPattern.fromCells(width,7,BooleanArray(width*7) { i ->
            val x=i%width;val y=i/width;val nx=if(leftward) x-symbolWidth else x
            val sx=if(leftward) 6-x else x-digits-2
            (nx in 0 until digits && nx%6<5 && ExposureGlyphs.lit(number[nx/6],nx%6,y)) ||
                (symbol.isNotEmpty() && sx in 0..6 && symbol[y][sx]=='1')
        })
    }

    fun ink(x: Int,y: Int,isTop: Boolean,width: Int,height: Int): Boolean {
        if(y !in 0 until height || x !in 0 until width) return false
        free?.let { return (if (isTop) it.first else it.second).ink(x, y, width, height) }
        (if(isTop) upperBand else lowerBand)?.let { return it.ink(x,y,width,height) }
        val left=(width*.04).roundToInt()
        val right=(width*.82).roundToInt()
        if(x in left until right) {
            val pattern=if(isTop) top else bottom ?: generatedCode
            val flip=if(isTop) flipTop else flipBottom
            val columns=pattern?.width ?: (name.length*6-1)
            val rows=pattern?.height ?: 7
            val wanted=if(pattern!=null && pattern===generatedCode) (.64*width).roundToInt()
                else (height.toDouble()*columns/rows).roundToInt()
            val span=minOf(right-left,maxOf(1,wanted))
            val col=x-left
            if(col>=span) return false
            val gx=if(flip) columns-1-col*columns/span else col*columns/span
            val gy=if(flip) rows-1-y*rows/height else y*rows/height
            return pattern?.ink(gx,gy) ?: (gx%6<5 && ExposureGlyphs.lit(name[gx/6],gx%6,gy))
        }
        if(isTop) return false
        val end=(width*.99).roundToInt()
        val span=minOf(end-(width*.84).roundToInt(),maxOf(1,height*frameMark.width/frameMark.height))
        if(x !in end-span until end) return false
        return frameMark.ink((x-end+span)*frameMark.width/span,y*frameMark.height/height)
    }

    private fun tracks(batch: Int,frame: Int,seed: Int): EdgeMarkPattern {
        var state=0x9E3779B9.toInt()+seed*1664525+batch*1013904223+frame*69069
        val data=IntArray(24)
        for(i in data.indices) {
            state=1664525*state+1013904223
            val bit=(state ushr 16) and 1
            data[i]=if(i>=2 && data[i-1]==bit && data[i-2]==bit) 1-bit else bit
        }
        val cells=BooleanArray(128*12) { index ->
            val x=index%128;val k=(x-8)/2
            if(x !in 8 until 120) false
            else if(index/128<6) when(k) {
                in 0..3 -> "1101"[k]=='1'
                in 4..51 -> k%2==0
                else -> "1011"[k-52]=='1'
            } else when(k) {
                in 0..3 -> "1011"[k]=='1'
                in 4..51 -> data[(k-4)/2]==1
                else -> "1101"[k-52]=='1'
            }
        }
        return EdgeMarkPattern.fromCells(128,12,cells)
    }

    private fun motifs(batch: Int, frame: Int, seed: Int, style: String): EdgeMarkPattern {
        val palette = if (style == "staggered_blocks") listOf(
            listOf(0 to 1, 3 to 2, 7 to 1), listOf(0 to 2, 4 to 1, 7 to 2), listOf(0 to 1, 3 to 1, 6 to 2), listOf(0 to 2, 4 to 2, 8 to 1),
        ) else listOf(listOf(0 to 1, 3 to 3, 8 to 1), listOf(0 to 3, 5 to 1, 8 to 1), listOf(0 to 1, 3 to 1, 6 to 3), listOf(0 to 2, 4 to 3))
        var state = 0x9E3779B9.toInt() + seed * 1664525 + batch * 1013904223 + frame * 69069
        val row = BooleanArray(128)
        repeat(12) { column ->
            state = 1664525 * state + 1013904223
            for ((offset, width) in palette[(state ushr 16) % palette.size]) {
                val left = 4 + column * 10 + offset
                row.fill(true, left, left + width)
            }
        }
        return EdgeMarkPattern.fromCells(128, 12, BooleanArray(128 * 12) { row[it % 128] })
    }
}

private class FreeBand(components: List<FreeEdgePlate.Component>, frame: Int, private val flip: Boolean,
                       private val pitchMm: Double,private val half: Int?,
                       resolve: (FreeEdgePlate.Component, Int) -> SlotRaster) {
    private data class Stamp(val x: Int, val y: Int, val right: Int, val bottom: Int, val ink: SlotRaster)
    private data class Design(val part: FreeEdgePlate.Component,val left: Int,val mask: SlotRaster)
    private val designs=components.flatMap { part -> part.placements(frame).map { (left,owner) ->
        Design(part,left,resolve(part,owner))
    } }

    /** Repeat the unpadded motif at the requested pitch. Evaluate only one
     * horizontal line per track, not an expanded high-resolution plate. */
    private fun metric(part: FreeEdgePlate.Component,mask: SlotRaster,width: Int,span: Int): SlotRaster {
        val module=(part.printOptions!!.getValue("module_mm") as Number).toDouble()
        val step=width*module/pitchMm
        val start=(span-part.printedWidth(pitchMm)*width/1000)/2
        val tracks=if(part.option=="blocks") 2 else 1
        val bits=BooleanArray(span*tracks)
        for(x in 0 until span) {
            val pos=x+.5-start
            if(pos<0 || pos>=span-2*start) continue
            val unit=kotlin.math.floor(pos/step).toInt()
            val sx=when(part.option) {
                "blocks" -> 8+2*(unit%56)
                "code128c" -> unit%mask.w
                else -> 4+unit%120
            }
            bits[x]=mask.ink(sx,0)
            if(tracks==2) bits[x+span]=mask.ink(sx,6)
        }
        return SlotRaster(span,tracks) { x,y -> bits[y*span+x] }
    }
    private var sized = emptyList<Stamp>()
    private var lastWidth = 0
    private var lastHeight = 0

    fun ink(x: Int, y: Int, width: Int, height: Int): Boolean {
        if (width != lastWidth || height != lastHeight) {
            sized=designs.mapNotNull { (part,left,mask) ->
                val paired=part.kind=="field" && half!=null
                val origin=if(paired) (half!!*1000+left)*.5 else left.toDouble()
                val extent=if(paired) part.width*.5 else part.width.toDouble()
                val a=Math.rint(origin*width/1000).toInt()
                val b=Math.rint(part.y*height/1000.0).toInt()
                val c=if(part.printOptions==null) Math.rint((origin+extent)*width/1000).toInt()
                    else a+Math.rint(extent*width/1000).toInt()
                val d=Math.rint((part.y+part.height)*height/1000.0).toInt()
                if(c<=a || d<=b) return@mapNotNull null
                val pixels=if(part.printOptions?.containsKey("module_mm")==true) metric(part,mask,width,c-a)
                    else mask.fit(c-a,d-b)
                Stamp(a,b,c,d,pixels)
            }
            lastWidth = width
            lastHeight = height
        }
        for ((left, top, right, bottom, mask) in sized) {
            if (x !in left until right || y !in top until bottom) continue
            val gx = (x - left) * mask.w / (right - left)
            val gy = (y - top) * mask.h / (bottom - top)
            if (if (flip) mask.ink(mask.w - 1 - gx, mask.h - 1 - gy) else mask.ink(gx, gy)) return true
        }
        return false
    }
}

private fun directionStencil(style: String, leftward: Boolean): SlotRaster = SlotRaster(64, 64) { x, y ->
    val px = if (leftward) 63 - x else x
    val dy = kotlin.math.abs(y - 32)
    fun chevron(tip: Int, length: Int) = dy <= length && kotlin.math.abs(px + dy - tip) <= 2
    when (style) {
        "arrow", "double_arrow" -> (px in 7..54 && dy <= 2) || chevron(55, 21) || (style == "double_arrow" && chevron(38, 21))
        "chevron" -> chevron(27, 22) || chevron(51, 22)
        "triangle" -> px >= 10 && dy <= 24 && px <= 55 - dy * 45 / 24
        "outline_triangle" -> dy <= 24 && ((px in 8..12) || kotlin.math.abs(px - (55 - dy * 45 / 24)) <= 2)
        else -> (px in 4..8 && dy <= 20) || (px in 6..34 && dy in 18..22) || chevron(57, 20)
    }
}
