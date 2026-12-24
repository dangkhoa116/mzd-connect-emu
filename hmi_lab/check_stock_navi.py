"""Exercise the navigation screens of the original GUI: compass, map card, next turn."""
from playwright.sync_api import expect

from check_stock_fm import open_gui
from check_stock_phone import run


def exercise(browser, url, artifacts):
    page, gui, wait, event = open_gui(browser, url)

    def navi(data, ok=True):
        response = page.request.post(url + "api/navi", data=data)
        assert response.ok == ok, response.text()
        return response.json()

    def screenshot(name):
        if artifacts:
            page.screenshot(path=artifacts / name)

    turn = {"type": "Far", "distance": 3000, "unit": "Meter", "streetName": "Test Street", "diriconID": 3}
    navi({"turn": turn}, ok=False)
    event("common", "Global.IntentHome")
    wait("system", "HomeScreen")
    event("system", "SelectNavigation")
    wait("emnavi", "Compass")
    expect(gui.get_by_text("---").first).to_be_visible()
    navi({"location": {"latitude": 10.8, "longitude": 106.7, "altitude": 9, "heading": "NE"}})
    expect(gui.get_by_text("106.7").first).to_be_visible(timeout=10000)
    page.wait_for_timeout(1500)
    screenshot("compass.png")
    print("PASS compass without a map card")

    navi({"card": "valid"})
    wait("emnavi", "NaviLoading")
    screenshot("loading.png")
    wait("emnavi", "Active")
    screenshot("active.png")
    print("PASS the map card starts the navigation")

    event("system", "SelectEntertainment")
    wait("fmradio", "NowPlaying")
    navi({"turn": turn})
    expect(gui.get_by_text("Test Street").first).to_be_visible(timeout=10000)
    page.wait_for_timeout(500)
    screenshot("next-turn.png")
    navi({"turn": {**turn, "type": "Now", "distance": 500}})
    navi({"turn": None})
    expect(gui.get_by_text("Test Street")).to_have_count(0, timeout=10000)
    event("system", "SelectNavigation")
    wait("emnavi", "Active")
    navi({"addressNotFound": True})
    wait("emnavi", "AddressNotFound")
    screenshot("address-not-found.png")
    event("common", "Global.Yes")
    wait("fmradio", "NowPlaying")
    navi({"card": "none"})
    event("system", "SelectNavigation")
    wait("emnavi", "Compass")
    print("PASS next turn over the radio, an unknown address and the card taken out")
    page.close()


if __name__ == "__main__":
    run(exercise, "--navi-test", __doc__)
