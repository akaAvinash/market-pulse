# Arctic Blue visual specification
Reference: `design/arctic-blue-reference.png` (original approved image). Use its layout as reference, not a screenshot background. The expiry/lot size/prices in it are illustrative and must not be hardcoded. Main desktop panel ratio roughly 16:9; target 1180x700 logical px, minimum 900x560 with responsive stacking or scroll. Default size must not cover the entire desktop. DPI 100/125/150/200%.

| Token | Value |
|---|---|
| canvas | #07121F |
| surface | #0C1C2B |
| panel gradient | #172D43 to #0B1724 |
| secondary | #243D53 |
| border | #31506A |
| accent | #00B8FF |
| bright | #50DDFB |
| primary text | #F0F5FA |
| secondary text | #A9BCCD |
| muted | #7C91A6 |
| loss/error semantic | #FF777D |
| warning semantic | #F1BB66 |

Use mostly blue/black/grey; reserve red/amber for actual losses, stale and errors; avoid decorative gradients over text. Use readable +/- and up/down arrows plus labels (not color only). Typography Segoe UI, tabular numerals where possible, 12–14px labels, 24–30px index, 16–18px headings. 8px grid, 10–14px corner radii, subtle cyan outline and minimal glow. Use native keyboard navigation, visible focus, accessibility names, contrast checks, tooltips. Calls/puts use blue/slate distinction; selected ATM center blue; best candidates cyan border and crown plus CE/PE labels. Keep same composition: 3 top cards, left 65% chain, right 35% best options and calculator. No photo/AI image embedded in app.
