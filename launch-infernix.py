"""Start Infernix with a private authentication config in the container tmpfs."""

import json
import os
import signal
import sys
import tempfile


if __name__ == "__main__":
    key = os.environ.pop("VLLM_API_KEY")
    if not key:
        raise SystemExit("Infernix requires a nonempty upstream API key")

    os.umask(0o077)
    with tempfile.NamedTemporaryFile(mode="w", dir="/run/qwen4", suffix=".toml", delete=False) as config:
        config.write("api-key = " + json.dumps(key) + "\n")

    # Threads started before main must also leave these signals to Infernix's sigwait thread.
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
    binary = "/build-infernix/apps/infernix-serve"
    model, *options = sys.argv[1:]
    os.execv(binary, [binary, model, "--config", config.name, *options])
