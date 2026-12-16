package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.*
import java.io.File
import java.io.RandomAccessFile
import java.nio.ByteBuffer
import java.nio.ByteOrder

/** File scratch and output ownership belong to the application layer, never to the numerical core. */
object RowObservationSession {
    interface Output {
        fun begin(width: Int,height: Int)
        fun rows(start: Int,count: Int,rgb: FloatArray)
    }
    interface FilmStripOutput : Output {
        fun filmGate(width: Int, height: Int) = Unit
        fun filmRebate(vertical: Boolean, gate: IntRange)
    }
    fun scan(io: RowMediumIo,path: String,recipe: Map<String,Any?>,output: Output,control: WorkflowControl=WorkflowControl(),
        memoryBudgetBytes: Long?=null,outputBytesPerPixel: Int=4,transmissionCompute: DensityTransmissionCompute?=null,handoff: RowMediumHandoff?=null): Map<String,Any?> {
        val frozen=MovieMasterCodec.snapshot(recipe)
        val mode=frozen["observe_mode"]?.toString() ?: "scanner"
        require(mode in listOf("scanner","viewer_projection","viewer_light_table")) { "Unsupported row observation mode" }
        control.checkCancel()
        val retained=handoff?.let { control.measured("scan","archive_handoff") { it.take(io,path) } }
        val relief=PhoneScanModels.relief(frozen)
        val spool=retained ?: control.measured("scan","archive_read") { io.read(path) {
            if(relief) RowArchiveSpool.readOptical(it,io.scratchRoot,control::checkCancel)
            else RowArchiveSpool.readForStaticScan(it,io.scratchRoot,control::checkCancel)
        } }
        if(retained!=null) control.measured("scan","handoff_hit") { }
        return spool.use { source ->
            val scanner=frozen["scanner"] as? Map<*,*>
            val grid=PhoneObservationGrid.resolve(source.width,source.height,scanner?.get("scan_grid_long_edge") ?: frozen["scan_grid_long_edge"])
            val width=grid.width;val height=grid.height;val pixels=Math.multiplyExact(width,height)
            require(outputBytesPerPixel>=0)
            val step=maxOf(1,16384/width);val math=PhoneRowObservation(frozen,transmissionCompute)
            val needed=pixels.toLong()*outputBytesPerPixel+16L*1024*1024+maxOf(width,source.width)*19L*4*4+
                math.extraBytes(width,height,step)
            if(memoryBudgetBytes!=null && needed>memoryBudgetBytes) throw WorkflowException("invalid_request","Output ${width}×${height} needs about ${needed/1048576} MiB; original film retained")
            require(io.scratchRoot.usableSpace>=(if(math.requiresNormalization) pixels.toLong()*12 else 0)+16L*1024*1024) { "Insufficient scan scratch storage" }
            // Stray-light lookahead can fetch several blocks during one linear
            // pass. Account for those reads separately from numerical work.
            var readNanos=0L
            val reads=control.onTiming?.let { report -> control.copy(onTiming={ command,section,time ->
                readNanos+=time
                report(command,section,time)
            }) } ?: control
            val compute=control.onTiming?.let { report -> control.copy(onTiming={ command,section,time ->
                report(command,section,(time-readNanos).coerceAtLeast(0L))
            }) } ?: control
            fun readBlock(start: Int,count: Int): OpticalMaster = reads.measured("scan","optical_read") {
                if(width==source.width && height==source.height) {
                    val block=source.opticalRows(start,count, includeGeometry = relief)
                    // The old identity box sampler adds to +0 then divides by one.
                    // Preserve its signed-zero behavior without resampling every field.
                    for(field in listOfNotNull(block.opticalDensityRgb,block.spectralComponentAmounts,block.spectralPostProcessDensityRgb,
                        block.spectralArea?.coverage,block.spectralArea?.coveredDensityRgb)) {
                        val values=field.values
                        for(i in values.indices) if(values[i]==0f) values[i]=0f
                    }
                    OpticalMaster(block.opticalDensityRgb,block.metadata,block.clearBaseOpticalDensityRgb,block.spectralComponentAmounts,block.spectralPostProcessDensityRgb,block.emulsionGeometry, spectralArea = block.spectralArea)
                } else PhoneRowObservation.sampleRows(source.width,source.height,width,height,start,count) { y ->
                    control.checkCancel();val row=source.opticalRows(y,1, includeGeometry = relief)
                    OpticalMaster(row.opticalDensityRgb,row.metadata,row.clearBaseOpticalDensityRgb,row.spectralComponentAmounts,row.spectralPostProcessDensityRgb,row.emulsionGeometry, spectralArea = row.spectralArea)
                }
            }
            val masterMetadata = source.opticalRows(0,1, includeGeometry = false).metadata
            val apertures by lazy {
                if (mode == "viewer_light_table") null else ScanPerforations.from(masterMetadata,width,height) { y ->
                    readBlock(y,1).opticalDensityRgb.values
                }
            }
            val opticalHoles=PhoneScanModels.resolvesApertures(frozen)
            val readLinear=math.stream(width,height,step,if(opticalHoles) apertures else null) { start,count ->
                control.checkCancel()
                readBlock(start,count)
            }
            fun linearBlock(start: Int): ScanObservation {
                readNanos=0L
                return compute.measured("scan","linear_compute") { readLinear(start) }
            }
            val rebate = masterMetadata[FilmRebateGeometry.KEY] as? Map<*,*>
            if (output is FilmStripOutput) {
                if (rebate?.get("model") == FilmRebateGeometry.MODEL) {
                    val vertical = rebate["transport_axis"] == "vertical"
                    val gate = FilmRebateGeometry.gateRows(masterMetadata, if (vertical) width else height, columns = vertical)
                    output.filmRebate(vertical, gate)
                    output.filmGate(
                        FilmRebateGeometry.gateRows(masterMetadata, source.width, columns = true).count(),
                        FilmRebateGeometry.gateRows(masterMetadata, source.height).count(),
                    )
                } else output.filmGate(source.width, source.height)
            }
            val lamp by lazy { ScanPerforations.lamp(frozen) }
            fun emit(start: Int, count: Int, rgb: FloatArray, metadata: Map<String,Any?>) {
                if (!opticalHoles && metadata["invert_transmission"] == false) apertures?.show(rgb,start,count,lamp)
                output.rows(start,count,rgb)
            }
            if(!math.requiresNormalization) {
                // Viewers and scans without normalization can stream without RGB disk scratch.
                output.begin(width,height)
                var metadata: Map<String,Any?> = emptyMap()
                var plan: ScanOutputPlan?=null
                for(start in 0 until height step step) {
                    control.checkCancel();val count=minOf(step,height-start)
                    val linear=linearBlock(start);metadata=linear.metadata
                    if(plan==null) plan=math.outputPlan(pixels) { error("No normalization should read scratch rows") }
                    control.measured("scan","tone_encode") { math.output(linear.outputRgb.values,plan!!) }
                    control.measured("scan","image_rows") { emit(start,count,linear.outputRgb.values,metadata) }
                }
                control.checkCancel()
                return@use metadata+if(width==source.width && height==source.height) emptyMap() else mapOf("observation_grid" to mapOf(
                    "model" to "scan_grid_v1","sampler" to if(source.width%width==0 && source.height%height==0) "box_average_v1" else "bilinear_v1",
                    "source_width" to source.width,"source_height" to source.height,"width" to width,"height" to height))
            }
            val lease=OwnedScratch.create(io.scratchRoot)
            val file=try { File.createTempFile("film-scan-",".f32",lease.directory) } catch(error: Throwable) { lease.close();throw error }
            try { RandomAccessFile(file,"rw").use { raw ->
                val bytes=ByteArray(maxOf(width,16384)*3*4);val buffer=ByteBuffer.wrap(bytes).order(ByteOrder.LITTLE_ENDIAN)
                val floats=buffer.asFloatBuffer()
                var metadata: Map<String,Any?> = emptyMap()
                val imageRows=FilmRebateGeometry.gateRows(masterMetadata,height)
                val cols=FilmRebateGeometry.gateRows(masterMetadata,width,columns=true)
                val measurement=math.outputMeasurement(cols.count()*imageRows.count())
                fun spans(start: Int,count: Int,consume: (Int,Int)->Unit) {
                    val a=maxOf(start,imageRows.first);val b=minOf(start+count,imageRows.last+1)
                    if(a>=b) return
                    if(cols.count()==width) consume((a-start)*width,(b-a)*width)
                    else for(y in a until b) consume((y-start)*width+cols.first,cols.count())
                }
                for(start in 0 until height step step) {
                    control.checkCancel();val count=minOf(step,height-start)
                    val linear=linearBlock(start);metadata=linear.metadata
                    control.measured("scan","normalization_collect") { spans(start,count) { offset,n -> measurement.collect(linear.outputRgb.values,offset,n) } }
                    floats.clear();floats.put(linear.outputRgb.values)
                    raw.write(bytes,0,linear.outputRgb.values.size*4)
                }
                fun eachBlock(consume: (Int,Int,FloatArray)->Unit) {
                    raw.seek(0)
                    for(start in 0 until height step step) {
                        control.checkCancel();val count=minOf(step,height-start);val n=width*count*3
                        raw.readFully(bytes,0,n*4);floats.clear();val values=FloatArray(n);floats.get(values);consume(start,count,values)
                    }
                }
                val outputPlan=control.measured("scan","normalization") { measurement.finish { consume -> eachBlock { start,count,values ->
                    spans(start,count) { offset,n -> consume(if(offset==0 && n*3==values.size) values else values.copyOfRange(offset*3,(offset+n)*3)) }
                } } }
                control.checkCancel();output.begin(width,height)
                control.measured("scan","encode_output") { eachBlock { start,count,values -> control.measured("scan","tone_encode") { math.output(values,outputPlan) };control.measured("scan","image_rows") { emit(start,count,values,metadata) } } }
                control.checkCancel()
                metadata+if(width==source.width && height==source.height) emptyMap() else mapOf("observation_grid" to mapOf(
                    "model" to "scan_grid_v1","sampler" to if(source.width%width==0 && source.height%height==0) "box_average_v1" else "bilinear_v1",
                    "source_width" to source.width,"source_height" to source.height,"width" to width,"height" to height))
            } } finally { lease.close() }
        }
    }
}
