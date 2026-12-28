# Design

## D1. Field notes

The prompt already has a list of notes, filled from `extraction_instructions`. The same list now holds, for each field, the format of its type, its description and its instructions. A field with none of these gets no line, so a schema of plain string fields gives the same notes as before.

The rule to copy values exactly as they appear stays, with one exception: a note that gives a format wins. Without the exception, the two would contradict each other for a price such as `$1,200.00` in a decimal field.

## D2. Types

Only types with an obvious way to write a value get a format. Sizes such as `decimal(10,2)` are ignored. Strings and unknown types get none, so a flow with an unusual type name keeps working.

An absent value stays null for every type. When "not listed" means "no", the description has to say so, because only the author of the schema knows that.
