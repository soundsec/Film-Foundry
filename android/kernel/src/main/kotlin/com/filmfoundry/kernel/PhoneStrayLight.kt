package com.filmfoundry.kernel

/** Separable box with replicated boundaries on the observation grid. Each source
 * row is sampled once. Uniform RGB illumination commutes with this linear mix.
 * The vertical sum crosses output block boundaries without repeating an edge. */
internal class PhoneStrayLight(private val width: Int,private val height: Int,sensor: PhoneSensorReadout) {
    private val radius=sensor.radius
    private val mix=sensor.spill
    private val side=2*radius+1
    private val area=(side*side).toDouble()
    private val stride=width*3
    private val columns=DoubleArray(stride)
    private val history=Array(minOf(radius+1,height)) { FloatArray(stride) }
    private var row=0

    /** future receives the absolute start row of a not-yet-consumed block. */
    fun apply(values: FloatArray,step: Int=height,future: (Int)->FloatArray={error("Missing scanner rows")}) {
        val first=row
        val stop=first+values.size/stride
        require(first%step==0 && stop==minOf(first+step,height))
        fun add(y: Int,weight: Int=1) {
            val start=y/step*step
            val input=if(start==first) values else future(start)
            val offset=(y-start)*stride
            for(i in columns.indices) columns[i]+=input[offset+i].toDouble()*weight
        }
        while(row<stop) {
            if(row==0) {
                add(0,radius+1)
                for(y in 1..minOf(height-1,radius)) add(y)
                if(radius>=height) add(height-1,radius-height+1)
            } else {
                val leaving=history[maxOf(0,row-radius-1)%history.size]
                for(i in columns.indices) columns[i]-=leaving[i].toDouble()
                add(minOf(height-1,row+radius))
            }
            val offset=(row-first)*stride
            val original=history[row%history.size]
            values.copyInto(original,0,offset,offset+stride)
            for(c in 0..2) {
                var sum=columns[c]*(radius+1)
                for(x in 1..minOf(width-1,radius)) sum+=columns[x*3+c]
                if(radius>=width) sum+=columns[stride-3+c]*(radius-width+1)
                for(x in 0 until width) {
                    val i=x*3+c
                    val local=original[i]
                    values[offset+i]=local+mix*((sum/area).toFloat()-local)
                    sum+=columns[minOf(width-1,x+radius+1)*3+c]-columns[maxOf(0,x-radius)*3+c]
                }
            }
            row++
        }
    }
}
