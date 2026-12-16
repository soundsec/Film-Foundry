package com.filmfoundry.app.ui

import android.app.AlertDialog
import android.text.TextUtils
import android.view.Gravity
import android.widget.TextView

/** Keep the same font-relative space from placeholder to detail. Let passive labels keep their parent's click. */
internal fun TextView.reserveLines(count: Int,details: String?=null) {
    setLines(count)
    ellipsize=TextUtils.TruncateAt.END
    gravity=(gravity and Gravity.VERTICAL_GRAVITY_MASK.inv()) or Gravity.CENTER_VERTICAL
    if(details!=null) setOnClickListener {
        val body=listOfNotNull(text.toString().takeIf { it.isNotBlank() },contentDescription?.toString())
            .distinct().joinToString("\n")
        if(body.isNotEmpty()) AlertDialog.Builder(context).setTitle(details).setMessage(body)
            .setPositiveButton(android.R.string.ok,null).show()
    }
}
