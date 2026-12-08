"""Convert the generated ControllerX devices.json to Super Controller profiles."""

import argparse
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("catalog", type=Path)
    parser.add_argument("revision", help="ControllerX source commit")
    args = parser.parse_args()
    source = json.loads(args.catalog.read_text(encoding="utf-8"))
    profiles = {}
    for device in source["devices"]:
        mappings = {
            controller["type"]: controller["default_mapping"]["z2m"]
            for controller in device["controller_types"]
            if "z2m" in controller["default_mapping"]
        }
        if not mappings:
            continue
        profiles[device["id"]] = {
            "name": device["title"],
            "mappings": mappings,
        }

    if not profiles or "E2201" not in profiles:
        parser.error("Expected a complete ControllerX Zigbee2MQTT catalog")

    output = Path(__file__).resolve().parents[1]
    output /= "custom_components/super_controller/controllerx_profiles.json"
    output.write_text(
        json.dumps(
            {"source_commit": args.revision, "profiles": profiles},
            indent=2,
            ensure_ascii=False,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
