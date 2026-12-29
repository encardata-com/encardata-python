"""Keep a local copy in sync with Encar using the change feed (Pro plan).

Stores the last cursor in cursor.txt so a restart continues where it stopped.
"""

import json
import pathlib

from encardata import Encardata

state = pathlib.Path("cursor.txt")
cursor = int(state.read_text()) if state.exists() else None
client = Encardata()

for event in client.iter_changes(after=cursor, since=None if cursor else "2026-12-01T00:00:00Z", only_catalog=True, follow=True):
    print(event["type"], event["encar_id"], json.dumps(event.get("car") or {})[:80])
    state.write_text(str(event["cursor"]))
