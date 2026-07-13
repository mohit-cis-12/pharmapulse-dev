# Stemline – News Flash (Cowork skill)

Paste a breast-cancer news item → client-ready Menarini Stemline Oncology **News Flash**
(.docx + .pdf): branded banner, grey Index/Detailed News bars, gold program line, red headline,
blue italic CIS Commentary, yellow highlights, ▪/•/o bullets, live links.

## Install
Use the **Save skill** button on the `.skill`, or Settings ▸ Capabilities, or drop the
`stemline-news-flash/` folder into your skills directory.

## Use
Paste the news and say "make a Stemline News Flash from this."

## Manual run
`python3 scripts/build_newsflash.py examples/sample_gedatolisib.json "News Flash - Gedatolisib VIKTORIA-1"`
Requires python-docx + libreoffice. The banner asset must stay in `assets/`.
