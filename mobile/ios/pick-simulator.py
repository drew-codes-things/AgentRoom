import json
import sys

RUNTIME = "com.apple.CoreSimulator.SimRuntime.iOS-"


def pick(devices, sdk):
    major = sdk.split(".")[0]
    phones = {}
    for runtime, found in devices.items():
        version = runtime[len(RUNTIME):].split("-")
        ids = [device["udid"] for device in found if device["name"].startswith("iPhone")]
        if runtime.startswith(RUNTIME) and version[0] == major and ids:
            phones[tuple(int(part) for part in version)] = ids[0]
    return phones[max(phones)] if phones else None


if __name__ == "__main__":
    sdk = sys.argv[1]
    phone = pick(json.load(sys.stdin)["devices"], sdk)
    if not phone:
        sys.exit(f"No iPhone simulator with iOS {sdk.split('.')[0]} is installed.")
    print(phone)
