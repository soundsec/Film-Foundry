package com.filmfoundry.kernel.materials

import com.filmfoundry.interchange.*
import com.filmfoundry.kernel.RgbVolume
import kotlin.math.*

/** Linear optical observation, not display encoding or material processing. */
data class MaterialView(val illuminant: List<Double> = listOf(1.0,1.0,1.0),val exposureEv: Double=0.0,
    val lightDirection: List<Double> = listOf(0.0,0.0,1.0),val viewDirection: List<Double> = listOf(.42,0.0,.91),
    val background: List<Double> = listOf(.02,.02,.02),val borderStyle: String="none")

object PhoneMaterialObserve {
    /** Explicit compatibility list; never interpret unknown desktop fields as a generic RGB filter. */
    fun supported(body: MaterialBody): Boolean=when(body.family) {
        MaterialFamily.PEEL.id -> body.schemaVersion==2 && body.observationModel in setOf("diffuse_paper_v2","diffuse_residue_v2","donor_transmission_v2")
        MaterialFamily.INSTANT.id -> body.schemaVersion==2 && body.observationModel=="integral_reflection_v2"
        MaterialFamily.SILVER.id -> body.schemaVersion==2 && body.observationModel=="metal_particle_reflection_v2"
        MaterialFamily.PAPER.id -> body.schemaVersion==1 && body.observationModel=="paper_reflection_v1" || body.schemaVersion==2 && body.observationModel=="paper_reflection_v2"
        MaterialFamily.WET.id -> body.schemaVersion in 1..3 && body.observationModel=="wet_plate_optics_v${body.schemaVersion}"
        MaterialFamily.CYANOTYPE.id -> body.schemaVersion==1 && body.observationModel=="cyanotype_reflection_v1" || body.schemaVersion==3 && body.observationModel=="cyanotype_reflection_v3"
        MaterialFamily.PLATINUM.id -> body.schemaVersion==1 && body.observationModel=="noble_reflection_v1" || body.schemaVersion==3 && body.observationModel=="noble_reflection_v3"
        else -> false
    }
    /** Read the cleared donor at unit light. Keep the same print curve for every row band. */
    fun scanPeel(body: MaterialBody,ev: Double,invert: Boolean,checkCancel: ()->Unit={}): RgbVolume {
        require(body.family==MaterialFamily.PEEL.id && body.role=="silver_negative" &&
            body.usableNegative && body.observationModel=="donor_transmission_v2")
        require(ev in -6.0..6.0)
        val image=observe(body,checkCancel=checkCancel)
        val rgb=image.linearRgb
        val gain=2.0.pow(ev).toFloat()
        if(invert) {
            val base=body.rows(0,body.height).getValue("base_transmission").values
            require(base.size==body.width*body.height)
            com.filmfoundry.kernel.PhoneObserve.printPeel(rgb,base,gain,checkCancel)
        } else for(i in rgb.indices) rgb[i]*=gain
        return image
    }
    fun observe(body: MaterialBody,view: MaterialView=MaterialView(),checkCancel: ()->Unit={}): RgbVolume {
        require(supported(body)) { "Material observation version is not implemented on mobile" }
        fun vector(v: List<Double>,unit: Boolean=false): DoubleArray {
            require(v.size==3 && v.all {it.isFinite()});val a=v.toDoubleArray()
            if(unit) {val length=sqrt(a.sumOf {it*it});require(length.isFinite() && length>0);for(c in 0..2)a[c]/=length}
            else require(a.all {it>=0});return a
        }
        val light=vector(view.illuminant);val background=vector(view.background)
        val direction=vector(view.lightDirection,true);val eye=vector(view.viewDirection,true)
        require(eye[2]>0 && view.exposureEv.isFinite() && view.exposureEv in -20.0..20.0)
        require(view.borderStyle in setOf("none","material","equal","pod_short"))
        val presentation=RecipeJson.objectMap(body.presentationJson)
        val m=(presentation["material"] as? Map<*,*>)?.entries?.associate {it.key.toString() to it.value}.orEmpty()
        fun n(key: String,default: Double,low: Double=0.0,high: Double=100.0)=PhoneMaterialKernel.n(m,key,default,low,high)
        val gain=2.0.pow(view.exposureEv);val w=body.width;val h=body.height
        val style=if(view.borderStyle=="material")presentation["frame"] ?: "none" else view.borderStyle
        val edge=if(style=="none" || body.family==MaterialFamily.SILVER.id)0 else max(1,(min(w,h)*.055).roundToInt())
        val bottom=if(style=="pod" || style=="pod_short" && h>=w)max(edge,(min(w,h)*.20).roundToInt()) else edge
        val right=if(style=="pod_short" && w>h)max(edge,(h*.20).roundToInt()) else edge
        val outW=w+edge+right;val outH=h+edge+bottom
        val out=FloatArray(Math.multiplyExact(Math.multiplyExact(outW,outH),3))
        if(edge!=0) for(i in out.indices) out[i]=(light[i%3]*.94*gain).toFloat()
        val blockRows=max(1,16384/w)
        val maxDensity=n("maximum_density",when(body.family) {MaterialFamily.PAPER.id->2.2;MaterialFamily.WET.id->2.2;else->2.1},.001,20.0)
        val warmth=n("warmth",.05,0.0,1.0)
        val paperFamily=when(body.family) {
            MaterialFamily.PAPER.id -> MaterialFamily.PAPER
            MaterialFamily.CYANOTYPE.id -> MaterialFamily.CYANOTYPE
            MaterialFamily.PLATINUM.id -> MaterialFamily.PLATINUM
            else -> null
        }
        if(paperFamily!=null) {
            val gloss=n("surface_gloss",PhoneMaterialBath.glossDefault(paperFamily),0.0,1.0)
            val texture=n("texture",PhoneMaterialBath.textureDefault(paperFamily),0.0,1.0)
            val drydown=n("drydown",.06,0.0,.4)
            val rc=if(paperFamily==MaterialFamily.PAPER) m["paper_base"]!="fiber" else m["paper_base"]=="rc"
            val finish=PhoneMaterialBath.PaperFinish(gloss,drydown,texture,rc,direction,eye)
            PaperObservation(body,maxDensity,light,gain,finish).render(paperFamily,texture,warmth,
                m["kind"]=="color",out,edge,outW,checkCancel)
            require(out.all { it.isFinite() && it>=0 }) { "Invalid observed radiance" }
            return RgbVolume(outW,outH,linearRgb=out)
        }
        val goldTint=doubleArrayOf(.02,.08,.22)
        val wavelength=doubleArrayOf(650.0,535.0,460.0)
        val absorptionRgb=doubleArrayOf(1.1,1.35,1.7)
        val backingTint=doubleArrayOf(.14,.085,.045)
        val varnishTint=doubleArrayOf(.002,.006,.018)
        val oldWetTint=doubleArrayOf(1.0,.94,.83)
        val glassTint=doubleArrayOf(1.0,.96,.9)
        val metalTint=doubleArrayOf(.95,.98,1.0)
        val baseTransmission=if(body.usableNegative && body.family==MaterialFamily.WET.id) n("base_transmission",.94,0.0,1.0) else 0.0
        for(start in 0 until h step blockRows) {
            checkCancel();val count=min(blockRows,h-start);val fields=body.rows(start,count)
            fun f(key: String,i: Int,c: Int=0): Double {
                val a=fields[key] ?: error("Missing $key in material")
                val channels=if(a.shape.size==3)a.shape[2] else 1
                require(channels==1 || channels==3)
                return a.values[i*channels+if(channels==1)0 else c].toDouble()
            }
            for(i in 0 until count*w) {
                if(i and 4095==0)checkCancel()
                val target=((start+i/w+edge)*outW+i%w+edge)*3
                if(body.family==MaterialFamily.SILVER.id) {
                    var nx=(f("polish_x",i)-.5)*.10;var ny=(f("polish_y",i)-.5)*.10
                    val len=sqrt(nx*nx+ny*ny+1);nx/=len;ny/=len;val nz=1/len
                    val nl=max(0.0,nx*direction[0]+ny*direction[1]+nz*direction[2])
                    val alignment=((2*nl*nx-direction[0])*eye[0]+(2*nl*ny-direction[1])*eye[1]+(2*nl*nz-direction[2])*eye[2]).coerceIn(0.0,1.0)
                    val damage=f("damage",i);val pit=f("pit_depth",i);val rough=(f("roughness",i)+damage*.12+pit*.16).coerceIn(.02,1.0)
                    val specular=alignment.pow(min(2/(rough*rough)-2,5000.0))*nl
                    val gold=f("gold",i);val coverage=f("particles",i)*(1-damage);val thickness=f("tarnish",i)
                    for(c in 0..2) {
                        val metal=(background[c]+light[c]*specular)*f("metal_reflectance",i)*(1-gold*goldTint[c])
                        val damaged=metal*(1-.65*damage)+light[c]*(.018*damage+.012*pit)
                        val particles=light[c]*nl*f("particle_reflectance",i)*(1-gold*.08)*(.96+.08*f("microtexture",i))
                        val phase=4*PI*1.8*thickness*320*max(eye[2],.1)/wavelength[c]
                        val interference=1-.62*(-expm1(-thickness*7))*(.5+.5*cos(phase))
                        out[target+c]=((damaged*(1-coverage)+particles*coverage)*interference*exp(-thickness*absorptionRgb[c])*gain).toFloat()
                    }
                    continue
                }
                for(c in 0..2) {
                    val radiance=when(body.family) {
                        MaterialFamily.PEEL.id,MaterialFamily.INSTANT.id -> {
                            if(body.role=="silver_negative") f("base_transmission",i)*10.0.pow(-f("density",i,c))
                            else {
                                val amount=when {body.family==MaterialFamily.INSTANT.id->f("received",i,c);body.role=="receiver"->f("transferred",i,c);else->f("immobile",i,c)+f("remaining",i,c)}
                                val density=amount*f("density_per_unit",i)+f("stain_density",i,c)
                                var value=f("paper",i)*10.0.pow(-density)
                                if(body.family==MaterialFamily.INSTANT.id) {
                                    val uncoated=(1-f("coverage",i)/.12).coerceIn(0.0,1.0)
                                    val backing=backingTint[c]*(.55+.9*f("backing_texture",i))
                                    value=value*(1-uncoated)+backing*uncoated
                                    val opacity=f("opacifier",i);value=value*(1-opacity)+.12*opacity
                                };value
                            }
                        }
                        MaterialFamily.WET.id -> {
                            val varnish=f("varnish",i)*varnishTint[c]
                            val silver=f("silver",i)+(if(body.schemaVersion==3) f("external_deposit",i) else 0.0)
                            val salt=f("halide",i)+(if(body.schemaVersion==3) f("external_silver",i) else 0.0)
                            val density=silver*maxDensity+salt*.12+f("residue",i,c)+varnish
                            if(body.usableNegative)baseTransmission*10.0.pow(-density)
                            else if(body.schemaVersion<2) .012*10.0.pow(-2*density)+(1-exp(-f("silver",i)*2))*n("particle_reflectance",.65,0.0,1.0)*f("surface",i)*oldWetTint[c]*10.0.pow(-(f("residue",i,c)+varnish))
                            else {
                                val glass=m["support"]=="ambrotype"
                                val scatter=(1-exp(-silver*2))*n("particle_reflectance",.65,0.0,1.0)*f("surface",i)
                                val tint=if(glass) glassTint else metalTint
                                val reflection=(if(glass).035 else .012)+.025*f("varnish",i)
                                val glare=reflection*PhoneMaterialBath.viewGloss((f("roughness",i)+.08).coerceIn(0.0,1.0),direction,eye)
                                (if(glass).006 else .022)*10.0.pow(-2*density)+scatter*tint[c]*10.0.pow(-(f("residue",i,c)+varnish))+glare
                            }
                        }
                        else -> error("Unknown material family")
                    }
                    out[target+c]=(radiance*light[c]*gain).toFloat()
                }
            }
        }
        require(out.all {it.isFinite() && it>=0}) { "Invalid observed radiance" }
        return RgbVolume(outW,outH,linearRgb=out)
    }
}
