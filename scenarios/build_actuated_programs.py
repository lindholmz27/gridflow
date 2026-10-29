import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def build_actuated_programs(
    net_path: Path, out_path: Path, program_id: str = "actuated"
) -> list[str]:
    """Derive native actuated programs from the network's static phase plans."""
    programs: dict[str, list[ET.Element]] = {}
    for logic in ET.parse(net_path).getroot().findall("tlLogic"):
        programs.setdefault(logic.attrib["id"], []).append(logic)

    root = ET.Element("additional")
    for tls_id, logics in programs.items():
        static = [logic for logic in logics if logic.attrib.get("type") == "static"]
        if not static:
            raise ValueError(f"Traffic light '{tls_id}' has no static program to convert.")
        source = next((logic for logic in static if logic.get("programID") == "0"), static[0])
        logic = ET.SubElement(root, "tlLogic", {
            "id": tls_id, "programID": program_id, "type": "actuated",
            "offset": source.get("offset", "0"),
        })
        for phase in source.findall("phase"):
            attributes = dict(phase.attrib)
            duration = float(attributes["duration"])
            if any(color in "Gg" for color in attributes["state"]):
                min_dur = round(max(5, duration * 0.5))
                attributes["minDur"] = str(min_dur)
                attributes["maxDur"] = str(max(min_dur, round(duration * 1.5)))
            else:
                attributes["minDur"] = attributes["duration"]
                attributes["maxDur"] = attributes["duration"]
            ET.SubElement(logic, "phase", attributes)
    ET.indent(root)
    ET.ElementTree(root).write(out_path, encoding="utf-8", xml_declaration=True)
    return list(programs)


def main() -> int:
    parser = argparse.ArgumentParser(description="Build native SUMO actuated programs")
    parser.add_argument("--network", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        build_actuated_programs(args.network, args.out)
    except (OSError, ValueError, ET.ParseError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
