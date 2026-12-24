"""Exercise Stock HMI FM and its favorites through the original GUI and an isolated test tuner."""
import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent


def wait_for_server(proc, log):
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        text = log.read_text(encoding="utf-8", errors="replace")
        match = re.search(r"^Stock HMI: (http://127\.0\.0\.1:\d+/)$", text, re.MULTILINE)
        if match:
            return match[1]
        if proc.poll() is not None:
            break
        time.sleep(.1)
    raise RuntimeError(f"Stock HMI did not start:\n{log.read_text(encoding='utf-8', errors='replace')}")


STATIONS = [
    {"frequency": 90.1, "stationName": "FM LAB A", "piCode": 4097,
     "genre": "News", "radioText": "RDS from fixture"},
    {"frequency": 104.5, "stationName": "FM LAB B", "piCode": 4098},
]


def open_gui(browser, url):
    page = browser.new_page(viewport={"width": 1240, "height": 820})
    page.goto(url)
    gui = page.frame_locator("#gui")

    def wait(app, context):
        page.wait_for_function("""([app, context]) => {
            const f = frames[0]?.framework;
            return f?.getCurrentApp() === app && f.getCurrCtxtId() === context && f.getInputEnabled();
        }""", arg=[app, context], timeout=18000)

    def event(app, name, params=None):
        gui.locator("body").evaluate(
            "(_, args) => framework.sendEventToMmui(...args)", [app, name, params])

    gui.get_by_text("I Agree", exact=True).click(timeout=30000)
    wait("system", "HomeScreen")
    event("system", "SelectEntertainment")
    wait("fmradio", "NowPlaying")
    return page, gui, wait, event


def exercise_favorites(browser, url, artifacts):
    page, gui, wait, event = open_gui(browser, url)

    def post(data):
        response = page.request.post(url + "api/fm", data=data)
        assert response.ok, response.text()

    def row(text):
        # A favorite in the list; the item that stores the playing station has a longer text.
        return gui.get_by_text(text, exact=True)

    def touch(text):
        # The list takes touches on a layer above its rows.
        expect(gui.locator(".WinkCtrl")).to_have_count(0, timeout=10000)
        row(text).click(force=True, timeout=5000)

    def screenshot(name):
        if artifacts:
            page.screenshot(path=artifacts / name)

    post({"stations": STATIONS})
    post({"frequency": 90.1})
    event("common", "Global.AddToFavorites")
    expect(gui.locator(".WinkCtrl")).to_be_visible()
    screenshot("favorite-added.png")
    expect(gui.locator(".WinkCtrl")).to_have_count(0, timeout=10000)

    event("fmradio", "SelectFavorites")
    wait("favorites", "FavoritesRadioTab")
    expect(row("FM LAB A")).to_be_visible()
    post({"frequency": 104.5})
    event("favorites", "SelectAddEditFavorite")
    wait("favorites", "AddEditFavoritesRadio")
    event("favorites", "SelectAddRadioCurrent")
    wait("favorites", "FavoritesRadioTab")
    expect(row("FM LAB B")).to_be_visible()
    screenshot("favorites.png")
    print("PASS favorites from the radio screen and from the list")

    touch("FM LAB A")
    wait("fmradio", "NowPlaying")
    assert page.request.get(url + "api/fm").json()["frequency"] == 90.1

    def order():
        a, b = (row(name).bounding_box()["y"] for name in ("FM LAB A", "FM LAB B"))
        return "AB" if a < b else "BA"

    event("fmradio", "SelectFavorites")
    wait("favorites", "FavoritesRadioTab")
    expect(row("FM LAB B")).to_be_visible()
    assert order() == "AB"
    event("favorites", "SelectAddEditFavorite")
    wait("favorites", "AddEditFavoritesRadio")
    event("favorites", "SelectMove")
    wait("favorites", "SelectFavoriteToMove")
    touch("FM LAB A")
    wait("favorites", "SelectPosition")
    # The commander carries the favorite: m is one click clockwise.
    gui.locator("body").press("m")
    gui.locator("body").press("Enter")
    wait("favorites", "FavoritesRadioTab")
    expect(row("FM LAB A")).to_be_visible()
    expect(row("FM LAB B")).to_be_visible()
    assert order() == "BA"

    event("favorites", "SelectAddEditFavorite")
    wait("favorites", "AddEditFavoritesRadio")
    event("favorites", "SelectDelete")
    wait("favorites", "SelectFavoriteToDelete")
    touch("FM LAB A")
    wait("favorites", "DeleteConfirmation")
    expect(gui.get_by_text("FM LAB A", exact=False).first).to_be_visible()
    screenshot("favorite-delete.png")
    event("favorites", "SelectDelete")
    wait("favorites", "FavoritesRadioTab")
    expect(row("FM LAB B")).to_be_visible()
    expect(row("FM LAB A")).to_have_count(0)
    print("PASS play, move and delete a favorite by touch and Commander")
    page.close()


