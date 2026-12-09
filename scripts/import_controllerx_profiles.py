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
    catalogs: dict[str, dict] = {"z2m": {}, "zha": {}}
    for device in source["devices"]:
        for integration, profiles in catalogs.items():
            mappings = {
                controller["type"]: controller["default_mapping"][integration]
                for controller in device["controller_types"]
                if integration in controller["default_mapping"]
            }
            if mappings:
                profiles[device["id"]] = {
                    "name": device["title"],
                    "mappings": mappings,
                }

    if any("E2201" not in profiles for profiles in catalogs.values()):
        parser.error("Expected a complete ControllerX Zigbee2MQTT and ZHA catalog")

    output = Path(__file__).resolve().parents[1]
    output /= "custom_components/super_controller"
    for integration, filename in (
        ("z2m", "controllerx_profiles.json"),
        ("zha", "controllerx_zha_profiles.json"),
    ):
        (output / filename).write_text(
            json.dumps(
                {"source_commit": args.revision, "profiles": catalogs[integration]},
                indent=2,
                ensure_ascii=False,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
