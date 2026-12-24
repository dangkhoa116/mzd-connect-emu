"""Exercise phone calls through the original GUI and the mock phone of the Stock HMI lab."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

from playwright.sync_api import expect, sync_playwright

from check_stock_fm import HERE, open_gui, wait_for_server


def exercise(browser, url, artifacts):
    page, gui, wait, event = open_gui(browser, url)

    def phone(data, ok=True):
        response = page.request.post(url + "api/phone", data=data)
        assert response.ok == ok, response.text()
        return response.json()

    def text(value):
        return gui.get_by_text(value, exact=True).first

    def touch(value):
        expect(gui.locator(".WinkCtrl")).to_have_count(0, timeout=10000)
        text(value).click(force=True, timeout=5000)

    def screenshot(name):
        if artifacts:
            page.screenshot(path=artifacts / name)

    phone({"answerMs": None})
    event("common", "Global.IntentHome")
    wait("system", "HomeScreen")
    event("system", "SelectCommunication")
    wait("system", "Communication")
    touch("Call History")
    wait("phone", "RecentCalls")
    expect(text("Anna Test")).to_be_visible(timeout=10000)
    expect(text("5550199")).to_be_visible()
    screenshot("call-history.png")
    touch("Anna Test")
    wait("phone", "ActiveCall")
    phone({"action": "answer"})
    expect(text("Active Call")).to_be_visible(timeout=10000)
    expect(text("Anna Test")).to_be_visible()
    screenshot("active-call.png")
    print("PASS call history over DBAPI and an outgoing call")

    phone({"action": "incoming", "number": "5550102"})
    wait("phone", "CallWaiting")
    expect(text("Binh Test")).to_be_visible(timeout=10000)
    screenshot("call-waiting.png")
    touch("Hold+Answer")
    wait("phone", "ActiveCall2")
    event("phone", "SelectSwitchCall")
    wait("phone", "ActiveCall1")
    event("phone", "SelectMergeCall")
    wait("phone", "ActiveCallMerged")
    screenshot("conference.png")
    event("phone", "SelectEndCall")
    wait("phone", "RecentCalls")
    print("PASS call waiting, hold, swap, conference and the end of the call")

    event("common", "Global.IntentHome")
    wait("system", "HomeScreen")
    phone({"action": "incoming", "number": "5550103"})
    wait("phone", "IncomingCall")
    expect(text("Chi Test")).to_be_visible(timeout=10000)
    screenshot("incoming-call.png")
    touch("Ignore")
    wait("system", "HomeScreen")
    assert phone({"answerMs": None})["missed"] == 1
    print("PASS an ignored call returns to Home and counts as missed")

    event("system", "SelectCommunication")
    wait("system", "Communication")
    event("system", "SelectPhone")
    wait("phone", "DialPad")
    for digit in "5550105":
        gui.locator(".DialPad2Ctrl .btn").filter(has_text=re.compile(f"^{digit}")).first.click(
            force=True, timeout=5000)
    screenshot("dial-pad.png")
    event("phone", "CallDialpadNumber")
    wait("phone", "ActiveCall")
    assert phone({"answerMs": None})["calls"][0]["number"] == "5550105"
    phone({"action": "answer"})
    event("phone", "SelectDtmfShow")
    wait("phone", "ActiveCallDTMF")
    event("phone", "SelectDtmfHide")
    wait("phone", "ActiveCall")
    event("phone", "SelectAddCall")
    wait("phone", "AddCall")
    event("phone", "SelectContacts")
    wait("phone", "ChoosePhoneContact")
    expect(text("Garage Test")).to_be_visible(timeout=10000)
    screenshot("contacts.png")
    touch("Binh Test")
    wait("phone", "NumberDisambiguation")
    touch("5550112")
    wait("phone", "ActiveCall2")
    phone({"action": "fail"})
    wait("phone", "ActiveCall")
    phone({"connected": False})
    page.wait_for_function("frames[0].framework.getCurrentApp() === 'system'", timeout=10000)
    phone({"action": "incoming", "number": "5550103"}, ok=False)
    print("PASS dial pad, keypad tones, a second call from the contacts and loss of the phone")
    page.close()


def run(exercise, flag, description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--firmware-root", default=os.environ.get("CMU_FIRMWARE_ROOT"))
    parser.add_argument("--chromium")
    parser.add_argument("--artifacts", type=Path)
    args = parser.parse_args()
    if args.artifacts:
        args.artifacts.mkdir(parents=True, exist_ok=True)
    command = ["node", str(HERE / "stock_lab.cjs"), "--port", "0", flag]
    if args.firmware_root:
        command += ["--firmware-root", args.firmware_root]
    with tempfile.TemporaryDirectory(prefix="mzd-stock-lab-") as private:
        log = Path(private) / "server.log"
        with log.open("w", encoding="utf-8") as stream:
            proc = subprocess.Popen(command + ["--state-dir", str(Path(private) / "state")],
                                    stdout=stream, stderr=subprocess.STDOUT)
        try:
            url = wait_for_server(proc, log)
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(executable_path=args.chromium)
                try:
                    exercise(browser, url, args.artifacts)
                finally:
                    browser.close()
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    run(exercise, "--phone-test", __doc__)
