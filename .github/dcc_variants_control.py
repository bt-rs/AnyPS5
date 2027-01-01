from pathlib import Path
import re
import subprocess
import sys

SOURCE = Path("core/libs/prx/libSceAgcDriver/Graphics/src/ShaderResources.cpp")
ORIGINAL = SOURCE.read_text(encoding="utf-8")
CHANGES = {
    "one key per 256 bytes": [("DccReadKeyCount(chosenSurface, chosenBytes)", "DccKeyBytes(chosenBytes)"), ("DccReadKeyCount(memberSurface, memberBytes)", "DccKeyBytes(memberBytes)")],
    "no surface in the rejected span": [("            if (DccKeyLayout::Covers(resource, guestBytes)) span.surface = resource;\n", "")],
}


def run(label):
    build = subprocess.run([sys.executable, ".dcc-check/.github/dcc_check.py", "build"], capture_output=True, text=True)
    if build.returncode != 0:
        print(f"=== VARIANTS {label}: BUILD FAILED\n{build.stdout[-3000:]}{build.stderr[-1500:]}", flush=True)
        return False
    for name in ("agc_driver_image_table_variants", "agc_driver_image_table_variants_rejected_variant"):
        done = subprocess.run(["ctest", "--test-dir", "build", "-R", f"^{name}$", "-V", "--timeout", "120"], capture_output=True, text=True)
        lines = [re.sub(r"^\d+: ", "", line) for line in done.stdout.splitlines() if re.match(r"^\d+: ", line)]
        found = "No tests were found" not in done.stdout + done.stderr
        skipped = "***Skipped" in done.stdout
        print(f"=== VARIANTS {label} | {name}: {'NOT FOUND' if not found else 'skipped' if skipped else 'pass' if done.returncode == 0 else 'FAIL'} | {lines[-1][:330] if lines else ''}", flush=True)
    return True


good = run("as written")
for label, edits in CHANGES.items():
    text = ORIGINAL
    for old, new in edits:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    SOURCE.write_text(text, encoding="utf-8")
    good &= run(label)
sys.exit(not good)
