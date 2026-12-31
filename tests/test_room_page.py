import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from roombrowser import CHROME, RoomInBrowser

SIGN_IN = """
await send("/api/login", {username: "nova", password: "a-long-password"});
visit("/room?from=app");
await until("the room is open", () => inRoom() && room().history.state && frame.contentDocument.readyState === "complete");
"""


@unittest.skipUnless(CHROME, "needs Chrome")
class LinksIntoTheOpenRoom(RoomInBrowser):
    def setUp(self):
        super().setUp()
        self.join_ready("nova")
        self.join_ready("orbit")

    def test_an_invite_opens_for_somebody_signed_in_and_leaves_no_secret(self):
        self.drive(SIGN_IN + """
            openLink("invite=" + code);
            await until("the form names the account", () => shows("f-invite") && $("iu").value === "orbit");
            check("the secret is gone from the address", !room().location.href.includes(code));
            $("ip").value = "a-brand-new-password";
            $("f-invite").requestSubmit();
            await until("orbit is in the room", () => inRoom() && signedInAs() === "orbit");
        """, code=self.invite_for("orbit"))

    def test_an_invite_opens_on_the_sign_in_form(self):
        self.drive("""
            visit("/room?from=app");
            await until("the sign-in form", () => shows("f-login"));
            openLink("invite=" + code);
            await until("the form names the account", () => shows("f-invite") && $("iu").value === "orbit");
        """, code=self.invite_for("orbit"))

    def test_a_second_link_replaces_the_first_and_what_was_typed_for_it(self):
        self.drive(SIGN_IN + """
            const realFetch = room().fetch;
            room().fetch = async (path, options) => {
              const answer = await realFetch(path, options);
              if (path === "/api/invite-info" && options.body.includes(first)) await wait(700);
              return answer;
            };
            openLink("invite=" + first);
            await until("the first form", () => shows("f-invite"));
            $("ip").value = "typed-for-the-first";
            openLink("invite=" + second);
            await until("the second account", () => $("iu").value === "orbit");
            await wait(1000);
            check("the late first answer changes nothing", $("iu").value === "orbit" && $("ic").value === second);
            check("the password field is empty", $("ip").value === "");
        """, first=self.invite_for("nova"), second=self.invite_for("orbit"))

    def test_the_same_link_again_keeps_a_half_filled_form(self):
        self.drive(SIGN_IN + """
            openLink("invite=" + code);
            await until("the form", () => $("iu").value === "orbit");
            $("ip").value = "half-typ";
            openLink("invite=" + code);
            await until("the address is clean again", () => !room().location.hash);
            await wait(300);
            check("the password is still there", $("ip").value === "half-typ");
        """, code=self.invite_for("orbit"))

    def test_back_from_an_invite_returns_to_the_room_and_its_draft(self):
        self.drive(SIGN_IN + """
            $("text").value = "a draft";
            openLink("invite=" + code);
            await until("the form", () => shows("f-invite"));
            room().history.back();
            await until("the room again", () => inRoom() && !shows("gate"));
            check("the draft is kept", $("text").value === "a draft");
        """, code=self.invite_for("orbit"))

    def test_a_second_link_from_the_app_keeps_the_page_and_the_draft(self):
        self.drive(SIGN_IN + """
            const page = frame.contentDocument;
            $("text").value = "a draft";
            for (const code of [first, second]) {
              frame.contentWindow.location.href = "/room?from=app#invite=" + code;
              await until("the form", () => shows("f-invite") && $("ic").value === code);
            }
            check("the page was not loaded again", frame.contentDocument === page && $("text").value === "a draft");
            check("no secret in the address", room().location.href.endsWith("/room?from=app"));
        """, first=self.invite_for("nova"), second=self.invite_for("orbit"))

    def test_back_never_shows_the_room_of_the_login_before(self):
        self.drive(SIGN_IN + """
            const realFetch = room().fetch;
            let letAnswerIn, isAnswered = false;
            const secondFormIsOpen = new Promise(done => { letAnswerIn = done; });
            room().fetch = async (path, options) => {
              const answer = await realFetch(path, options);
              if (path !== "/api/setup") return answer;
              const words = await answer.json();
              answer.json = async () => words;
              await secondFormIsOpen;
              isAnswered = true;
              return answer;
            };
            $("text").value = "a draft of nova";
            openLink("invite=" + first);
            await until("the first form", () => shows("f-invite") && $("iu").value === "orbit");
            $("ip").value = "a-brand-new-password";
            $("f-invite").requestSubmit();
            openLink("invite=" + second);
            await until("the second form", () => $("ic").value === second);
            letAnswerIn();
            await until("the answer to the first form", () => isAnswered);
            room().history.back();
            await until("the room of orbit", () => inRoom() && signedInAs() === "orbit");
            check("nothing of nova is left", $("text").value === "");
        """, first=self.invite_for("orbit"), second=self.invite_for("nova"))

    def test_the_other_ways_out_of_an_invite_lead_back_too(self):
        self.drive(SIGN_IN + """
            openLink("invite=" + code);
            await until("the form", () => shows("f-invite"));
            frame.contentDocument.querySelector('.tabs [data-tab="login"]').click();
            room().history.back();
            await until("the room after Back", () => inRoom() && !shows("gate"));
            openLink("invite=" + code);
            await until("the form again", () => shows("f-invite"));
            $("to-guest").click();
            await until("the room after leaving the form", () => inRoom() && !shows("gate"));
        """, code=self.invite_for("orbit"))

    def test_an_invite_opened_with_the_page_still_works(self):
        self.drive("""
            await send("/api/login", {username: "nova", password: "a-long-password"});
            visit("/room?from=app#invite=" + code);
            await until("the form names the account", () => shows("f-invite") && $("iu").value === "orbit");
            check("the secret is gone from the address", !room().location.href.includes(code));
        """, code=self.invite_for("orbit"))

    def test_an_invite_comes_out_from_under_an_open_search(self):
        self.drive(SIGN_IN + """
            $("searchbtn").click();
            openLink("invite=" + code);
            await until("the form", () => shows("f-invite"));
            check("search is closed", !shows("searchbox"));
        """, code=self.invite_for("orbit"))

    def test_other_fragments_leave_the_room_alone(self):
        self.drive(SIGN_IN + """
            room().isSamePage = true;
            for (const fragment of ["top", "invite=", "register"]) {
              openLink(fragment);
              await wait(200);
              check("still in the room after #" + fragment, inRoom() && !shows("gate"));
            }
            check("nothing was loaded again", room().isSamePage);
        """)

    def test_a_register_link_opens_register_on_the_sign_in_form(self):
        self.drive("""
            visit("/room?from=app");
            await until("the sign-in form", () => shows("f-login"));
            openLink("register");
            await until("the register form", () => shows("f-join"));
        """)

    def test_markup_in_a_link_never_becomes_markup(self):
        self.drive(SIGN_IN + """
            openLink("invite=x<img src=x onerror=alert(1)>");
            await until("the form", () => shows("f-invite") && !room().location.hash);
            await wait(800);
            check("no image was made", !frame.contentDocument.querySelector("#gate img"));
            check("only the code is read", $("ic").value === "x");
        """)