def exercise_saved_favorites(browser, url):
    page, gui, wait, event = open_gui(browser, url)
    event("fmradio", "SelectFavorites")
    wait("favorites", "FavoritesRadioTab")
    expect(gui.get_by_text("FM LAB B", exact=True)).to_be_visible()
    print("PASS favorites after a restart of the backend")
    page.close()


def exercise_europe(browser, url, artifacts):
    page, gui, wait, event = open_gui(browser, url)

    def post(data, ok=True):
        response = page.request.post(url + "api/fm", data=data)
        assert response.ok == ok, response.text()
        return response.json()

    def screenshot(name):
        if artifacts:
            page.screenshot(path=artifacts / name)

    def tuned():
        return page.request.get(url + "api/fm").json()["frequency"]

    # One programme (0x1401) on two frequencies, its regional variant (0x1501) and another programme.
    def stations(*signals):
        plan = [(90.1, 0x1401, "LAB ONE"), (95.3, 0x1401, "LAB ONE"),
                (99.9, 0x1501, "LAB ONE R"), (104.5, 0x1402, "LAB TWO")]
        return {"stations": [{"frequency": f, "piCode": pi, "stationName": name, "signal": signal}
                             for (f, pi, name), signal in zip(plan, signals)]}

    post(stations(90, 60, 80, 100))
    post({"frequency": 90.1})
    post(stations(10, 60, 80, 100))
    assert tuned() == 90.1, "AF is off"
    event("fmradio", "SelectFMSettings")
    wait("fmradio", "Settings")
    event("fmradio", "TurnOnAF")
    event("fmradio", "TurnOnREG")
    event("common", "Global.GoBack")
    wait("fmradio", "NowPlaying")
    expect(gui.get_by_text("LAB ONE", exact=True).first).to_be_visible()
    assert tuned() == 95.3, "the exact PI code wins over the stronger regional variant"
    post(stations(10, 10, 80, 100))
    assert tuned() == 95.3, "REG keeps the programme of the region"
    event("fmradio", "SelectFMSettings")
    wait("fmradio", "Settings")
    event("fmradio", "TurnOffREG")
    event("common", "Global.GoBack")
    wait("fmradio", "NowPlaying")
    expect(gui.get_by_text("LAB ONE R", exact=True).first).to_be_visible()
    assert tuned() == 99.9
    screenshot("af-regional.png")
    print("PASS AF follows the programme, REG keeps out the regional variant")

    post({"announcement": True}, ok=False)
    event("fmradio", "SelectTrafficAlert")
    post({"announcement": True})
    wait("fmradio", "TADialogAudio")
    screenshot("traffic-announcement.png")
    post({"announcement": False})
    wait("fmradio", "NowPlaying")
    event("fmradio", "SelectSettings")
    wait("audiosettings", "SoundTab")
    post({"announcement": True})
    wait("fmradio", "TADialog")
    screenshot("traffic-announcement-settings.png")
    # The original GUI closes this dialog after ten seconds; the announcement goes on.
    wait("audiosettings", "SoundTab")
    assert page.request.get(url + "api/fm").json()["announcement"] is True
    post({"announcement": False})
    post({"announcement": True})
    wait("fmradio", "TADialog")
    gui.get_by_text("TA Off", exact=True).click(force=True, timeout=5000)
    wait("audiosettings", "SoundTab")
    snapshot = page.request.get(url + "api/fm").json()
    assert snapshot["settings"]["TA_SETTING"] == "OFF" and snapshot["announcement"] is False
    print("PASS traffic announcement over the radio and over Settings, its timeout and TA Off")
    page.close()


