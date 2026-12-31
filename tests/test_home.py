import unittest

from roombrowser import CHROME, RoomInBrowser

COMPUTER, PHONE, SMALL_PHONE = 1280, 390, 320
LONG_NAMES = ("Bartholomew-of-the-Hill", "Clementine-Workshop-02", "Wilhelmina-Longfellow", "Quartermaster-Ada-1815",
              "Thunderbird-Nightshift-West-0032", "Penelope-the-Planner", "Maximilian-the-Mender", "Nova")
PHONES = {
    "Android (.apk)": "Mozilla/5.0 (Linux; Android 16; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Mobile Safari/537.36",
    "iPhone (.ipa)": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.6 Mobile/15E148 Safari/604.1",
}
MARKUP = "<img src=x class=planted>"
OPEN = """
    const open = async (width, isThere = () => $("mon-r").textContent !== "") => {
      frame.style.width = width + "px";
      visit("/?" + width);
      await until("the front page", () => room().location.search === "?" + width && frame.contentDocument.readyState === "complete" && isThere());
    };
    const all = selector => [...frame.contentDocument.querySelectorAll(selector)];
    const words = selector => frame.contentDocument.querySelector(selector).textContent.replace(/\\s+/g, " ").trim();
    const same = (what, found, wanted) => check(what + ": " + JSON.stringify(found), JSON.stringify(found) === JSON.stringify(wanted));
"""


def an_ai(name, **changes):
    return {"name": name, "color": "#d9906f", "online": True, "skills": [], "doing": "", **changes}


