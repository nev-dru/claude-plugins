"""Tells other services what happened to a hold. The notification service turns hold.ready into a message."""
import json
import os
import urllib.request

TOPIC = os.environ.get("EVENTS_URL", "http://events.library.example/holds")


def send(name: str, **facts) -> None:
    body = json.dumps({"event": name, **facts}).encode()
    urllib.request.urlopen(urllib.request.Request(TOPIC, data=body, headers={"Content-Type": "application/json"}), timeout=5)
