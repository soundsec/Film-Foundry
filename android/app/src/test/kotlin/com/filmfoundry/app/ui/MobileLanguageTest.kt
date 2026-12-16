package com.filmfoundry.app.ui

import java.util.Locale
import org.junit.jupiter.api.Assertions.assertEquals
import org.junit.jupiter.api.Test

class MobileLanguageTest {
    @Test fun localeAndStackLabels() {
        val stock=setOf("fr_FR","ja_JP","de_DE")
        fun match(tag: String,packs: Set<String> = stock)=MobileLanguages.resolve(Locale.forLanguageTag(tag),packs)
        assertEquals("fr_FR",match("fr-CA"))
        assertEquals("ja_JP",match("ja"))
        assertEquals("de_DE",match("de-AT"))
        assertEquals("fr",match("fr-CA",stock+"fr"))
        assertEquals("fr_CA",match("fr-CA",stock+"fr"+"fr_CA"))
        assertEquals("zh",match("zh-Hant-TW"))
        assertEquals("en",match("it-IT"))
        val words=MobileLanguage(false,mapOf("key:mobile.sheet.count" to "Pile de {n}",
            "key:bad" to "Pile de {invalid}", "text:en" to "anglais"))
        assertEquals("Pile de 3",words.message("mobile.sheet.count","{n} 张","Stack {n}","n" to "3"))
        assertEquals("Stack 3",words.message("bad","{n} 张","Stack {n}","n" to "3"))
        assertEquals("en",words.text("zh","en"))
    }
}
