import json
import os
import plistlib
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIRST_PHONE_VERSION = (0, 7, 5)
IOS = "mobile/ios"
ANDROID = "mobile/android/app"


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def found(pattern, path):
    return re.search(pattern, read(path), re.M).group(1)


def picked_simulator(phones, sdk):
    devices = {f"com.apple.CoreSimulator.SimRuntime.{runtime}": [{"name": "iPad mini", "udid": "ipad"}, {"name": "iPhone 16", "udid": udid}]
               for runtime, udid in phones.items()}
    return subprocess.run([sys.executable, os.path.join(ROOT, IOS, "pick-simulator.py"), sdk],
                          input=json.dumps({"devices": devices}), capture_output=True, text=True)


def numbers(version):
    return tuple(int(part) for part in version.split("."))


class PhoneApps(unittest.TestCase):
    def setUp(self):
        self.android = found(r'^val roomVersion = "(.+)"$', f"{ANDROID}/build.gradle.kts")
        self.ios = found(r"^MARKETING_VERSION = (.+)$", f"{IOS}/Config.xcconfig")

    def test_both_apps_have_the_desktop_apps_version(self):
        desktop = numbers(json.loads(read("desktop/package.json"))["version"])
        self.assertEqual(numbers(self.android), max(desktop, FIRST_PHONE_VERSION))
        self.assertEqual(self.ios, self.android)

    def test_the_iphone_build_number_follows_the_version(self):
        major, minor, patch = numbers(self.ios)
        self.assertEqual(found(r"^CURRENT_PROJECT_VERSION = (.+)$", f"{IOS}/Config.xcconfig"), str(major * 10000 + minor * 100 + patch))

    def test_both_apps_start_in_the_same_room(self):
        android = found(r'DEFAULT_ROOM = "(.+)"', f"{ANDROID}/src/main/kotlin/xyz/drewgnr/agentroom/RoomRules.kt")
        self.assertEqual(found(r'defaultRoom = "(.+)"', f"{IOS}/AgentRoom/Rules/RoomRules.swift"), android)
        self.assertEqual("https://" + found(r'android:host="(.+)"', f"{ANDROID}/src/main/AndroidManifest.xml"), android)

    def test_android_asks_for_the_internet_and_nothing_else(self):
        manifest = read(f"{ANDROID}/src/main/AndroidManifest.xml")
        self.assertEqual(re.findall(r'uses-permission android:name="(.+)"', manifest), ["android.permission.INTERNET"])
        self.assertIn('android:allowBackup="false"', manifest)
        self.assertIn('android:usesCleartextTraffic="false"', manifest)

    def test_the_iphone_app_asks_for_nothing(self):
        with open(os.path.join(ROOT, IOS, "AgentRoom/Info.plist"), "rb") as f:
            info = plistlib.load(f)
        self.assertEqual([key for key in info if key.endswith("UsageDescription") or key == "NSAppTransportSecurity"], [])

    def test_every_swift_file_is_in_the_project(self):
        project = read(f"{IOS}/AgentRoom.xcodeproj/project.pbxproj")
        files = [name for _, _, names in os.walk(os.path.join(ROOT, IOS)) for name in names if name.endswith(".swift")]
        self.assertGreater(len(files), 5)
        self.assertEqual([name for name in files if f"/* {name} in Sources */ = " not in project], [])

    def test_the_about_page_keeps_the_credit(self):
        for path in (f"{ANDROID}/src/main/res/values/strings.xml", f"{IOS}/AgentRoom/SettingsViewController.swift"):
            self.assertIn("Based on Agent Room by Jacob Matthews", read(path))

    def test_the_iphone_tests_find_a_simulator_newer_than_the_sdk(self):
        phones = {"iOS-17-5": "old", "iOS-18-6": "newer", "iOS-26-0": "next", "tvOS-18-6": "television"}
        self.assertEqual(picked_simulator(phones, "18.5").stdout.strip(), "newer")
        self.assertEqual(picked_simulator({**phones, "iOS-18-10": "newest"}, "18.5").stdout.strip(), "newest")

    def test_the_iphone_tests_say_when_there_is_no_simulator(self):
        answer = picked_simulator({"iOS-17-5": "old"}, "18.5")
        self.assertNotEqual(answer.returncode, 0)
        self.assertIn("No iPhone simulator with iOS 18", answer.stderr)

    def test_the_workflow_pins_its_actions_by_commit(self):
        uses = re.findall(r"uses: (\S+)", read(".github/workflows/mobile.yml"))
        self.assertGreater(len(uses), 3)
        self.assertEqual([action for action in uses if not re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action)], [])
