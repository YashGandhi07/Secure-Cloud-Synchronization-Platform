"""Many devices of one person, each often offline, whose replies get lost at random. Afterwards all must be identical and
every field any device ever wrote must still exist. Used against the local stack and against the deployed server."""
import random

from personal_cloud import CloudError, Offline


def storm(devices, steps: int, seed: int) -> dict:
    rng, written, lost, offline = random.Random(seed), set(), 0, 0
    real = [d._send for d in devices]

    def flaky(send):
        def f(method, path, *a, **kw):
            nonlocal lost, offline
            if rng.random() < 0.15:                              # never left the device
                offline += 1
                raise Offline()
            r = send(method, path, *a, **kw)
            if rng.random() < 0.15 and "/auth/" not in path:     # the server did it, the device never hears so
                lost += 1
                raise Offline()
            return r
        return f
    for d in devices:
        d._send = flaky(d._send)
    for step in range(steps):
        n = rng.randrange(len(devices))
        d, name = devices[n], f"item{rng.randrange(6)}"
        d.put(name, {**(d.get(name) or {}), f"d{n}s{step}": step})
        written.add((name, f"d{n}s{step}", step))
        if rng.random() < 0.2:
            d.put("gone", {"by": n}) if d.get("gone") is None else d.delete("gone")
        if rng.random() < 0.35:                                  # otherwise it stays offline and edits pile up
            try:
                d.sync()
            except CloudError as e:
                assert isinstance(e, Offline), e
    for d, send in zip(devices, real, strict=True):
        d._send = send
    for _ in range(3):
        for d in devices:
            d.sync()
    copies = [{n: d.get(n) for n in d.names()} for d in devices]
    assert all(c == copies[0] for c in copies), "devices disagree"
    assert all(d.pending() == 0 for d in devices)
    missing = [w for w in written if copies[0].get(w[0], {}).get(w[1]) != w[2]]
    assert not missing, f"{len(missing)} edits vanished"
    return {"devices": len(devices), "edits": len(written), "requests that never left": offline, "replies lost": lost}
