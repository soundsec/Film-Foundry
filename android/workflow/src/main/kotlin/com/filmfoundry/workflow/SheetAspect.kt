package com.filmfoundry.workflow

/** Sheet aperture on upright sensor coordinates. Long and short sides rotate together. */
enum class SheetAspect(val id: String,private val longSide: Int,private val shortSide: Int) {
    FOUR_THREE("4:3",4,3),THREE_TWO("3:2",3,2),SQUARE("1:1",1,1),
    FIVE_FOUR("5:4",5,4),WIDE("16:9",16,9),ORIGINAL("original",0,0);

    data class Window(val left: Int,val top: Int,val width: Int,val height: Int)
    fun crop(width: Int,height: Int): Window {
        require(width>0 && height>0)
        if(this==ORIGINAL) return Window(0,0,width,height)
        val x=if(width>=height) longSide else shortSide
        val y=if(width>=height) shortSide else longSide
        val scale=minOf(width/x,height/y)
        if(scale==0) return Window(0,0,width,height)
        val w=scale*x;val h=scale*y
        return Window((width-w)/2,(height-h)/2,w,h)
    }

    companion object {
        const val KEY="sheet_aspect"
        // Old queue items and packs were exposed with the complete sensor area.
        fun stored(value: Any?)=entries.firstOrNull { it.id==value } ?: ORIGINAL
    }
}
