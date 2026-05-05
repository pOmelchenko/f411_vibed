# Layout Review

Current status: routed candidate, pending official KiCad GUI DRC.

The routed PCB was checked with custom KiCad API geometry checks because `kicad-cli pcb drc` crashes in this local KiCad CLI environment.

Findings from the first routed pass:

- KiCad statistics reported `Min track clearance: 0.0000 mm`.
- Custom copper geometry check found hundreds of different-net copper intersections and clearance violations.
- Front courtyard check found multiple component placement overlaps.

After moving to a clean placement-only board, routing with Freerouting v2.2.2 in Docker, importing the SES back into KiCad, and chamfering simple 90-degree bends:

- KiCad connectivity API reports 0 unconnected items.
- Copper geometry check reports 0 different-net copper intersections.
- Copper geometry check reports 0 copper clearance violations below 0.10 mm.
- Front courtyard check reports 0 overlaps.
- Trace angle check reports 0 non-45-degree segments and 0 right-angle bends, using +/-2 degree tolerance and ignoring sub-0.05 mm numerical fragments.
- Remaining right-angle cases are T/junction topology cases, not simple 90-degree bends.

Conclusion:

- The original failed routed layout is preserved as `Untitled-routed-failed.kicad_pcb`.
- The current PCB is a routed candidate generated from `Untitled-placement-only.dsn` through Freerouting v2.2.2.
- The current custom checks pass, but official `kicad-cli pcb drc` still crashes in this local KiCad CLI environment with a Swift array-index error. Run DRC in KiCad GUI or a fixed KiCad CLI before production release.

Useful commands:

```sh
/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3 tools/check_pcb_connectivity.py
/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3 tools/check_pcb_geometry.py
/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3 tools/check_trace_angles.py
```
