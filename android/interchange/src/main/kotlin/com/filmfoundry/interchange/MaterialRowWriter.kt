package com.filmfoundry.interchange

import java.io.*
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.CompletableFuture
import java.util.concurrent.CompletionException
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.zip.CRC32
import java.util.zip.CheckedOutputStream
import java.util.zip.Deflater
import java.util.zip.DeflaterOutputStream

/**
 * Chemistry emits all fields for a band together. NPZ needs all rows of one field
 * together. Compress each NPY exactly once, then concatenate the raw DEFLATE
 * streams into a conventional single-disk ZIP32. No uncompressed sheet on disk.
 */
class MaterialRowWriter(private val root: File,private val width: Int,private val height: Int,
                        private val checkCancel: ()->Unit={}) : Closeable {
    private val fields=linkedMapOf<String,Member>()
    private val scratch=ByteBuffer.allocate(65536).order(ByteOrder.LITTLE_ENDIAN)
    private var manifest: NpyValue.UnicodeScalar?=null
    private var rows=0
    private var closed=false
    private var compressor: ExecutorService?=null
    private var pending: CompletableFuture<Void>?=null

    /** The worker sees only reusable NPY bytes. It cannot retain a band's
     * product group or call the producer's cancellation/progress callbacks. */
    fun overlapCompression() {
        check(!closed && compressor==null && rows==0)
        compressor=Executors.newSingleThreadExecutor { task -> Thread(task,"Sheet-NPZ") }
    }

    private fun drain() {
        val work=pending ?: return
        try {
            work.join()
        } catch(error: CompletionException) {
            throw error.cause ?: error
        } finally { pending=null }
    }

    init {
        require(width in 1..4096 && height in 1..4096)
        require(root.isDirectory || root.mkdirs() || root.isDirectory)
    }

    private inner class Member(key: String,val shape: IntArray,val bits: Int) : Closeable {
        val name="$key.npy".toByteArray(Charsets.US_ASCII)
        private val parts=CompressedSheetParts(root)
        private val codec=Deflater(Deflater.BEST_SPEED,true)
        private val crc=CRC32()
        val stream=try {
            CheckedOutputStream(DeflaterOutputStream(parts,codec,32768),crc)
        } catch(e: Throwable) { codec.end();parts.discard();throw e }
        private var staging: ByteArrayOutputStream?=null

        fun encode(value: NpyValue.Float32) {
            if(compressor==null) {
                NpyCodec.writeFloats(value,stream,scratch)
                return
            }
            val bytes=staging ?: ByteArrayOutputStream(value.array.values.size*(bits/8)).also { staging=it }
            bytes.reset()
            NpyCodec.writeFloats(value,bytes,scratch)
        }

        fun compress()=checkNotNull(staging).writeTo(stream)
        fun releaseBuffer() { staging=null }

        var offset=0L
        var compressed=0L
        var raw=0L
        var done=false
        fun seal() {
            if(done) return
            done=true
            try {
                stream.close()
                compressed=codec.bytesWritten
                raw=codec.bytesRead
                require(compressed in 1..LIMIT && raw in 1..NpyCodec.MAX_BYTES)
            } finally { codec.end() }
        }
        fun header(directory: Boolean): ByteArray {
            val buf=ByteBuffer.allocate((if(directory)46 else 30)+name.size).order(ByteOrder.LITTLE_ENDIAN)
            if(directory) buf.putInt(0x02014b50).putShort(20) else buf.putInt(0x04034b50)
            // version, flags, DEFLATE, DOS midnight on 1980-01-01, CRC, sizes, name, no extras
            buf.putShort(20).putShort(0).putShort(8).putShort(0).putShort(33)
            buf.putInt(crc.value.toInt()).putInt(compressed.toInt()).putInt(raw.toInt())
            buf.putShort(name.size.toShort()).putShort(0)
            if(directory) buf.putShort(0).putShort(0).putShort(0).putInt(0).putInt(offset.toInt())
            return buf.put(name).array()
        }
        fun emit(out: OutputStream) = parts.emit(out,compressed,scratch.array(),checkCancel)
        override fun close() {
            // Nothing needs to be finalised on an aborted archive. In particular,
            // do not ask the codec to write more bytes after a disk error.
            try { if(!done) { codec.end();done=true } }
            finally { parts.discard() }
        }
    }

    fun append(start: Int,products: MaterialProducts) {
        check(!closed)
        drain()
        checkCancel()
        check(start==rows)
        val count=products.bodies.first().height
        require(count in 1..height-rows && products.bodies.all { it.width==width && it.height==count })
        val description=MaterialProductArchive.describe(products,MaterialStoragePrecision.Policy.AUTO) { key,value ->
            checkCancel()
            val shape=value.array.shape.copyOf().also { it[0]=height }
            val member=if(rows==0) {
                require(fields.size<128 && key !in fields)
                val first=Member(key,shape,value.storageBits)
                fields[key]=first
                first.stream.write(NpyCodec.floatHeader(shape,value.storageBits))
                first
            } else fields.getValue(key)
            require(member.shape.contentEquals(shape) && member.bits==value.storageBits)
            member.encode(value)
        }
        if(rows==0) manifest=description else require(manifest==description) { "Sheet metadata changed between bands" }
        rows+=count
        val executor=compressor
        if(executor!=null) pending=CompletableFuture.runAsync(::compressBand,executor)
    }

    // Do not capture append's products in this task. drain() fences both reuse and finalisation.
    private fun compressBand() {
        for(member in fields.values) member.compress()
    }

    fun finish(out: OutputStream) {
        drain()
        checkCancel()
        check(!closed && rows==height && "manifest" !in fields)
        // No producer or compression task can access staging after this fence.
        for(member in fields.values) member.releaseBuffer()
        val last=Member("manifest",intArrayOf(),0)
        fields["manifest"]=last
        NpyCodec.write(checkNotNull(manifest),last.stream)
        var position=0L
        for(member in fields.values) {
            checkCancel()
            member.seal()
            member.offset=position
            val head=member.header(false)
            position+=head.size+member.compressed
            require(position<=LIMIT)
            out.write(head)
            member.emit(out)
        }
        val directory=position
        for(member in fields.values) {
            val head=member.header(true)
            out.write(head)
            position+=head.size
        }
        require(position+22<=LIMIT)
        val count=fields.size.toShort()
        out.write(ByteBuffer.allocate(22).order(ByteOrder.LITTLE_ENDIAN)
            .putInt(0x06054b50).putInt(0).putShort(count).putShort(count)
            .putInt((position-directory).toInt()).putInt(directory.toInt()).putShort(0).array())
        close()
    }

    override fun close() {
        if(!closed) {
            closed=true
            // A cancellation can arrive while the previous band is being compressed.
            // Wait before closing any member, even when the caller was interrupted.
            try { drain() } finally {
                compressor?.shutdown()
                compressor=null
                fields.values.forEach { it.close() }
                fields.clear()
            }
        }
    }

    private companion object { const val LIMIT=0xfffffffeL }
}

