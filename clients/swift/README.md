# CloudSync: parked

An early Swift client. No application uses it. LYRA is independent and keeps its data on the device; connecting it is a separate decision that hasn't been made. The server refuses LYRA's sync (`0002_disconnect_lyra.sql`), so this package's test against a server can't pass and isn't part of any check. It also lacks the Python client's file support and restore detection.