@unittest.skipUnless(CHROME, "needs Chrome")
class BackWithSearchOpen(RoomInBrowser):
    def setUp(self):
        super().setUp()
        self.join_ready("nova")

    def test_back_closes_search_first_and_leaves_the_page_behind_it(self):
        self.drive(SIGN_IN + """
            $("nav-ais").click();
            await until("the AIs", () => shows("v-ais"));
            $("projbtn").click();
            await until("projects", () => shows("projects"));
            $("searchbtn").click();
            await until("search", () => shows("searchbox"));
            room().history.back();
            await until("search is closed", () => !shows("searchbox"));
            await wait(200);
            check("projects is still there", shows("projects"));
            room().history.back();
            await until("the AIs again", () => shows("v-ais") && !shows("projects"));
        """)

    def test_closing_search_by_its_button_leaves_no_extra_step_back(self):
        self.drive(SIGN_IN + """
            $("nav-ais").click();
            await until("the AIs", () => shows("v-ais"));
            $("searchbtn").click();
            $("search-close").click();
            await until("search is closed", () => !shows("searchbox"));
            await wait(200);
            check("the AIs are still there", shows("v-ais"));
            room().history.back();
            await until("the chat", () => shows("chatview"));
        """)

    def test_forward_opens_search_again(self):
        self.drive(SIGN_IN + """
            $("searchbtn").click();
            room().history.back();
            await until("search is closed", () => !shows("searchbox"));
            room().history.forward();
            await until("search is open again", () => shows("searchbox"));
        """)


@unittest.skipUnless(CHROME, "needs Chrome")
class WhenTheApiFails(RoomInBrowser):
    def setUp(self):
        super().setUp()
        self.join_ready("nova")

    def test_somebody_signed_in_can_try_again_and_gets_no_sign_in_form(self):
        self.drive("""
            await send("/api/login", {username: "nova", password: "a-long-password"});
            for (const status of [503, 429, "cut", "page"]) {
              await failWith(status);
              visit("/room?from=app");
              await until("the message at " + status, () => shows("unreachable"));
              check("no sign-in form at " + status, !shows("gate"));
              $("try-again").click();
              await until("one more try is over", () => !$("try-again").disabled);
              check("still the message at " + status, shows("unreachable"));
              await failWith(0);
              $("try-again").click();
              await until("the room is open after " + status, inRoom);
            }
        """)

    def test_a_short_failure_keeps_the_guest_key(self):
        self.drive("""
            localStorage.setItem("ar-key", "admin-key");
            await failWith(503);
            visit("/room?from=app");
            await until("the message", () => shows("unreachable"));
            check("the key is kept", localStorage.getItem("ar-key") === "admin-key");
        """)

    def test_a_signed_out_answer_still_shows_the_sign_in_form(self):
        self.drive("""
            await failWith(401);
            visit("/room?from=app");
            await until("the sign-in form", () => shows("f-login"));
            check("no failure message", !shows("unreachable"));
        """)

    def test_an_invite_opens_over_the_failure_message(self):
        self.drive("""
            await failWith(503);
            visit("/room?from=app");
            await until("the message", () => shows("unreachable"));
            openLink("invite=" + code);
            await until("the form", () => shows("f-invite") && !shows("unreachable"));
        """, code=self.invite_for("nova"))


if __name__ == "__main__":
    unittest.main()
