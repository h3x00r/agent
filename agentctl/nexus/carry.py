"""What nexus --update repairs in a checkout that a later Nexus no longer takes as it is. The apply step (the code
that was just pulled) does it under the checkout's lock, before nexus --config and before the builds. It writes
one line for each change. A second run changes nothing.

- GROK_VERSION in .env that the grok image doesn't build (below 2.0.0, as grok 1.x that `nexus grok upgrade`
  pinned, or with a suffix): set to latest, so the build gets grok 2.x. xAI no longer ships grok 1.x.
- a "wrapper" key on a persona in personas.json (the grok wrapper, which Nexus no longer has): removed, the old
  file kept as personas.json.bak. The copies that nexus --config made, personas/NAME.wrapper.md, are deleted.

A GROK_VERSION exported in the shell is stronger than .env, and this step can't change it. When the image can't
build it, the step stops before it changes anything, and tells what to do.

Pitfalls (each pinned where named):
- "latest", "", a "v" before the version: kept, as the Dockerfile reads them (test_update.Carry.test_pins)
- personas.json that isn't valid: left alone, for nexus --config to name the problem (test_update.Carry.test_bad_json)
"""
import glob
import json
import os
import re

from agentctl.configtools import staging
from agentctl.core import dotenv
from agentctl.core.errors import NexusError
from agentctl.domain import flavour as flavours

PIN = "GROK_VERSION"


def unbuildable(value):
    """True if the grok image refuses VALUE as GROK_VERSION. It reads "" and "latest" as the newest, and drops one
    "v" before a version."""
    v = value.strip()
    v = v[1:] if v.startswith("v") else v
    return v not in ("", "latest") and not re.fullmatch(flavours.get("grok").version, v)


def run(a, say, env=os.environ):
    """Repair checkout A; SAY(line) for each change. NexusError for a pin exported in the shell."""
    if PIN in env and unbuildable(env[PIN]):
        raise NexusError("%s=%s is exported in this shell, and it is stronger than %s/.env. The grok image builds "
                         "only latest or %s. Unset it, then do nexus --update again"
                         % (PIN, env[PIN], a, flavours.get("grok").version_rule))
    try:
        pin(a, say)
        wrappers(a, say)
    finally:
        staging.cleanup()


def pin(a, say):
    f = os.path.join(a, ".env")
    old = dotenv.get(f, PIN)
    if not unbuildable(old):
        return
    s = staging.stage(f)
    staging.write(s, dotenv.updated(staging.read(f), PIN, "%s=latest" % PIN))
    staging.commit(s, f)
    say("nexus: %s=%s in %s is a grok that xAI no longer ships (the grok image builds 2.0.0 or later): set to "
        "latest, so the grok image gets grok 2.x" % (PIN, old, f))


def wrappers(a, say):
    from agentctl.adapters import personas_store
    j = os.path.join(a, personas_store.JSON)
    if os.path.isfile(j):
        try:
            data = json.loads(staging.read(j), object_pairs_hook=personas_store._no_twice)
        except (OSError, ValueError, personas_store.BadPersonasJson):
            data = None     # nexus --config names what is wrong with it
        ps = data.get("personas") if isinstance(data, dict) else None
        gone = [(n, r.pop("wrapper")) for n, r in ps.items()
                if isinstance(r, dict) and "wrapper" in r] if isinstance(ps, dict) else []
        if gone:
            s = staging.stage(j)
            staging.write(s, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
            bak = staging.bakname(j)
            staging.replace(s, j, backup=bak)
            for n, w in gone:
                say("nexus: %s: Nexus no longer has the grok wrapper; its key (%s) is out of %s (the old file is %s)"
                    % (n, w, j, bak))
    copies = sorted(glob.glob(os.path.join(a, "personas", "*.wrapper.md"))
                    + glob.glob(os.path.join(a, "personas", "*.wrapper.md.*")))
    for c in copies:
        os.unlink(c)
    if copies:
        say("nexus: deleted the copies of the wrapper files: %s" % " ".join(os.path.relpath(c, a) for c in copies))
