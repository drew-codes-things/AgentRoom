package xyz.drewgnr.agentroom

class PageProgress {
    var trouble: Trouble? = null
        private set
    var isRoomOnShow = false
        private set

    fun startOver() {
        trouble = null
        isRoomOnShow = false
    }

    fun load() {
        trouble = null
    }

    fun fail(problem: Trouble) {
        trouble = problem
        isRoomOnShow = false
    }

    fun finish(): Boolean {
        if (trouble != null) return false
        isRoomOnShow = true
        return true
    }
}
