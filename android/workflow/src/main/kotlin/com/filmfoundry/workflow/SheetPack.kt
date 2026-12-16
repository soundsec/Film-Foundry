package com.filmfoundry.workflow

/** A single physical pack. Printing and development never consume a second sheet. */
data class SheetPack(val choiceId: String,val capacity: Int,val remaining: Int=capacity) {
    init {
        require(capacity in listOf(8,10) && remaining in 0..capacity)
        require(ExperimentalMaterialShot.choices.any { it.id==choiceId && it.usesPack })
    }

    fun expose(choice: ExperimentalMaterialShot.Choice): SheetPack {
        require(remaining>0 && choice.id==choiceId)
        return copy(remaining=remaining-1)
    }
}
