package com.filmfoundry.interchange

/** Standard NPZ preloaded inventories use the physical emulsion order. The compact
 * phone pool is lossless here because each record has exactly one named dye. */
internal object CoatingLatentWire {
    const val PREFIX="preloaded_dye_pool_"

    private fun names(metadata: Map<String,Any?>): List<String>? {
        if (metadata["coating_ids"] == null) return null
        val film = MaterialSnapshot.film(metadata[DataKernel.MATERIAL_SNAPSHOT_KEY])
        if (!SpecialStockPairs.external(film)) return null
        val stack = requireNotNull(CoatingStack.read(film["coating_stack"]))
        val rows = (stack["layers"] as List<*>).map { it as Map<*,*> }.filter { it["kind"]=="emulsion" }
        require(rows.map { it["id"] } == metadata["coating_ids"] && rows.map { it["record"] }==listOf("B","G","R"))
        if (!SpecialStockPairs.paper(film)) return null
        return rows.map { row -> (row["preloaded_dyes"] as Map<*,*>).keys.single() as String }
    }

    fun encode(entries: MutableMap<String,NpyValue>, metadata: Map<String,Any?>) {
        val dyes=names(metadata) ?: return
        val dye=(entries.getValue("dye") as NpyValue.Float32).array
        require(dye.shape[2]==3)
        // The ordinary dye pool contains only material formed during processing.
        entries["dye"]=NpyValue.Float32(FloatNd(dye.shape,FloatArray(dye.values.size)))
        for (name in dyes.distinct()) {
            val pool=FloatArray(dye.values.size)
            for (layer in dyes.indices) if(dyes[layer]==name)
                for (i in layer until pool.size step 3) pool[i]=dye.values[i]
            entries[PREFIX+name]=NpyValue.Float32(FloatNd(dye.shape,pool))
        }
    }

    fun decode(entries: Map<String,NpyValue>, metadata: Map<String,Any?>, arrays: MutableMap<String,FloatNd>) {
        val names=names(metadata) ?: return
        val dye=arrays.getValue("dye")
        require(dye.shape[2]==3 && dye.values.all { it==0f })
        require(entries.keys.filter { it.startsWith(PREFIX) }.toSet()==names.map { PREFIX+it }.toSet())
        val combined=FloatArray(dye.values.size)
        for (name in names.distinct()) {
            val pool=(entries.getValue(PREFIX+name) as NpyValue.Float32).array
            require(pool.shape.contentEquals(dye.shape))
            for (i in pool.values.indices) {
                val v=pool.values[i]
                require(v.isFinite() && v>=0f && (v==0f || names[i%3]==name))
                combined[i]+=v
            }
        }
        arrays["dye"]=FloatNd(dye.shape,combined)
    }
}