def exercise(browser, url, artifacts):
    page = browser.new_page(viewport={"width": 1240, "height": 820})
    messages = []
    page.on("websocket", lambda ws: ws.on("framereceived", lambda frame: messages.append(frame)))
    page.goto(url)
    gui = page.frame_locator("#gui")
    body = gui.locator("body")

    def wait(app, context):
        page.wait_for_function("""([app, context]) => {
            const f = frames[0]?.framework;
            return f?.getCurrentApp() === app && f.getCurrCtxtId() === context && f.getInputEnabled();
        }""", arg=[app, context], timeout=18000)

    def event(app, name, params=None):
        body.evaluate("(_, args) => framework.sendEventToMmui(...args)", [app, name, params])

    def post(data):
        response = page.request.post(url + "api/fm", data=data)
        assert response.ok, response.text()
        return response.json()

    def state():
        return page.request.get(url + "api/fm").json()

    def seen(fragment):
        return any(fragment in msg for msg in messages if isinstance(msg, str))

    gui.get_by_text("I Agree", exact=True).click(timeout=30000)
    wait("system", "HomeScreen")
    event("system", "SelectEntertainment")
    wait("fmradio", "NowPlaying")
    assert page.request.post(url + "api/fm", data={"frequency": 90.12}).status == 400
    post({"stations": STATIONS})
    assert post({"frequency": 90.1})["station"]["piCode"] == 4097
    expect(gui.get_by_text("FM LAB A", exact=False).first).to_be_visible()
    assert seen('"radioText":"RDS from fixture"')

    event("fmradio", "SelectSeekNext")
    expect(gui.get_by_text("FM LAB B", exact=False).first).to_be_visible()
    assert state()["frequency"] == 104.5
    assert seen('"operationMode":"SEEK_UP_MODE"')
    print("PASS station name, PI, RadioText over DBAPI and seek")

    event("fmradio", "SelectAutoMemory")
    wait("fmradio", "AutoMemory")
    expect(gui.get_by_text("Update Station List", exact=True)).to_be_visible()
    body.press("Enter")
    expect(gui.get_by_text("90.1", exact=True).first).to_be_visible(timeout=12000)
    assert state()["autoMemory"] == {"status": "AVAILABLE", "frequencies": [90.1, 104.5]}
    assert seen('"AutoMStatus":"UPDATING"') and seen('"autoMemoryList"')
    if artifacts:
        page.screenshot(path=artifacts / "auto-memory.png")
    event("fmradio", "SelectStationName", {"payload": {"FMStationData": {"FMFrequency": 90.1}}})
    wait("fmradio", "NowPlaying")
    expect(gui.get_by_text("FM LAB A", exact=False).first).to_be_visible()
    assert state()["frequency"] == 90.1
    print("PASS Auto Memory update by Commander and selecting a found station")

    post({"stations": []})
    expect(gui.get_by_text("FM LAB A", exact=False)).to_have_count(0)
    snapshot = state()
    assert snapshot["station"] is None and snapshot["frequency"] == 90.1
    post({"stations": STATIONS})
    expect(gui.get_by_text("FM LAB A", exact=False).first).to_be_visible()
    event("fmradio", "SelectSettings")
    wait("audiosettings", "SoundTab")
    post({"frequency": 104.5})
    page.wait_for_function("""
        frames[0].framework.common._displayedSbnId === 'fmradioStationsbnInfo'
    """, timeout=10000)
    assert seen('"msgId":"TimedSbn_StatusBarStationInfoAnalog"')
    if artifacts:
        page.screenshot(path=artifacts / "background-station.png")
    print("PASS loss and recovery at a fixed frequency, and background station notification")
    page.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--firmware-root", type=Path,
                        default=os.environ.get("CMU_FIRMWARE_ROOT"))
    parser.add_argument("--chromium", default=os.environ.get("CHROMIUM_PATH"))
    parser.add_argument("--artifacts", type=Path)
    parser.add_argument("--only", choices=["fm", "favorites", "europe"])
    args = parser.parse_args()
    if not args.firmware_root:
        parser.error("Supply --firmware-root or CMU_FIRMWARE_ROOT with the full ADR firmware.")
    if args.artifacts:
        args.artifacts.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="mzd-stock-fm-") as temp, sync_playwright() as p:
        private = Path(temp)

        @contextmanager
        def lab(state, *options):
            log = private / "backend.log"
            with log.open("wb") as output:
                proc = subprocess.Popen([
                    "node", str(HERE / "stock_lab.cjs"), "--firmware-root", str(args.firmware_root),
                    "--port", "0", "--state-dir", str(private / state), "--fm-test",
                    *options,
                ], stdout=output, stderr=subprocess.STDOUT)
                try:
                    yield wait_for_server(proc, log)
                finally:
                    proc.terminate()
                    proc.wait(timeout=10)

        browser = p.chromium.launch(headless=True, executable_path=args.chromium)
        try:
            if args.only in (None, "fm"):
                with lab("fm") as url:
                    exercise(browser, url, args.artifacts)
            if args.only in (None, "europe"):
                with lab("europe", "--test-region", "EU") as url:
                    exercise_europe(browser, url, args.artifacts)
            if args.only in (None, "favorites"):
                with lab("favorites") as url:
                    exercise_favorites(browser, url, args.artifacts)
                with lab("favorites") as url:
                    exercise_saved_favorites(browser, url)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
