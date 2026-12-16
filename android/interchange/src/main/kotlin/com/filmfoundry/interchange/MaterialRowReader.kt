package com.filmfoundry.interchange

import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.zip.*

/** Local phone archives are seekable. Open only the selected body's planes.
 * A proof samples the same pixel centres as the moving plate observer.
 * All final rows are read in order once, with the full set of numeric fields.
 */
object MaterialRowReader {
    private class Field(zip: ZipFile,key: String,width: Int,height: Int) {
        private val entry=requireNotNull(zip.getEntry("$key.npy"))
        private val input=CheckedInputStream(zip.getInputStream(entry),CRC32())
        private val header=NpyCodec.readHeader(input,entry.size)
        val shape=header.shape
        val channels=if(shape.size==3) shape[2] else 1
        val stride=width*channels
        private val half=header.descriptor=="<f2"
        init {
            require(half || header.descriptor=="<f4")
            require(shape.size in 2..3 && shape[0]==height && shape[1]==width && channels in 1..3)
            require(entry.size==header.headerBytes+height.toLong()*stride*(if(half)2 else 4))
        }
        fun read(scratch: ByteBuffer,values: FloatArray,count: Int) {
            val bytes=if(half) 2 else 4
            val floats=scratch.asFloatBuffer()
            var at=0
            while(at<count) {
                val n=minOf(count-at,scratch.capacity()/bytes)
                NpyCodec.readFully(input,scratch.array(),n*bytes)
                if(half) {
                    for(i in 0 until n) values[at+i]=NpyCodec.halfToFloat(scratch.getShort(i*2).toInt() and 65535)
                } else {
                    floats.clear()
                    floats.get(values,at,n)
                }
                at+=n
            }
        }
        /** Read through the complete ZIP member for CRC validation, decoding
         * only the requested samples. A pixel may straddle two input chunks. */
        fun sample(scratch: ByteBuffer,columns: IntArray,rows: IntArray,check: ()->Unit): FloatNd {
            val values=FloatArray(columns.size*rows.size*channels)
            val bytes=if(half) 2 else 4
            val total=shape[0]*stride
            var start=0
            var end=0
            fun load() {
                check()
                start=end
                end+=minOf(total-end,scratch.capacity()/bytes)
                NpyCodec.readFully(input,scratch.array(),(end-start)*bytes)
            }
            var dest=0
            for(row in rows) for(x in columns) {
                val first=row*stride+x*channels
                for(k in 0 until channels) {
                    val index=first+k
                    while(index>=end) load()
                    val offset=(index-start)*bytes
                    values[dest++]=if(half) NpyCodec.halfToFloat(scratch.getShort(offset).toInt() and 65535)
                        else scratch.getFloat(offset)
                }
            }
            while(end<total) load()
            finish()
            return FloatNd(shape.copyOf().also { it[0]=rows.size;it[1]=columns.size },values)
        }

        fun finish() {
            require(input.read()==-1 && input.checksum.value==entry.crc) { "Incomplete material field" }
            input.close()
        }
    }

    fun sample(file: File,width: Int,height: Int,role: String,edge: Int,check: ()->Unit={}): MaterialProducts {
        require(edge in 1..768)
        var result: MaterialProducts?=null
        read(file,width,height,role,edge,check) { _,products -> result=products }
        return checkNotNull(result)
    }

    fun read(file: File,width: Int,height: Int,role: String,sampleEdge: Int?=null,check: ()->Unit={},
             consume: (Int,MaterialProducts)->Unit) {
        require(width in 1..4096 && height in 1..4096)
        require(sampleEdge==null || sampleEdge in 1..768)
        ZipFile(file).use { zip ->
            require(zip.size() in 2..129)
            val keys=zip.entries().asSequence().map { it.name }.toSet()
            require(keys.size==zip.size())
            val info=requireNotNull(zip.getEntry("manifest.npy"))
            require(info.size in 1..262144)
            val manifest=CheckedInputStream(zip.getInputStream(info),CRC32()).use { stream ->
                val value=NpyCodec.read(stream,info.size) as NpyValue.UnicodeScalar
                require(stream.read()==-1 && stream.checksum.value==info.crc)
                RecipeJson.objectMap(value.text)
            }
            require(manifest["kind"]=="products" && (manifest["version"] as Number).toInt()==1)
            val group=manifest["group_id"] as String
            val bodies=(manifest["bodies"] as List<*>).map { it as Map<*,*> }
            require(bodies.size in 1..16 && bodies.all { it["group_id"]==group })
            val declared=mutableSetOf("manifest.npy")
            for(body in bodies) for(key in (body["fields"] as Map<*,*>).values)
                require(key is String && declared.add("$key.npy"))
            require(declared==keys)
            val b=bodies.single { it["role"]==role }
            val fields=(b["fields"] as Map<*,*>).entries.associate { (name,key) ->
                (name as String) to Field(zip,key as String,width,height)
            }
            val scratch=ByteBuffer.allocate(65536).order(ByteOrder.LITTLE_ENDIAN)
            fun emit(start: Int,planes: Map<String,FloatNd>) {
                val body=MaterialBody.decoded(b,group,planes)
                consume(start,MaterialProducts(group,listOf(body),manifest["provenance_json"] as String))
            }
            val block=bandRows(width)
            if(sampleEdge==null) {
                for(y in 0 until height step block) {
                    check()
                    val rows=minOf(block,height-y)
                    val planes=fields.mapValues { (_,field) ->
                        val values=FloatArray(field.stride*rows)
                        field.read(scratch,values,values.size)
                        FloatNd(field.shape.copyOf().also { it[0]=rows },values)
                    }
                    emit(y,planes)
                }
                fields.values.forEach { it.finish() }
            } else {
                val scale=minOf(1.0,sampleEdge.toDouble()/maxOf(width,height))
                val w=maxOf(1,Math.round(width*scale).toInt())
                val h=maxOf(1,Math.round(height*scale).toInt())
                fun centre(i: Int,size: Int,n: Int)=((2*i+1)*size)/(2*n)
                val columns=IntArray(w) { centre(it,width,w) }
                val rows=IntArray(h) { centre(it,height,h) }
                val planes=fields.mapValues { (_,field) -> field.sample(scratch,columns,rows,check) }
                emit(0,planes)
            }
        }
    }

    /** Re-open only the density field of an already validated local optical master. */
    fun withDensity(file: File,width: Int,height: Int,use: ((Int,Int)->FloatArray)->Unit) {
        require(width>0 && height>0 && width.toLong()*height<=Int.MAX_VALUE/3)
        ZipFile(file).use { zip ->
            val field=Field(zip,DataKernel.OPTICAL_DENSITY_KEY,width,height)
            require(field.channels==3)
            val scratch=ByteBuffer.allocate(65536).order(ByteOrder.LITTLE_ENDIAN)
            var y=0
            use { start,count ->
                require(start==y && count in 1..height-start)
                val values=FloatArray(count*field.stride)
                field.read(scratch,values,values.size)
                require(values.all { it.isFinite() })
                y+=count
                values
            }
            require(y==height)
            field.finish()
        }
    }

    // Includes the source planes, transient chemistry and one compressed-field staging band.
    // A 3072-pixel print works in eight-row bands, regardless of the number of prior exposures.
    fun bandRows(width: Int)=maxOf(1,24576/width)
}
