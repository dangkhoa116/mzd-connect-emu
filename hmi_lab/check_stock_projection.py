"""Exercise the CarPlay and Android Auto screens of the original GUI with a made-up phone."""
from playwright.sync_api import expect

from check_stock_fm import open_gui
from check_stock_phone import run


def exercise(browser, url, artifacts):
    page, gui, wait, event = open_gui(browser, url)

    def phone(data, ok=True):
        response = page.request.post(url + "api/projection", data=data)
        assert response.ok == ok, response.text()
        return response.json()

    def session():
        for _ in range(50):
            if page.request.get(url + "api/projection").json()["session"]:
                return
            page.wait_for_timeout(100)
        raise AssertionError("no session")

    def screenshot(name):
        if artifacts:
            page.wait_for_timeout(600)
            page.screenshot(path=artifacts / name)

    def button(text):
        gui.get_by_text(text, exact=True).first.click(force=True)

    event("common", "Global.IntentHome")
    wait("system", "HomeScreen")
    phone({"display": True}, ok=False)

    # CarPlay
    phone({"connect": {"kind": "carplay", "name": "Test iPhone"}})
    wait("carplay", "NoteOnUseData")
    expect(gui.get_by_text("Agree", exact=True).first).to_be_visible()
    screenshot("carplay-first.png")
    button("Agree")
    wait("system", "HomeScreen")
    session()
    screenshot("carplay-home.png")
    event("system", "SelectCarPlay")
    wait("carplay", "CarPlayUI")
    phone({"statusBar": False})
    screenshot("carplay-ui.png")
    phone({"statusBar": True})
    event("common", "Global.IntentHome")
    event("common", "Global.GoBack")
    page.wait_for_timeout(500)
    wait("carplay", "CarPlayUI")
    assert page.request.get(url + "api/projection").json()["keys"][-2:] == ["home", "back"]
    phone({"display": False})
    wait("system", "HomeScreen")
    print("PASS CarPlay: first dialog, session, keys to the phone and back to the car")

    event("system", "SelectEntertainment")
    wait("fmradio", "NowPlaying")
    phone({"play": True})
    phone({"display": True})
    wait("carplay", "CarPlayUI")
    phone({"fail": True})
    wait("carplay", "ErrorCondition")
    screenshot("carplay-error.png")
    event("common", "Global.Yes")
    wait("system", "HomeScreen")
    event("system", "SelectEntertainment")
    wait("fmradio", "NowPlaying")
    phone({"disconnect": True})
    phone({"connect": {"kind": "carplay", "name": "Test iPhone"}})
    session()
    phone({"display": True})
    wait("carplay", "CarPlayUI")
    phone({"disconnect": True})
    wait("system", "HomeScreen")
    print("PASS CarPlay: its sound, a dead phone, a known phone and the cable")

    # Android Auto
    phone({"connect": {"kind": "androidauto", "name": "Test Android"}})
    wait("androidauto", "NoteOnUseData")
    screenshot("androidauto-first.png")
    button("Disagree")
    wait("androidauto", "NoteOnUseAudio")
    button("OK")
    wait("system", "HomeScreen")
    assert page.request.get(url + "api/projection").json()["enabled"] is False
    phone({"disconnect": True})
    phone({"connect": {"kind": "androidauto", "name": "Other Android"}})
    wait("androidauto", "NoteOnUseData")
    button("Agree")
    wait("system", "HomeScreen")
    session()
    event("system", "SelectAndroidAuto")
    wait("androidauto", "AndroidAutoUI")
    phone({"display": False})
    wait("system", "HomeScreen")
    phone({"fail": True})
    wait("androidauto", "ErrorCondition_DNR")
    screenshot("androidauto-error.png")
    event("common", "Global.Yes")
    wait("system", "HomeScreen")
    print("PASS Android Auto: refusal, agreement, its screen and a dead phone")
    page.close()


if __name__ == "__main__":
    run(exercise, "--projection-test", __doc__)