/** Split the output of ONE continuous DEFLATE stream, never the NPY member.
 * During final assembly only one part needs to coexist with its copy. */
internal class CompressedSheetParts(private val root: File,private val limit: Int=2*1024*1024): OutputStream() {
    private val files=ArrayList<File>()
    private var current: OutputStream?=null
    private var remaining=0
    private var closed=false

    init { require(limit>0) }

    override fun write(b: Int)=write(byteArrayOf(b.toByte()),0,1)

    override fun write(b: ByteArray,off: Int,len: Int) {
        check(!closed)
        require(off>=0 && len>=0 && off<=b.size-len)
        var at=off
        while(at<off+len) {
            if(remaining==0) {
                current?.close()
                val file=File.createTempFile("ff-sheet-", ".part",root)
                files.add(file)
                current=file.outputStream()
                remaining=limit
            }
            val n=minOf(remaining,off+len-at)
            checkNotNull(current).write(b,at,n)
            at+=n
            remaining-=n
        }
    }

    override fun close() {
        closed=true
        current?.close()
        current=null
    }

    fun emit(out: OutputStream,expected: Long,scratch: ByteArray,checkCancel: ()->Unit) {
        check(closed && scratch.isNotEmpty())
        var total=0L
        for(file in files) {
            file.inputStream().use { input ->
                while(true) {
                    checkCancel()
                    val n=input.read(scratch)
                    if(n<0) break
                    out.write(scratch,0,n)
                    total+=n
                }
            }
            if(!file.delete() && file.exists()) throw IOException("Cannot release temporary sheet part")
        }
        files.clear()
        if(total!=expected) throw EOFException("Incomplete compressed field")
    }

    fun discard() {
        runCatching { close() }
        files.forEach { it.delete() }
        files.clear()
    }
}
