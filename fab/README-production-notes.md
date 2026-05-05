# STM32F411 Nucleo-Compatible PCB Production Notes

Generated outputs in this folder are for the current routed candidate PCB.

The current board was routed with Freerouting v2.2.2 in Docker and post-processed to chamfer simple 90-degree bends. See `../layout-review.md`.

Current manufacturing outputs:

- `gerbers-current/` - Gerber files for F.Cu, In1.Cu, In2.Cu, B.Cu, masks, silkscreen, and Edge.Cuts.
- `drill-current/` - Excellon drill file, drill map PDF, and drill report.
- `pos-current/Untitled-pos.csv` - component position file in mm.
- `pdf-current/Untitled-pcb.pdf` - multi-page PCB layer PDF.
- `Untitled-pcb-top.png` - 3D top-side preview.

Board summary:

- Board size: 70.0 mm x 82.0 mm.
- Stackup: 4 copper layers, 1.6 mm nominal thickness.
- Footprints: 70.
- Through vias: 312.
- Minimum drill in generated routing: 0.20 mm.
- Minimum track width reported by KiCad statistics: 0.12 mm.

Verification completed in this environment:

- KiCad connectivity API reports 0 unconnected items.
- Custom copper geometry check reports 0 different-net copper intersections.
- Custom copper geometry check reports 0 clearance violations below 0.10 mm.
- Front courtyard check reports 0 overlaps.
- Trace angle check reports 0 non-45-degree segments and 0 simple right-angle bends.
- Schematic ERC report has 0 errors; existing warnings are documented in `Untitled-erc.rpt`.
- Gerber, Excellon drill, position CSV, PCB PDF, and 3D preview export successfully.

Important limitation:

- Official `kicad-cli pcb drc` crashes in the current KiCad CLI environment with a Swift array-index error, including on a minimal empty board. Run full DRC in the KiCad GUI or a fixed KiCad CLI installation before sending this package to fabrication.
- Review USB-C connector footprint/mechanics, header pinout, power-current limits, clearances, courtyard collisions, silkscreen, and assembly orientation before release.
