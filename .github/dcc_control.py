import os
from pathlib import Path
import re
import subprocess
import sys

SOURCE = Path("core/libs/prx/libSceAgcDriver/tests/execution/DccKeysFirstWrite.cpp")
ANCHOR = "        if (!device) return VulkanTestSkipped;\n"
CASES = ["both cleared", "both eliminated", "part and whole", "cleared over a pending draw", "partly cleared first write"]
ENTRY = '''        if (const char* only = std::getenv("DCC_CONTROL")) {
            const int index = std::atoi(only);
            std::optional<GuestBlock> control;
            if (index == 4) {
                control.emplace(false);
                RunPartlyClearedFirstWrite(*device, control->Data());
            } else {
                control.emplace(false, false, LevelClearsBlockBytes);
                RunMipmappedLevelClears(*device, control->Data(), static_cast<LevelKeys>(index));
            }
            std::printf("control case %d passed\\n", index);
            return 0;
        }
'''

if sys.argv[1] == "patch":
    text = SOURCE.read_text(encoding="utf-8")
    assert text.count(ANCHOR) == 1
    SOURCE.write_text(text.replace(ANCHOR, ANCHOR + ENTRY), encoding="utf-8")
    raise SystemExit(0)

broken = 0
for off in (False, True):
    for index, case in enumerate(CASES):
        env = dict(os.environ, DCC_CONTROL=str(index))
        if off:
            env["APS5_NO_DCC_BLOCK_KEYS"] = "1"
        done = subprocess.run(["ctest", "--test-dir", "build", "-R", "^agc_driver_dcc_keys_first_write$", "--no-tests=error", "-V", "--timeout", "120"], env=env, capture_output=True, text=True)
        passed = done.returncode == 0 and f"control case {index} passed" in done.stdout
        lines = [re.sub(r"^\d+: ", "", line) for line in done.stdout.splitlines() if re.match(r"^\d+: ", line)]
        print(f"=== CONTROL fix {'off' if off else 'on '} | {case}: {'pass' if passed else 'FAIL'} | {lines[-1][:220] if lines else done.stdout[-200:]}", flush=True)
        broken += not off and not passed
sys.exit(broken != 0)
