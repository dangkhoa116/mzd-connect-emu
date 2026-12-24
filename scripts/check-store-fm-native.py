#!/usr/bin/env python3
"""Exercise the Store FM watcher in a disposable native ARM guest."""
import argparse
import asyncio
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import stat
import struct
import subprocess
import sys
import wave

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
from native_mcp.runtime import NativeSession, load_profile  # noqa: E402

WATCHER = Path("addons/fm-toggle/payload/radio-toggle.sh")
HANDLER = WATCHER.with_name("radio-toggle-handler.sh")
PHASE_SECONDS = 5
AGENT_CASE = b"""        store_fm)
            case "$a" in
                setup|state|on|off|FM|USB|BTA|CPMedia|source-stop|logs)
                    [ -z "$b$c$extra" ] || rc=2
                    if [ "$rc" -eq 0 ]; then
                        /bin/sh /tmp/store-fm-guest.sh "$a" >"$reply" 2>"$error" || rc=$?
                    fi
                    ;;
                *) rc=2 ;;
            esac
            ;;
"""


def replace(archive, entries, transform):
    """Rewrite the two boot scripts and add private probe files to a newc archive."""
    data = gzip.decompress(archive)
    result = bytearray()
    pos = 0
    inode = 0
    seen = set()

    def write(fields, name, body):
        result.extend(b"070701" + b"".join(f"{n:08x}".encode() for n in fields))
        result.extend(name + b"\0")
        result.extend(b"\0" * (-len(result) % 4))
        result.extend(body)
        result.extend(b"\0" * (-len(result) % 4))

    while data[pos:pos + 6] == b"070701":
        fields = [int(data[pos + 6 + i * 8:pos + 14 + i * 8], 16) for i in range(13)]
        header_end = pos + 110 + fields[11]
        name = data[pos + 110:header_end - 1]
        start = (header_end + 3) & ~3
        end = (start + fields[6] + 3) & ~3
        if name == b"TRAILER!!!":
            if seen != transform.keys():
                raise ValueError("Missing expected software-system boot scripts")
            for filename, contents in entries.items():
                inode += 1
                write([inode, stat.S_IFREG | 0o644, 0, 0, 1, 0, len(contents), 0, 0, 0, 0,
                       len(filename) + 1, 0], filename, contents)
            result.extend(data[pos:])
            return gzip.compress(result, mtime=0)
        inode = max(inode, fields[0])
        if name in transform:
            old, new = transform[name]
            body = data[start:start + fields[6]]
            if body.count(old) != 1:
                raise ValueError(f"Unexpected boot script format: {name!r}")
            body = body.replace(old, new)
            fields[6] = len(body)
            write(fields, name, body)
            seen.add(name)
        elif name in entries:
            raise ValueError(f"Probe file already present: {name!r}")
        else:
            result.extend(data[pos:end])
        pos = end
    raise ValueError("Expected a complete gzip-compressed newc archive")


