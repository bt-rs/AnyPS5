import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import xml.etree.ElementTree as ElementTree

DRIVER = "core/libs/prx/libSceAgcDriver/tests"
EXECUTION = os.environ["EXECUTION_TESTS"].split(";")
OTHERS = os.environ["OTHER_TESTS"].split(";")


def base(path):
    name = PurePosixPath(str(path).replace("\\", "/")).name
    return name[:-4] if name.endswith(".exe") else name


def targets(build):
    wanted = {f"{DRIVER}/execution/{name}.cpp" for name in EXECUTION} | {f"{DRIVER}/{name}.cpp" for name in OTHERS}
    reply = build / ".cmake/api/v1/reply"
    found = {}
    for file in reply.glob("target-*.json"):
        target = json.loads(file.read_text(encoding="utf-8"))
        if target.get("type") != "EXECUTABLE":
            continue
        for source in target.get("sources", []):
            if source["path"] in wanted:
                found.setdefault(source["path"], set()).add(target["name"])
    for path in sorted(wanted - found.keys()):
        print(f"no target builds {path}", flush=True)
    names = sorted(set().union(*found.values()))
    print(f"{len(names)} test programs from {len(found)} of {len(wanted)} sources", flush=True)
    return names


def build_tests(build):
    names = set(targets(build))
    programs = {json.loads(file.read_text(encoding="utf-8")).get("name") for file in (build / ".cmake/api/v1/reply").glob("target-*.json") if json.loads(file.read_text(encoding="utf-8")).get("type") == "EXECUTABLE"}
    listing = json.loads(subprocess.run(["ctest", "--test-dir", str(build), "--show-only=json-v1"], capture_output=True, text=True, check=True).stdout)
    for test in listing["tests"]:
        used = {base(part.split("=", 1)[-1]) for part in test.get("command", [])} & programs
        if used & names:
            for extra in sorted(used - names):
                print(f"{test['name']} also runs {extra}", flush=True)
            names |= used
    failed = subprocess.run(["cmake", "--build", str(build), "--target", *sorted(names), "--", "-k", "0"]).returncode
    print(f"build exit {failed}", flush=True)
    return failed


def run_tests(build):
    names = set(targets(build))
    listing = json.loads(subprocess.run(["ctest", "--test-dir", str(build), "--show-only=json-v1"], capture_output=True, text=True, check=True).stdout)
    tests = [test["name"] for test in listing["tests"] if names & {base(part.split("=", 1)[-1]) for part in test.get("command", [])}]
    print(f"{len(tests)} tests selected", flush=True)
    pattern = "^(" + "|".join(re.escape(name) for name in tests) + ")$"
    log, xml = Path("ctest.log").resolve(), Path("ctest.xml").resolve()
    code = subprocess.run(["ctest", "--test-dir", str(build), "-R", pattern, "--no-tests=error", "--output-on-failure", "--timeout", "240",
                           "--parallel", "4", "--output-log", str(log), "--output-junit", str(xml)]).returncode
    states = {"run": [], "fail": [], "notrun": [], "disabled": []}
    for case in ElementTree.parse(xml).getroot().iter("testcase"):
        states.setdefault(case.get("status", "?"), []).append(case.get("name"))
    print("=== RESULT " + ", ".join(f"{state} {len(cases)}" for state, cases in states.items()), flush=True)
    for state in ("fail", "notrun"):
        for name in sorted(states[state]):
            print(f"=== {state} {name}", flush=True)
    return code


def validate_tests(build):
    names = set(targets(build))
    listing = json.loads(subprocess.run(["ctest", "--test-dir", str(build), "--show-only=json-v1"], capture_output=True, text=True, check=True).stdout)
    tests = [test["name"] for test in listing["tests"] if names & {base(part.split("=", 1)[-1]) for part in test.get("command", [])}]
    pattern = "^(" + "|".join(re.escape(name) for name in tests) + ")$"
    env = dict(os.environ, VK_INSTANCE_LAYERS="VK_LAYER_KHRONOS_validation", VK_LOADER_DEBUG="layer", ANYPS5_NO_SHADER_CACHE="1", ANYPS5_REQUIRE_VULKAN="1")
    log, xml = Path("validation.log").resolve(), Path("validation.xml").resolve()
    with open(log, "wb") as out:
        subprocess.run(["ctest", "--test-dir", str(build), "-R", pattern, "--no-tests=error", "-V", "--timeout", "900", "--parallel", "4", "--output-junit", str(xml)], env=env, stdout=out, stderr=subprocess.STDOUT)
    status = {case.get("name"): case.get("status") for case in ElementTree.parse(xml).getroot().iter("testcase")}
    index, result = {}, {name: {"status": state, "inserted": 0, "missing": 0, "errors": 0, "vuids": {}} for name, state in status.items()}
    with open(log, encoding="utf-8", errors="replace") as lines:
        for line in lines:
            start = re.match(r"^\s+Start\s+(\d+): (\S+)", line)
            if start:
                index[start[1]] = start[2]
                continue
            output = re.match(r"^(\d+): (.*)", line)
            if not output or output[1] not in index or index[output[1]] not in result:
                continue
            entry, text = result[index[output[1]]], output[2]
            entry["inserted"] += 'Insert instance layer "VK_LAYER_KHRONOS_validation"' in text
            entry["missing"] += "was not found but was requested by env var VK_INSTANCE_LAYERS" in text
            entry["errors"] += "Validation Error" in text
            for vuid in set(re.findall(r"\b(?:VUID|UNASSIGNED|SYNC)-[\w-]+", text)):
                entry["vuids"][vuid] = entry["vuids"].get(vuid, 0) + 1
    Path("validation.json").write_text(json.dumps(result, indent=1, sort_keys=True))
    states = list(status.values())
    print("=== VALIDATION " + ", ".join(f"{state} {states.count(state)}" for state in sorted(set(states))), flush=True)
    print(f"=== layer inserted in {sum(entry['inserted'] > 0 for entry in result.values())} tests, missing in {sum(entry['missing'] > 0 for entry in result.values())}", flush=True)
    for vuid in sorted({vuid for entry in result.values() for vuid in entry["vuids"]}):
        print(f"=== {vuid}: {sum(vuid in entry['vuids'] for entry in result.values())} tests", flush=True)
    loaded = sum(entry["inserted"] > 0 for entry in result.values())
    missing = sum(entry["missing"] > 0 for entry in result.values())
    return 0 if loaded and not missing else 1


if __name__ == "__main__":
    sys.exit({"build": build_tests, "test": run_tests, "validate": validate_tests}[sys.argv[1]](Path("build")))