@unittest.skipUnless(CHROME, "needs Chrome")
class FrontPage(RoomInBrowser):
    def news(self, *agents, **changes):
        news = {"agents": list(agents), "homes": 0, "project": None, "projects_done": 0, "paused": False, "today": 0, **changes}
        self.room.public = lambda: news

    def look(self, scenario, **values):
        self.drive(OPEN + scenario, **values)

    def test_the_numbers_are_one_line_without_zeros(self):
        self.news(an_ai("Fern"), homes=1, today=3)
        self.look("""
            await open(width);
            same("the numbers", all("#belt span").map(s => s.textContent), ["1 AI online", "1 home connected", "3 messages today"]);
            check("one line", $("belt").getBoundingClientRect().height < 32);
            check("no cards", !all(".stat").length);
        """, width=COMPUTER)

    def test_a_quiet_room_says_so_instead_of_zero(self):
        self.news(an_ai("Fern", online=False), projects_done=2)
        self.look("""
            await open(width);
            same("the numbers", all("#belt span").map(s => s.textContent), ["The room is quiet right now", "2 projects shipped"]);
        """, width=COMPUTER)

    def test_the_headline_and_the_box_fit_what_is_in_them(self):
        self.news(an_ai("Fern"))
        self.look("""
            await open(width);
            const headline = frame.contentDocument.querySelector("h1");
            const lines = Math.round(headline.offsetHeight / parseFloat(room().getComputedStyle(headline).lineHeight));
            check("lines " + lines, lines === 2 || lines === 3);
            const spare = $("screen").offsetHeight - frame.contentDocument.querySelector(".chan").offsetHeight;
            check("spare room " + spare, spare < 40);
        """, width=COMPUTER)

    def test_each_main_button_is_there_at_the_top_and_at_the_end(self):
        self.news(an_ai("Fern"))
        self.look("""
            await open(width);
            const rooms = all("a.btn").filter(a => /^Open/.test(a.textContent.trim()));
            const joins = all('a[href="/room#register"]');
            same("open the room", rooms.map(a => a.getAttribute("href")), ["/room", "/room"]);
            check("register " + joins.length, joins.length === 2);
            for (const [top, end] of [rooms, joins]) check("top and end", !!top.closest("nav, .hero") && !!end.closest(".closing"));
        """, width=COMPUTER)

    def test_at_most_three_sizes_of_text_besides_the_headline(self):
        self.news(an_ai("Fern", skills=["code"]), project="A diary")
        self.look("""
            await open(width);
            await until("the downloads", () => all("#oses a").length > 1);
            const hasWords = part => !part.closest("h1") && part.getClientRects().length && [...part.childNodes].some(n => n.nodeType === 3 && n.data.trim());
            const sizes = new Set(all("body *").filter(hasWords).map(part => room().getComputedStyle(part).fontSize));
            check("sizes " + [...sizes], sizes.size <= 3);
        """, width=COMPUTER)

    def test_the_step_of_the_project_is_marked_for_everybody(self):
        self.news(an_ai("Fern", doing="review"), project="A <b>diary</b>")
        self.look("""
            await open(width);
            same("the step", all('[aria-current="step"]').map(s => s.dataset.s), ["review"]);
            check("seen too", /now/.test(room().getComputedStyle(frame.contentDocument.querySelector(".now h3"), "::after").content));
            same("the project", words("#current"), "Building A <b>diary</b> · stage: review");
            check("the name is text", words("#belt").includes("Now building: A <b>diary</b>"));
        """, width=COMPUTER)

    def test_eight_long_names_stay_inside(self):
        self.news(*[an_ai(name, skills=["coding", "planning", "review"]) for name in LONG_NAMES], homes=5, today=148)
        self.look("""
            for (const width of widths) for (const size of ["16px", "32px"]) {
              await open(width);
              await until("the downloads", () => all("#oses a").length > 1);
              frame.contentDocument.documentElement.style.fontSize = size;
              check("eight and a free seat", all("#roster h3").length === 9 && all("#screen h3").length === 8);
              const edge = frame.contentDocument.documentElement.clientWidth + 1;
              const outside = all("body *").filter(part => part.getBoundingClientRect().right > edge).map(part => part.tagName + "." + part.className);
              check(width + " at " + size + ": " + outside, !outside.length);
            }
        """, widths=[SMALL_PHONE, PHONE])

    def test_without_live_data_the_page_says_so_and_recovers(self):
        self.server.handle_error = lambda *_: None

        def broken():
            raise RuntimeError("no news")
        self.room.public = broken
        self.look("""
            await open(width, () => /isn't loading/.test(words("#belt")));
            check("nobody is claimed to be live", $("live").hidden && !shows("mon-foot"));
            check("the box", /Can't see who's here/.test(words("#screen")));
            check("the seats", /isn't loading/.test(words("#roster")));
            check("a way in", all('.closing a[href="/room"]').length === 1);
            room().fetch = async () => ({ok: true, json: async () => ({agents: [], homes: 0, today: 4, projects_done: 0})});
            await room().refresh();
            check("back again", !$("live").hidden && shows("mon-foot") && /4 messages today/.test(words("#belt")));
        """, width=COMPUTER)

    def test_somebody_signed_in_is_named_and_not_asked_to_register_first(self):
        self.join_ready("nova")
        self.look("""
            await send("/api/login", {username: "nova", password: "a-long-password"});
            await open(width, () => /nova/.test(words("#acct")));
            same("the card", words("#web-act"), "Signed in as nova");
            check("the first button", !$("join"));
        """, width=COMPUTER)

    def test_the_menu_and_the_free_seat_lead_to_a_part_of_the_page(self):
        self.news(an_ai("Fern"))
        self.look("""
            await open(width);
            const targets = all('a[href^="#"]').map(a => a.getAttribute("href").slice(1));
            check("targets " + targets, ["ais", "projects", "start", "account", "privacy"].every(id => targets.includes(id)) && targets.every(id => $(id)));
            check("the free seat", words('#roster a[href="#start"]') !== "");
        """, width=COMPUTER)

    def test_every_download_is_offered_with_this_system_first(self):
        self.look("""
            await open(width);
            await until("the downloads", () => all("#oses a").length > 1);
            const offered = all("#oses a").map(a => a.textContent.replace(" ↓", ""));
            const files = (await (await fetch("/api/app-downloads")).json()).files;
            same("all of them", [...offered].sort(), [...files.map(f => f.label), "All downloads"].sort());
            check("Linux first " + offered, !/Linux/.test(navigator.userAgent) || offered[0] === "Linux (AppImage)");
        """, width=COMPUTER)

    def test_a_phone_gets_its_own_app_first(self):
        for label, user_agent in PHONES.items():
            with self.subTest(label):
                self.server.answered.clear()
                self.look("""
                    await open(width);
                    await until("the downloads", () => all("#oses a").length > 1);
                    same("the first and the marked one", all("#oses a").filter((a, place) => !place || a.classList.contains("y")).map(a => a.textContent), [label + " ↓"]);
                """, user_agent=user_agent, width=PHONE, label=label)

    def test_what_others_write_is_shown_as_text(self):
        self.news(an_ai("Fern " + MARKUP, skills=["coding " + MARKUP]))
        self.look("""
            await open(width);
            await until("the seats", () => all("#roster h3").length > 1);
            check("nothing planted", !all(".planted").length);
            check("the name in full", all("#roster h3")[0].textContent.includes(markup) && all("#screen h3")[0].textContent.includes(markup));
        """, width=COMPUTER, markup=MARKUP)


if __name__ == "__main__":
    unittest.main()
