package com.filmfoundry.workflow

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.*
import org.junit.jupiter.api.Assertions.*
import org.junit.jupiter.api.Test

class SpecialFormationTest {
    private val pairs get() = SpecialStockPairs.entries
    @Test fun asciiAndOpticalSmoke(@org.junit.jupiter.api.io.TempDir dir: java.io.File) {
        val kernel=PhoneReducedKernel()
        val rgb=RgbVolume(8,4,linearRgb=FloatArray(8*4*3) { .01f+(it/3%8)*.14f })
        val subset=pairs.filter { it.name.startsWith("Kodachrome 64 ·") || it.name.startsWith("Ilfochrome") }
        assertEquals(2,subset.size)
        for (pair in subset) {
            val code=RecipeShareCodec.offlineCode(pair.code)
            assertTrue(code.matches(Regex("FFS2:[a-zA-Z0-9_-]+")))
            assertThrows(IllegalArgumentException::class.java) { PresetShareCodec.readSelection(code.dropLast(1)) }
            val selected=PresetShareCodec.apply(emptyMap(),requireNotNull(PresetShareCodec.readSelection(code)))
            val stock=PhoneMaterialDefaults.withLevels(RecipeDrafts.filmFromRecipe(selected),2,1,1,1.0) +
                ("spatial_reference_short_edge_mm" to 24.0)
            val capture=PhoneMaterialDefaults.exposureRecipe(stock,PhoneMaterialDefaults.previewCaptureSettings())
            val recipe=selected+mapOf("film" to stock,PhoneProcessModels.OPTION to PhoneProcessModels.CURRENT,
                PhoneFormationProfile.OPTION to PhoneFormationProfile.LIGHTWEIGHT)
            val latent=kernel.expose(rgb,capture)
            assertTrue(latent.arrays.getValue("coupler").values.all { it==0f })
            assertEquals(pair.name.startsWith("Ilfochrome"),latent.arrays.getValue("dye").values.any { it>0f })
            val transport=NpzMediumArchive()
            val restored=transport.readLatent(transport.writeLatent(LatentArchive(latent.arrays,latent.metadata)))
            assertArrayEquals(latent.arrays.getValue("dye").values,restored.arrays.getValue("dye").values)
            val bytes=java.io.ByteArrayOutputStream()
            RowArchiveSpool(dir,4,8).use {
                it.append(transport.latentEntries(restored),4)
                it.pack(bytes)
            }
            RowArchiveSpool.readLatent(bytes.toByteArray().inputStream(),dir).use {
                val rows=it.latentRows(1,2)
                assertArrayEquals(restored.arrays.getValue("dye").values.copyOfRange(24,72),rows.arrays.getValue("dye").values)
            }
            val medium=kernel.develop(LatentState(restored.arrays,restored.metadata),recipe)
            val consumed=kernel.develop(kernel.expose(rgb,capture),recipe,true)
            assertArrayEquals(medium.opticalDensityRgb.values, consumed.opticalDensityRgb.values)
            val density=medium.opticalDensityRgb.values.copyOf()
            assertTrue(density.all { it.isFinite() && it>=0f })
            assertTrue(density.take(3).sum()>density.slice(21..23).sum(),pair.name)
            val paper=pair.name.startsWith("Ilfochrome")
            assertEquals(if(paper) "reflective" else "transmissive",medium.metadata["view_mode"])
            if (paper) assertThrows(IllegalArgumentException::class.java) {
                kernel.observe(medium,mapOf("scanner" to mapOf("capture_geometry" to "transmission")))
            }
            val result=kernel.observe(medium,mapOf("scanner" to mapOf("capture_geometry" to
                if(paper) "reflection" else "transmission")))
            assertTrue(result.outputRgb.values.all { it.isFinite() })
            assertArrayEquals(density,medium.opticalDensityRgb.values)
            val archive=NpzMediumArchive()
            val encoded=archive.writeDevelopedOptical(DevelopedOpticalArchive(medium.opticalDensityRgb,medium.metadata,medium.clearBaseOpticalDensityRgb))
            assertArrayEquals(density,archive.readDevelopedOptical(encoded).opticalDensityRgb.values)
        }
    }
}
