package xyz.drewgnr.agentroom

import org.json.JSONArray
import org.json.JSONException
import org.json.JSONObject

data class PageFile(val name: String, val text: String)

object PageFiles {
    private const val USUAL_NAME = "my-agent.json"
    private val safeName = Regex("[a-z0-9][a-z0-9-]{0,80}\\.json")

    fun readingScript(blobAddress: String) = """
        (function () {
            try {
                var request = new XMLHttpRequest();
                request.open("GET", ${JSONObject.quote(blobAddress)}, false);
                request.send();
                var name = document.getElementById("cfg-name");
                return [name ? name.textContent : "", request.responseText];
            } catch (problem) {
                return null;
            }
        })()
    """.trimIndent()

    fun fromAnswer(answer: String): PageFile? = try {
        val parts = JSONArray(answer)
        PageFile(parts.getString(0).takeIf { safeName.matches(it) } ?: USUAL_NAME, parts.getString(1)).takeIf { it.text.isNotEmpty() }
    } catch (_: JSONException) {
        null
    }
}
