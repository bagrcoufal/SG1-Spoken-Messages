"""Publish gate availability independently of long-running audio playback."""
from threading import Thread
from time import sleep


def start_heartbeat(status, request, languages=None):
    def heartbeat():
        last_error = None
        while True:
            try:
                state = status()
                payload = {"state": state}
                if languages and state in ("idle", "busy"):
                    supported = languages()
                    if supported is not None:
                        payload["languages"] = supported
                request("dispatch", payload)
                last_error = None
            except (OSError, ValueError, KeyError) as error:
                category = type(error).__name__
                if last_error != category:
                    print(f"Heartbeat failed ({category})", flush=True)
                last_error = category
            sleep(4)

    Thread(target=heartbeat, daemon=True, name="sg1-dispatch-heartbeat").start()