def prepare(args):
    cfg = load_profile(args.profile)
    if not all(cfg.get(key) is True for key in ("agent_control", "lab_audio_mixer_prepared")):
        raise ValueError("Prepare a software-system profile with agent control and stock audio mixer")
    cfg.pop("state_dir", None)
    cfg.pop("_profile", None)
    cfg["audio_capture"] = True

    watcher, handler = ((args.store_root / path).read_bytes() for path in (WATCHER, HANDLER))
    assets = {b"store-fm-watcher": watcher, b"store-fm-handler": handler}
    for filename in ("guest.sh", "focus.lua"):
        assets[("store-fm-" + filename).encode()] = (REPO / "examples" / ("lab-store-fm-" + filename)).read_bytes()
    # Fit the fixed guest files into the tmpfs the existing boot script sets up.
    # The boot logs and agent share no dependency on a working HMI or USB mount.
    assets[b"store-fm-tone.wav"] = (args.out / "tone.wav").read_bytes()
    launcher = args.out / "store-fm-user"
    subprocess.run([args.arm_cc, "-O2", "-static", "-s", "-Wall", "-Wextra",
                    str(REPO / "examples" / "lab-store-fm-user.c"), "-o", str(launcher)], check=True)
    assets[b"store-fm-user"] = launcher.read_bytes()
    marker = b"for name in libjciuiasystem-intro-fix.so"
    copies = b"".join(b"/busybox cp /" + name + b" /newroot/tmp/" + name + b" || exit 1\n" for name in assets)
    case = b'        *) rc=2; echo \'Unsupported control operation\''
    mutations = {b"emu-virt-init": (marker, copies + marker),
                 b"emu-agent-control": (case, AGENT_CASE + case)}
    archive = Path(cfg["initrd"]).read_bytes()
    initrd = args.out / "initrd.gz"
    initrd.write_bytes(replace(archive, assets, mutations))
    cfg["initrd"] = str(initrd)
    profile = args.out / "profile.json"
    profile.write_text(json.dumps(cfg, indent=2) + "\n")
    return profile, {path.name: hashlib.sha256(content).hexdigest()
                     for path, content in ((WATCHER, watcher), (HANDLER, handler))}


def create_tone(path):
    import math
    # Exactly 44 cycles per 100 ms keeps the waveform continuous at block boundaries.
    block = b"".join(struct.pack("<h", round(5000 * math.sin(2 * math.pi * 440 * n / 22050)))
                     for n in range(2205))
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
        output.writeframes(block * 600)


