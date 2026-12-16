package com.filmfoundry.workflow

import com.filmfoundry.interchange.MaterialProducts
import com.filmfoundry.interchange.MaterialRowReader
import com.filmfoundry.kernel.materials.PhoneMaterialObserve
import java.io.File

/** A read-only view of the cleared donor in a paired sheet. No second material archive. */
class PeelNegative(private val file: File,private val size: SheetSize,expected: SheetHistory,check: ()->Unit) {
    private val role="silver_negative"
    private val sample=MaterialRowReader.sample(file,size.width,size.height,role,SheetSize.PROOF_EDGE,check)
    init {
        require(role in expected.roles && "receiver" in expected.roles &&
            SheetHistory.from(sample)==expected.copy(roles=listOf(role)))
    }

    private fun scan(products: MaterialProducts,ev: Double,invert: Boolean,check: ()->Unit): StillPixels {
        val body=products.bodies.single()
        require(products.groupId==sample.groupId && products.provenanceJson==sample.provenanceJson &&
            body.bodyId==sample.bodies.single().bodyId)
        val rgb=PhoneMaterialObserve.scanPeel(body,ev,invert,check)
        return StillPixels(body.width,body.height,rgb.linearRgb)
    }

    fun proof(ev: Double,invert: Boolean,check: ()->Unit={})=scan(sample,ev,invert,check)

    fun rows(ev: Double,invert: Boolean,check: ()->Unit,emit: (Int,StillPixels)->Unit) {
        MaterialRowReader.read(file,size.width,size.height,role,check=check) { start,part ->
            emit(start,scan(part,ev,invert,check))
        }
    }
}
