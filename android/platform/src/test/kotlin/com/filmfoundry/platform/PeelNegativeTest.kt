package com.filmfoundry.platform

import com.filmfoundry.workflow.*
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test
import org.junit.jupiter.api.io.TempDir
import java.io.File
import javax.imageio.ImageIO

class PeelNegativeTest {
    @Test fun independentPhotosAndPairedMasters(@TempDir root: File) {
        val storage=object: StorageAdapter by MemoryStorageAdapter() {
            private val files=PrivateMediumFiles(root)
            var failIndex=false
            override fun rowScratchRoot()=root
            override fun readPrivate(relative: String)=files.read(relative) { it.readBytes() }
            override fun writePrivate(relative: String,bytes: ByteArray)=files.write(relative) { it.write(bytes) }
            override fun writePrivate(relative: String,writer: (java.io.OutputStream)->Unit)=files.write(relative,writer)
            override fun writePrivate(relative: String,beforeCommit: ()->Unit,writer: (java.io.OutputStream)->Unit)=
                files.write(relative,{
                    if(failIndex && relative=="phone_scan_index.json") throw java.io.IOException("interrupted")
                    beforeCommit()
                },writer)
            override fun existsPrivate(relative: String)=files.resolve(relative).isFile
            override fun privateVersion(relative: String)=files.resolve(relative).takeIf { it.isFile }?.let {
                RowMediumVersion(it.path,it.length(),it.lastModified())
            }
        }
        val store=PrivateScanStore(storage)
        val removal=PrivateResourceRemoval(root,store::ownsPath)
        val size=SheetSize(24,16)
        val rows=SheetRows { _,_,emit -> emit(0,StillPixels(24,16,FloatArray(24*16*3){.2f})) }
        val original=store.savePrint(SheetPrint.initial(size,"peel-silver",4,false,rows))
        val pair=store.listNewest().single()
        val photo=storage.readPrivate(pair.imagePath)
        val silver=store.saveNegativeScan(pair,.25,true)
        fun print(role: String)=store.savePrint(store.source(pair,role,{}).print("paper",0.0,9))
        val a=print("silver_negative")
        val b=print("receiver")
        storage.failIndex=true
        assertThrows(java.io.IOException::class.java) { store.removeLayer(pair,false,removal) }
        assertArrayEquals(photo,storage.readPrivate(pair.imagePath))
        assertFalse(removal.needsRecovery)
        storage.failIndex=false
        assertTrue(store.removeLayer(pair,false,removal))
        assertFalse(storage.existsPrivate(original.imagePath))
        val fresh=PrivateScanStore(storage)
        val shelf=MaterialShelf(fresh.sheetCatalog())
        val parent=shelf.byId.getValue(pair.id)
        assertTrue(parent.materialOnly && parent.hasRecoveredNegative)
        assertEquals(parent,shelf.covers(shelf.masters).single())
        assertEquals(a.id,shelf.prints(pair.id,"silver_negative").single().id)
        assertEquals(b.id,shelf.prints(pair.id,"receiver").single().id)
        assertTrue(shelf.siblings(a).isEmpty())
        assertEquals(silver.id,shelf.scans(pair.id).single().id)
        assertEquals(3,fresh.count())
        assertEquals(size.width,fresh.materialProof(parent,"receiver",{}).width)
        assertEquals(size.width,fresh.materialProof(parent,"silver_negative",{}).width)
        val extra=fresh.saveNegativeScan(parent,0.0,false)
        assertTrue(fresh.sheetCatalog().any { it.materialOnly && it.id==parent.id })
        assertTrue(fresh.removeLayer(fresh.matching().single { it.id==extra.id },false,removal))
        assertTrue(storage.existsPrivate(parent.materialPath))
        val restored=fresh.restorePhoto(parent)
        assertArrayEquals(photo,storage.readPrivate(restored.imagePath))
        assertTrue(fresh.removeLayer(restored,true,PrivateResourceRemoval(root,fresh::ownsPath)))
        assertFalse(storage.existsPrivate(pair.materialPath))
        assertTrue(storage.existsPrivate(pair.imagePath))
        assertTrue(fresh.matching().single { it.id==original.id }.sheetImageOnly)
        assertTrue(storage.existsPrivate(silver.imagePath))
        val survivors=MaterialShelf(fresh.sheetCatalog())
        assertEquals(2,survivors.family(a).size)
        assertTrue(fresh.removeLayer(survivors.byId.getValue(a.id),false,removal))
        val only=fresh.sheetCatalog().single { it.id==a.id }
        assertTrue(fresh.removeLayer(only,true,removal))
        assertFalse(storage.existsPrivate(a.materialPath))
        assertTrue(storage.existsPrivate(b.materialPath))
    }

    @Test fun recoveredScanAndRelayUseSameDonor(@TempDir root: File) {
        val memory=MemoryStorageAdapter()
        val storage=object: StorageAdapter by memory {
            override fun rowScratchRoot()=root
            override fun privateVersion(relative: String): RowMediumVersion? {
                if(!memory.existsPrivate(relative)) return null
                val file=File(root,relative)
                file.parentFile.mkdirs()
                file.writeBytes(memory.readPrivate(relative))
                return RowMediumVersion(file.path,file.length(),file.lastModified())
            }
        }
        val gallery=PrivateScanStore(storage)
        val size=SheetSize(24,16)
        val pixels=StillPixels(24,16,FloatArray(24*16*3){ (it/3%24)/24f })
        val rows=SheetRows { _,_,emit -> emit(0,pixels) }
        fun print(stock: String,keep: Boolean=true)=gallery.savePrint(
            SheetPrint.initial(size,stock,4,false,rows),keepMaster=keep)
        val pair=print("peel-silver")
        val original=memory.readPrivate(pair.materialPath)
        assertTrue(pair.hasRecoveredNegative)
        assertFalse(print("peel").hasRecoveredNegative)
        assertFalse(print("peel-dense_silver_pair",false).hasRecoveredNegative)
        val donor=gallery.recovered(pair)
        val negative=donor.proof(0.0,false)
        val positive=donor.proof(0.0,true)
        val min=negative.values.indices.minBy { negative.values[it] }
        val max=negative.values.indices.maxBy { negative.values[it] }
        assertTrue(positive.values[min]>positive.values[max])
        val scan=gallery.saveNegativeScan(pair,.25,true)
        val restored=PrivateScanStore(storage).listNewest().first()
        assertEquals(scan,restored)
        assertEquals(DonorScan(pair.id,.25,true),restored.donorScan)
        assertFalse(restored.hasRecoveredNegative || memory.existsPrivate(scan.materialPath))
        val png=ImageIO.read(memory.readPrivate(scan.imagePath).inputStream())
        val proof=donor.proof(.25,true)
        assertEquals(24,png.width)
        assertEquals(16,png.height)
        assertEquals(TransferFunctions.sheetByte(proof.values[0]).toInt(),(png.getRGB(0,0) ushr 16) and 255)
        val child=gallery.savePrint(gallery.source(pair,"silver_negative",{}).print("paper",0.0,5))
        val step=child.sheet!!.steps.single()
        assertEquals(pair.id,step.sourceId)
        assertEquals("silver_negative",step.role)
        assertEquals("transmission",step.mode)
        assertArrayEquals(original,memory.readPrivate(pair.materialPath))
    }
}
