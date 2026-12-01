#!/usr/bin/env python3
"""Bounded real-emulator UI smoke for the installed SHAI Vietnamese APK.

Usage: python3 vietnamese_lesson_smoke.py EVIDENCE_DIRECTORY
The caller must boot an ephemeral API 35 emulator and install the APK.
Only that emulator is used. No model, network, or spoken-audio service is used.
"""

import argparse
import json
import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path


PACKAGE = "org.tuuwanasavi.synthshai.vietnamese"
FIRST_LESSON = "L01 · Greetings and courtesy"
HOLD = "144 HOLD · Learning progress does not authorize actions."


def adb(*args, timeout=30, check=True, binary=False):
    return subprocess.run(["adb", *args], check=check, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, timeout=timeout, text=not binary)


def bounds(node):
    values = [int(x) for x in re.findall(r"-?\d+", node.get("bounds", ""))]
    if len(values) != 4 or values[2] <= values[0] or values[3] <= values[1]:
        return None
    return values


class Smoke:
    def __init__(self, evidence):
        self.evidence = evidence
        self.evidence.mkdir(parents=True, exist_ok=True)
        self.checks = []
        self.started = time.monotonic()

    def deadline(self):
        if time.monotonic() - self.started > 360:
            raise TimeoutError("UI smoke exceeded six-minute bound")

    def snapshot(self):
        self.deadline()
        last = None
        for _ in range(3):
            try:
                adb("shell", "uiautomator", "dump", "/sdcard/shai-vietnamese.xml", timeout=25)
                text = adb("exec-out", "cat", "/sdcard/shai-vietnamese.xml").stdout
                root = ET.fromstring(text)
                (self.evidence / "emulator-last.xml").write_text(text, encoding="utf-8")
                return root
            except (subprocess.SubprocessError, ET.ParseError) as error:
                last = error
                time.sleep(0.5)
        raise RuntimeError(f"Could not capture emulator UI: {last}")

    def node(self, root, text):
        return next((n for n in root.iter("node") if n.get("text") == text and bounds(n)), None)

    def scroll(self, root, down):
        candidates = [n for n in root.iter("node")
                      if n.get("package") == PACKAGE and n.get("scrollable") == "true" and bounds(n)]
        if not candidates:
            return False
        area = lambda n: (bounds(n)[2] - bounds(n)[0]) * (bounds(n)[3] - bounds(n)[1])
        left, top, right, bottom = bounds(max(candidates, key=area))
        x = (left + right) // 2
        high = int(top + (bottom - top) * 0.22)
        low = int(top + (bottom - top) * 0.80)
        start, end = (low, high) if down else (high, low)
        adb("shell", "input", "swipe", str(x), str(start), str(x), str(end), "350")
        time.sleep(0.25)
        return True

    def locate(self, text):
        # Start with a fresh snapshot; navigate from top to bottom if off-screen.
        root = self.snapshot()
        found = self.node(root, text)
        if found is not None:
            return root, found
        for down, count in [(False, 7), (True, 12)]:
            previous = None
            for _ in range(count):
                signature = ET.tostring(root)
                if signature == previous or not self.scroll(root, down):
                    break
                previous = signature
                root = self.snapshot()
                found = self.node(root, text)
                if found is not None:
                    return root, found
        raise AssertionError(f"Expected UI text not found: {text!r}")

    def expect(self, text):
        self.locate(text)
        print(f"Observed: {text}", flush=True)

    def click(self, text):
        root, node = self.locate(text)
        parents = {child: parent for parent in root.iter() for child in parent}
        target = node
        while target.get("clickable") != "true" and target in parents:
            target = parents[target]
        if target.get("clickable") != "true" or target.get("enabled") != "true" or not bounds(target):
            raise AssertionError(f"UI text is not inside an enabled clickable control: {text!r}")
        left, top, right, bottom = bounds(target)
        adb("shell", "input", "tap", str((left + right) // 2), str((top + bottom) // 2))
        time.sleep(0.35)

    def record(self, name):
        self.checks.append(name)
        print(f"PASS: {name}", flush=True)

    def capture(self, name):
        self.snapshot()
        picture = adb("exec-out", "screencap", "-p", binary=True).stdout
        (self.evidence / name).write_bytes(picture)

    def launch(self):
        result = adb("shell", "cmd", "package", "resolve-activity", "--brief", PACKAGE)
        component = next((x.strip() for x in reversed(result.stdout.splitlines()) if "/" in x), "")
        if not component.startswith(PACKAGE + "/"):
            raise RuntimeError(f"Could not resolve launcher for {PACKAGE}")
        launch = adb("shell", "am", "start", "-W", "-n", component)
        if "Error:" in launch.stdout or "Exception" in launch.stdout:
            raise RuntimeError(launch.stdout)
        time.sleep(1)

    def run(self):
        devices = adb("devices").stdout.splitlines()[1:]
        connected = [x.split()[0] for x in devices if x.strip().endswith("\tdevice")]
        if len(connected) != 1 or not connected[0].startswith("emulator-"):
            raise RuntimeError("Exactly one ephemeral emulator must be connected; no physical device is permitted")
        adb("shell", "cmd", "connectivity", "airplane-mode", "enable")
        adb("shell", "svc", "wifi", "disable")
        adb("shell", "svc", "data", "disable")
        if adb("shell", "settings", "get", "global", "airplane_mode_on").stdout.strip() != "1":
            raise AssertionError("Airplane mode was not enabled")
        if adb("shell", "settings", "get", "global", "wifi_on").stdout.strip() != "0":
            raise AssertionError("Wi-Fi was not disabled")
        adb("logcat", "-c")
        self.record("Emulator airplane mode enabled; Wi-Fi and mobile data disabled")
        self.launch()
        self.expect("Vietnamese offline lessons")
        self.expect(HOLD)
        self.expect(FIRST_LESSON)
        self.record("Actual APK launches into bundled lesson catalog with 144 HOLD")
        self.capture("catalog.png")
        self.click(FIRST_LESSON)
        self.expect("Phrase 1 of 10")
        self.expect("Xin chào.")
        self.expect("Hello.")
        self.record("First Vietnamese phrase and English translation render offline")
        self.capture("first-phrase.png")
        self.click("Next phrase")
        self.expect("Phrase 2 of 10")
        self.click("Previous")
        self.expect("Phrase 1 of 10")
        self.record("Phrase next/previous navigation works")
        self.click("Start lesson quiz")
        self.expect("Question 1 of 5")
        self.click("Reveal and skip")
        self.expect("Standard answer: Tôi tên là Mitchell.")
        self.expect("Question 1 of 5")
        self.record("Reveal displays answer and waits for explicit Next")
        self.click("Next question")
        self.expect("Question 2 of 5")
        self.record("Explicit Next advances quiz exactly one question")
        self.click("Stop quiz")
        self.expect("Phrase 1 of 10")
        self.click("All lessons")
        self.expect(FIRST_LESSON)
        self.record("Quiz can stop and return to phrases and catalog")
        self.click("Close lessons")
        self.launch()
        self.expect(FIRST_LESSON)
        self.expect(HOLD)
        self.record("Close and reopen restores the offline catalog")
        if not adb("shell", "pidof", PACKAGE).stdout.strip():
            raise AssertionError("App process is not running after restart")
        crash_log = adb("logcat", "-b", "crash", "-d").stdout
        (self.evidence / "emulator-crash-log.txt").write_text(crash_log, encoding="utf-8")
        if f"Process: {PACKAGE}" in crash_log:
            raise AssertionError("App crash appeared in emulator log")
        self.capture("emulator-last.png")
        self.record("No app crash recorded during smoke flow")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    smoke = Smoke(args.evidence)
    error = None
    try:
        smoke.run()
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        try:
            smoke.capture("emulator-last.png")
        except Exception:
            pass
    result = {"status": "FAIL" if error else "PASS", "package": PACKAGE,
              "environment": "Ephemeral Android emulator; not Mitch's physical phone",
              "checks": smoke.checks, "error": error,
              "elapsed_seconds": round(time.monotonic() - smoke.started, 1),
              "limits": "No speech playback, pronunciation grading, model inference, or physical-phone validation."}
    (args.evidence / "SMOKE_RESULT.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False), flush=True)
    if error:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
