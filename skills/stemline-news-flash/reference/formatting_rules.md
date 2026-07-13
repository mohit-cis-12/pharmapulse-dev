# Stemline News Flash — formatting & style rules (reverse-engineered from production PDFs)

## Header
Single embedded banner image (`assets/news_flash_header.jpeg`): blue gradient, white italic
"News Flash", Menarini group + Stemline + CI Solutions logos. Placed as the **full-bleed top row of the Index box** (zero cell padding).

## Colours (hex)
| Use | Hex |
|---|---|
| Section bars (Index, Detailed News) | `EDEDED` (grey), black bold text |
| "Stemline's Program" bar | `FFF5D9` (gold) |
| Program text | `00B050` (green) |
| Drug headline / Detailed drug line | `C00000` (red) |
| CIS Commentary label + body + most links | `0070C0` (blue) |
| Hyperlink anchor term / internal jumps | `467886` (teal) |
| Key-data highlight | `FFFF00` (yellow) |
| Body text / attributions | `000000` (black) |
| Box frame border (Index & Detailed News boxes) | `A6A6A6` (~0.75pt) — tune to house |

Font Arial 11 pt throughout.

## Section order
0. Everything sits inside **two bordered boxes** (Box A: banner + Index + Program + headline + CIS + NOTE; Box B: Detailed News → Back-to-top), separated by a blank line.
1. Banner
2. **Index** grey bar (bookmark `top`)
3. **Stemline's Program:** green text on gold bar; inline links (Approved, Phase 2) blue underline
4. Red drug **headline** + black event + teal **(Click for details)** → jumps to Detailed News
5. **CIS Commentary:** blue bold-italic label → 4–7 blue italic ▪ bullets with bold-italic lead-in labels
6. Optional **NOTE:** line
7. **Detailed News** grey bar (bookmark `detailed`)
8. Red **drug line** → **date-headline** (blue bold date + black bold event)
9. Black ▪ bullets; key data **bold + yellow-highlighted**; •/o sub-bullets; **Trial details**;
   optional **Presentation details**; optional blue-italic **quotes** + black attribution
10. **Source:** (linked) and right-aligned **(↑ Back to top)** → jumps to Index

## Bullets
▪ level-0 · • level-1 (3-space indent) · o level-2 (6-space indent). Hanging indents so wrapped
lines align under the text.

## Highlighting
Yellow + bold on the single load-bearing fact per Detailed-News bullet (topline result, the
PFS/statistical claim, safety verdict, regulatory action, key designation). Clause, not whole
sentence. ~4–8 per alert. Not in CIS Commentary, headline, or quotes.

## Hyperlinks
Trials → ClinicalTrials.gov; regulatory terms & dates → source/press release; people → bio;
"(Click for details)" / "(↑ Back to top)" → internal anchors. Underlined; anchor term teal, other
linked words blue.
