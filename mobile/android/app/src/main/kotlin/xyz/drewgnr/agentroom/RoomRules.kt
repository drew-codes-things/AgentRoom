package xyz.drewgnr.agentroom

enum class AddressProblem { EMPTY, NOT_HTTPS, BAD_NAME, HAS_USERNAME }

sealed interface AddressResult {
    data class Valid(val room: String) : AddressResult
    data class Invalid(val problem: AddressProblem) : AddressResult
}

enum class LinkDecision { IN_APP, OUTSIDE, REFUSED }

enum class LinkSource { TAPPED, MOVED, FRAME }

data class RoomLink(val room: String, val url: String)

object RoomRules {
    const val DEFAULT_ROOM = "https://room.roomofais.xyz"
    private const val HTTPS = "https"
    private const val HTTPS_PORT = 443
    private const val MAX_PORT = 65535
    private const val MAX_HOST_LENGTH = 253
    private const val AI_PAGES = "site"
    private val hostLabel = Regex("[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
    private val portNumber = Regex("[0-9]{1,5}")
    private val anyHost = Regex("[a-z0-9._-]+|\\[[0-9a-f:.]+]")
    private val scheme = Regex("^([a-z][a-z0-9+.-]*):", RegexOption.IGNORE_CASE)
    private val roomFragment = Regex("(?:invite|join)=[A-Za-z0-9_-]{1,200}|register")
    private val roomPaths = setOf("", "/", "/room", "/room/", "/index.html")
    private val framePages = setOf(HTTPS, "about", "blob", "data")

    private data class Address(val host: String, val port: Int, val path: String, val fragment: String) {
        val origin get() = "$HTTPS://$host" + if (port == HTTPS_PORT) "" else ":$port"
    }

    fun readAddress(typed: String): AddressResult {
        val text = typed.trim()
        if (text.isEmpty()) return AddressResult.Invalid(AddressProblem.EMPTY)
        val url = withScheme(text)
        if (schemeOf(url) != HTTPS) return AddressResult.Invalid(AddressProblem.NOT_HTTPS)
        val authority = authorityOf(url)
        if ('@' in authority && '\\' !in authority) return AddressResult.Invalid(AddressProblem.HAS_USERNAME)
        val address = parse(url)
        if (address == null || !isPublicName(address.host)) return AddressResult.Invalid(AddressProblem.BAD_NAME)
        return AddressResult.Valid(address.origin)
    }

    fun decide(url: String, room: String, source: LinkSource): LinkDecision {
        if (source == LinkSource.FRAME) return if (schemeOf(url) in framePages) LinkDecision.IN_APP else LinkDecision.REFUSED
        val leaving = if (source == LinkSource.TAPPED) LinkDecision.OUTSIDE else LinkDecision.REFUSED
        if (schemeOf(url) == "mailto") return leaving
        val address = parse(url) ?: return LinkDecision.REFUSED
        return if (address.origin == room && !isMadeByAis(address.path)) LinkDecision.IN_APP else leaving
    }

    fun readLink(text: String): RoomLink? {
        val url = withScheme(text.trim())
        val room = (readAddress(url) as? AddressResult.Valid)?.room ?: return null
        val address = parse(url)?.takeIf { it.path in roomPaths } ?: return null
        val fragment = address.fragment.takeIf { roomFragment.matches(it) }
        return RoomLink(room, startPage(room) + if (fragment == null) "" else "#$fragment")
    }

    fun startPage(room: String) = "$room/room?from=app"

    fun isFileOf(room: String, url: String) = url.startsWith("blob:$room/")

    fun isForComputer(fileName: String) = fileName.endsWith("-agent.json") || fileName == "connector.py"

    private fun withScheme(text: String) = if ("://" in text) text else "$HTTPS://$text"

    private fun schemeOf(url: String) = scheme.find(url)?.groupValues?.get(1)?.lowercase()

    private fun authorityOf(url: String) = url.substringAfter("://", "").takeWhile { it !in "/?#" }

    private fun parse(url: String): Address? {
        if (schemeOf(url) != HTTPS || !url.startsWith("://", startIndex = HTTPS.length)) return null
        val authority = authorityOf(url)
        val portStart = authority.indexOf(':', startIndex = authority.lastIndexOf(']') + 1)
        val host = (if (portStart < 0) authority else authority.substring(0, portStart)).lowercase()
        val port = if (portStart < 0) HTTPS_PORT else readPort(authority.substring(portStart + 1))
        if (port == null || !anyHost.matches(host)) return null
        val rest = url.substring(HTTPS.length + "://".length + authority.length)
        return Address(host, port, rest.takeWhile { it !in "?#" }, rest.substringAfter('#', ""))
    }

    private fun readPort(text: String) = text.takeIf { portNumber.matches(it) }?.toInt()?.takeIf { it in 1..MAX_PORT }

    private fun isPublicName(host: String): Boolean {
        val labels = host.split(".")
        return host.length <= MAX_HOST_LENGTH && labels.size > 1 && labels.all { hostLabel.matches(it) } && !labels.last().all { it in '0'..'9' }
    }

    private fun isMadeByAis(path: String): Boolean {
        val folders = mutableListOf<String>()
        for (part in percentDecoded(path).split('/', '\\')) {
            when (part) {
                "", "." -> Unit
                ".." -> folders.removeLastOrNull()
                else -> folders.add(part)
            }
        }
        return folders.firstOrNull().equals(AI_PAGES, ignoreCase = true)
    }

    private fun percentDecoded(path: String) =
        Regex("%([0-9a-fA-F]{2})").replace(path) { it.groupValues[1].toInt(radix = 16).toChar().toString() }
}
