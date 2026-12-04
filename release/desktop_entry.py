import os
import sys

from market_pulse.desktop import main

if __name__ == "__main__":
    smoke_log = os.environ.get("MARKET_PULSE_SMOKE_LOG") if "--smoke-test" in sys.argv else None
    if smoke_log:
        with open(smoke_log, "w", encoding="utf-8", buffering=1) as stream:
            sys.stdout = sys.stderr = stream
            exit_code = main()
        raise SystemExit(exit_code)
    raise SystemExit(main())