def measure(capture, positions):
    with wave.open(str(capture), "rb") as wav:
        stride = wav.getnchannels() * wav.getsampwidth()
        data_start = capture.stat().st_size - wav.getnframes() * stride
        frames = [(max(0, byte - data_start)) // stride for byte in positions]
    analyzer = runpy.run_path(str(REPO / "scripts" / "check-audio-tones.py"))["analyze"]
    levels = analyzer(capture, start_frame=frames[0], end_frame=frames[1])["windows"]
    tone = [window["amplitude_pcm16"]["media"] for window in levels]
    return {"frames": frames, "windows": len(tone),
            "audible_windows_440_hz": sum(level >= 500 for level in tone),
            "peak_440_hz_pcm16": max(tone, default=0)}


def validate(result, capture):
    for source, case in result["cases"].items():
        if "off_bytes" not in case or "trace" not in case:
            continue
        before = case["on_pcm"] = measure(capture, case.pop("on_bytes"))
        after = case["off_pcm"] = measure(capture, case.pop("off_bytes"))
        lost = bool(re.search(r"^FOCUS (lost|temporarilyLost)$", case["trace"], re.MULTILINE))
        pulse = bool(re.search(r"OFF pulse #[0-9]+ on FM .*radio lost the focus", case["trace"]))
        if source == "FM":
            restored = case.get("reselected_bytes")
            if restored:
                case["reselected_pcm"] = measure(capture, case.pop("reselected_bytes"))
            case["passed"] = (before["audible_windows_440_hz"] >= 15 and pulse and lost
                              and after["audible_windows_440_hz"] == 0
                              and case.get("reselected_pcm", {}).get("audible_windows_440_hz", 0) >= 15)
        else:
            hands_off = bool(re.search(r"HANDS-OFF:.*\." + re.escape(source) + r"\.", case["trace"]))
            case["passed"] = (before["audible_windows_440_hz"] >= 15 and hands_off and not lost
                              and after["audible_windows_440_hz"] >= 15)


async def run(args, profile, hashes):
    session = NativeSession()
    os.environ["CMU_NATIVE_RUNS"] = str(args.out / "runs")
    result = {"store_payload_sha256": hashes, "cases": {}}
    try:
        await session.start(profile, seconds=360)
        result["run"] = str(session.output)
        await session.wait("agent_ready", timeout=100)
        print(f"Guest ready: {session.output}", flush=True)
        capture = session.output / "guest" / "audio0.wav"

        async def guest(action):
            return (await session.guest("store_fm", action, timeout=12)).decode()

        async def expect_mode(action, mode, timeout=8):
            deadline = asyncio.get_running_loop().time() + timeout
            while True:
                response = await guest(action)
                if f'cb741(true,"{mode}")' in response:
                    return response.strip()
                if asyncio.get_running_loop().time() >= deadline:
                    raise RuntimeError(f"Unexpected Store response for {action}: {response!r}")
                await asyncio.sleep(0.5)

        async def phase():
            # The QEMU WAV backend writes PCM16 stereo. Its current size is a
            # capture cursor even when the guest stream itself becomes idle.
            start = capture.stat().st_size
            await asyncio.sleep(PHASE_SECONDS)
            return [start, capture.stat().st_size]

        async def start_source(source):
            await guest(source)
            deadline = asyncio.get_running_loop().time() + 15
            while True:
                trace = await guest("logs")
                if re.search(r"^FOCUS gained$", trace, re.MULTILINE):
                    return
                if asyncio.get_running_loop().time() >= deadline or "Error resuming:" in trace:
                    raise RuntimeError(f"{source} never gained focus:\n{trace}")
                await asyncio.sleep(0.25)

        result["setup"] = await guest("setup")
        try:
            await expect_mode("state", "on", timeout=20)
            deadline = asyncio.get_running_loop().time() + 40
            while "audioMgr ready" not in await guest("logs"):
                if asyncio.get_running_loop().time() >= deadline:
                    raise RuntimeError("The original AudioManager did not become ready")
                await asyncio.sleep(0.5)
        except RuntimeError:
            result["startup_trace"] = await guest("logs")
            raise
        for source in args.sources:
            case = result["cases"][source] = {}
            try:
                await expect_mode("on", "on")
                await start_source(source)
                await asyncio.sleep(1)
                case["on_bytes"] = await phase()
                case["off_reply"] = await expect_mode("off", "off")
                await asyncio.sleep(4)
                case["off_bytes"] = await phase()
                case["off_state"] = await expect_mode("state", "off")
                case["trace"] = await guest("logs")
                case["on_reply"] = await expect_mode("on", "on")
                await guest("source-stop")
                # Allow the watcher to observe the reset before the next case.
                await asyncio.sleep(2)
                if source == "FM":
                    await start_source(source)
                    await asyncio.sleep(1)
                    case["reselected_bytes"] = await phase()
                    case["reselected_trace"] = await guest("logs")
                    await guest("source-stop")
                print(f"{source} finished", flush=True)
            except Exception:
                try:
                    case["failure_trace"] = await guest("logs")
                except Exception as exc:
                    case["log_error"] = str(exc)
                raise
    finally:
        try:
            await session.stop()
            if result["cases"]:
                validate(result, capture)
        finally:
            (args.out / "report.json").write_text(json.dumps(result, indent=2) + "\n")

    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", required=True, type=Path)
    parser.add_argument("--store-root", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="New private output directory")
    parser.add_argument("--arm-cc", default="arm-linux-gnueabi-gcc")
    parser.add_argument("--sources", nargs="+", default=["FM", "USB", "BTA", "CPMedia"],
                        choices=["FM", "USB", "BTA", "CPMedia"])
    args = parser.parse_args()
    if len(args.sources) != len(set(args.sources)):
        parser.error("Each source may be specified once")
    args.out = args.out.resolve()
    args.out.mkdir(parents=True)
    create_tone(args.out / "tone.wav")
    profile, hashes = prepare(args)
    result = asyncio.run(run(args, profile, hashes))
    for source, case in result["cases"].items():
        print(f"{source}: {'PASS' if case['passed'] else 'FAIL'}")
    print(args.out / "report.json")
    if not all(case["passed"] for case in result["cases"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
