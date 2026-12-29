# Design

## Context

A `DoclingDocument` holds all text of a page. Each item has a content layer: `body`, or `furniture` for page headers and footers. Exports to Markdown, HTML and plain text write only the `body` layer. DocTags and DocLang write both, but the chunker then skips `furniture`.

For HTML input, Docling also puts navigation, the page footer and all text before the first heading into `furniture`.

## Decisions

### D1. Move the items into the body before the export

When `keep_page_headers_footers` is `true`, every `furniture` item gets the `body` layer right after the conversion. All exports and the chunker then treat it like other text, in reading order. The label (`page_footer`) stays.

*Rejected:* passing `included_content_layers` to each export. DocTags and DocLang exports have no such parameter, and the chunker would still skip the text of a DocLang document.

### D2. Off by default

A long contract repeats its page number and title on every page, and a web page repeats its menu. In search this is noise. An invoice or a form is often one page, and its last line can be the one that matters. Only the user knows which kind of document a flow reads.

Leaving text out should still be visible, so `docling_library` logs the number of lines.

### D3. docling-serve: build the text from the JSON result

The server has no option for page headers and footers. When the setting is on, the adapter also asks for the `json` format, loads it as a `DoclingDocument`, applies D1 and exports the primary content and the additional formats itself. A `content_json` column appears only if the flow asked for it.

If the server returns no usable JSON, the document fails with a message that names the setting. Falling back to the server's Markdown would drop the text that the user asked to keep.

The adapter does not log a number when the setting is off. That would need the JSON result for every document.

`image_export_mode` applies to the primary Markdown content. Additional formats use image placeholders when the setting is on.

## Risks

- **Repeated footers in search** when the setting is on for long documents. The documentation says when to use it.
