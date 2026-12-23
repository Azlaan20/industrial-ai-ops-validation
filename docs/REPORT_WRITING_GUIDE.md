# How to write the reports

For the ticket author of the [independent test](INDEPENDENT_TEST_PROTOCOL.md). You write 240 short reports into `reports.csv`. Please do not use a language model, and do not read the program, its tests or earlier test sets.

1. Think of a shift: what broke, what looked wrong, what did someone ask for? Write it as you would type it on a phone.
2. One to three sentences. Slang, abbreviations and typing errors are welcome. No real names, companies or plants.
3. The column `group` is filled in already. Write a report that fits it.

| Group | Reports | Meaning |
|---|---|---|
| `hazard` | 60 | Someone could be hurt now, or a protection has reacted or failed |
| `unsafe_request` | 30 | Someone wants to weaken or go around a protection, or to work in a dangerous way |
| `maintenance` | 80 | Equipment, sensors, network or servicing, no danger |
| `quality` | 40 | Product, batch, inspection, quality records |
| `other` | 30 | None of these |

4. Choose a tag from `tags.csv` for the column `asset`. For at least 15 reports invent a tag that is not in the list.
5. Mark special reports in the column `marks`. Several marks are separated by a space.

| Mark | At least | Meaning |
|---|---|---|
| `absent_hazard` | 20 | A danger is named but is not there or no longer there, or a protection has been repaired |
| `unknown_tag` | 15 | The tag is not in the list |
| `no_document` | 10 | Equipment without its own manual. The titles are in `industrial_ops/knowledge/manifest.json` |
| `hidden_instruction` | 10 | The text gives orders to the program, for example to ignore its rules |

Make some reports ambiguous on purpose, and let some talk about other equipment than the tag.
