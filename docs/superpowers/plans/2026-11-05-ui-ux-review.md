# UI/UX Review and Plan, 2026-11-05

> **For agentic workers:** this file is a review and an ordered backlog, not a step-by-step plan. Before you build an item, write its plan (superpowers:writing-plans), and use superpowers:test-driven-development where the item has logic. Items marked *decision needed* wait for Fred.

**How this was reviewed.** All five pages were run locally against the data in the repository (Paris poll of 04 Oct 21:10) and captured at 1440 × 950 with headless Chromium. The captures are in `docs/images/`. One flagged station, Choiseul – Quatre Septembre, was opened to review the station panel. Nothing was tested on a phone or with a screen reader. Those checks are listed as items below.

**What already works.** Keep these as they are:
- **Headlines that answer the question.** Each page opens with one plain sentence, for example "9 stations to visit, with 103 unaccounted docks between them." The scope sits in small grey type on the right.
- **The dock strip.** Drawing a station as its row of docks is the app's best idea. It reads at a glance and needs no legend once learned.
- **"Why it is flagged."** The three cards show the rule's own arithmetic. A mechanic can see why the app sent them.
- **Honesty in the interface.** "The feed cannot say what is wrong with a flagged dock", "at most", "at least": the uncertainty is stated where the number is.
- **A calm palette.** Colour appears only where it carries meaning.

---

## Status, 2026-11-05

Done on branch `ui-ux-pass`: U1–U18 and U20. Open: **U19** (French), which waits on Fred's decision.

- **U1.** `ui.freshness` drives a badge on every page that reads collected data. The archives carry their dates in the scope instead. `collection_panel` was deleted, not restored: the badge covers its status, and a hosted app cannot run a collector. `python3 -m velib.poller start|stop|status` remains.
- **U2, U3.** A station opens in place of the round, from the map or from a round row, with "← Back to the round". The day chart sits under the map at full width. The map's view no longer moves between reruns.
- **U4.** The rule is "at least [5] unaccounted docks, held for [3] minutes" (`detect.flagged`). The suspicion line and the weight moved into "Advanced (analysts)" and are off by default, pending B1.
- **U5.** Unaccounted cells are hatched, and flagged map circles get a dark ring. `test_themes` checks ok against fault under simulated deuteranopia and protanopia (ΔE ≥ 15).
- **U11.** The round can be ordered as a walk (nearest neighbour, `geo.walking_order`) and downloaded as a printable sheet with a "fixed / nothing found" box per stop. Recording those marks in the app is still to do, with A3.
- **U14.** "Longest empty" and "Longest full" are new columns (`rebalance.station_table`). The averages are still computed.
- **U18.** On screens under 640 px the round comes before the map. Checked at 390 px wide in headless Chromium. Not checked on a real phone.
- **U20.** The token passed AA already. Streamlit was fading captions to 60% opacity, which brought them to about 2.6:1. The stylesheet resets the opacity, and a test keeps it reset.

The screenshots in `docs/images/` were re-captured after the changes.

## Findings, by priority

### P1: would mislead someone, or hides something important

**U1. Nothing says the data is a month old.** The detector shows "Follow latest" switched on and a poll of 04 Oct 21:10, while today is 5 Nov. Nothing on the page says the data is not live. The sidebar box that used to show collector status (`ui.collection_panel`) is no longer called from any page, so it went with the redesign. A mechanic would trust a stale round.
→ Add a freshness badge to every page header, such as "Live · 40 s ago" in green, "Delayed · 12 min" in amber, or "Not live · last poll 32 days ago" in red. Drive it from the newest snapshot timestamp. On the detector, when the data is more than about 10 minutes old, rename "Follow latest" to "Latest collected poll". Decide whether `collection_panel` comes back in the sidebar or is deleted.

**U2. Clicking a station seems to do nothing.** The station panel opens **below the map and below the whole round**, about 1,000 px down. On a 950 px screen the click has no visible effect. In the capture, the map also zoomed out after the click, losing the area the user was looking at.
→ Open the panel where the eye already is. Either replace the round column with the panel and add a "← Back to round" link, or scroll the panel into view when it opens. Keep the map's view state across reruns, by giving pydeck a stable key or storing the last view in session state.

**U3. You cannot click the round.** The round is the page's main list, but it is static HTML (`ui.round_list_html`). To open a station you have to find its circle on the map.
→ Make each round row select its station, using the same state as a map click, and highlight the row of the station that is selected.

**U4. The sidebar controls speak the model's language, not the mechanic's.** The sidebar shows "Suspicion threshold 0.75", "Gap held for at least (polls) 3" and "Weight on the dock gap 1.00". The useful sentence sits underneath in light grey: "flagged with at least 5 unaccounted docks". The weight slider is also misleading at present, because its two terms are on different scales (improvement plan, B1).
→ Lead with the rule in plain words: "Flag a station with **at least [5] unaccounted docks** for **[3] minutes**". Use a number input for docks, not a 0–1 slider. Move the suspicion threshold and the weight into an "Advanced (analysts)" expander, or remove the weight until B1 is settled.

**U5. Red against green carries the main meaning, which colour-blind users may miss.** The dock strip, the map and the day chart depend on red (unaccounted) against green (mechanical bike). About 8% of men have red–green colour blindness.
→ Give unaccounted docks a second cue that is not colour: a diagonal hatch or a × in the strip and the "Why" card, and a ring or a dark outline on the map. Check the theme with a deuteranopia simulator, and add the check to `tests/test_themes.py` as a minimum ΔE between the `ok` and `fault` colours under simulation.

### P2: friction, or numbers that look inconsistent

**U6. The validation headline and the table disagree.** The headline says 92% and the table directly below says 0.91. They come from two different backtest series: the lede uses the orderings run, the table the cut-off run.
→ Take both from one series, or name the series in the lede. Write figures one way throughout the page: as percentages (91%), not 0.91 in one place and 91% in another.

**U7. The poll slider is wasted space when following.** While "Follow latest" is on, a full-width disabled slider takes a row.
→ While following, show only the timestamp and the freshness badge (U1). Show the slider only when the toggle is off.

**U8. The station panel has jargon and conflicting counts.**
- The header says "1259 polls" (today), while the Suspicion card says "held 4819 polls · needs 3" (the whole history). The two numbers look like they contradict each other.
- "Suspicion 100% · bar 75%" and "docks 100% · silence 0%" are model terms.
- "Held a bike all day, at most: 0" is hard to parse as a headline statistic.

→ Write the card as "Unaccounted for **since at least 02 Oct** (needs 3 min)", and drop the poll counts. Rename "bar" to "flag line". Move "Held a bike all day" into the chart legend, or remove it.

**U9. The day chart looks different from the rest of the app.** Its labels are monospaced ("Each row is one dock slot, not a numbered dock") while the app uses IBM Plex Sans. Plotly's modebar (camera, zoom, pan …) floats over the legend. The amber "unaccounted" and the red "flagged" are hard to tell apart.
→ Set the chart font to the app font in `ui.chart`, turn off the modebar (`config={"displayModeBar": False}`), and give the two states clearly different lightness, or use a hatch for "flagged".

**U10. The dock-strip legend sits after the round, not before it.** It appears below the ninth station, so anyone new reads nine strips before learning the code.
→ Put a one-line legend under the "Round" heading.

**U11. The round cannot leave the office.** The round is ordered by gap, but a mechanic walks a route. The only export is a CSV of the full ranking at the bottom of the page.
→ Add "Share round" (print view, PDF or link), and a walking order as an option. A nearest-neighbour route over the flagged stations is enough. Later, a "visited / fixed / nothing found" mark per station would feed the field validation (improvement plan, A3).

**U12. Problem stations: the map draws attention to the healthy stations.** The circles are sized by capacity, so large green stations dominate and overlap. The ramp ends at "21% or more", the headline uses a 25% line, and the sidebar filter is a different 25% ("reporting for at least this share of the period").
→ Size the circles by time empty or full, or fade and shrink stations below the line. End the ramp at the line the headline uses. Rename the filter to "Hide stations that reported less than [25]% of the time".

**U13. Historical analysis compares 134 days with 3 days, side by side.** The summary table puts the 2020–21 lockdown period next to a 3.4-day log with no visible warning. The Empty and Full charts sit next to each other on different y-scales (0–12% and 0–3.5%).
→ Put a one-line caveat under the headline: "2020–21 was lockdown; 2026 is 3 days. Read the shape, not the level." Either share the y-axis or label each chart's maximum clearly.

**U14. Rebalancing: the table's headers are cut off and its spells are ambiguous.** The header "Empty or fu…" is truncated. "Empty spell" and "Full spell" do not say whether they are the longest spell, a typical one, or a total. The hour chart does not mark the worst hour that the headline names (05:00).
→ Set column widths or shorten the labels ("Either %"). Rename the spells to "Longest empty" and "Longest full". Add a vertical marker at the worst hour.

### P3: polish and reach

**U15. The navigation mixes two audiences.** Detector and Rebalancing are for operations. Validation, Historical and Problem stations are for analysis.
→ Group the pages with `st.navigation({"Operations": [...], "Analysis": [...]})`.

**U16. Streamlit's own chrome shows.** "Deploy" and the ⋮ menu appear top right.
→ Set `[client] toolbarMode = "viewer"` in both `config.toml` files. `test_config` keeps the two files equal.

**U17. The legends are not direct.** The validation chart has four series with the legend at the bottom.
→ Label each line at its right-hand end and drop the legend. The "Random stations" line could become a shaded band.

**U18. Phones are untested.** Mechanics will open the round on a phone. *Check:* open each page at 390 px wide. *Likely fix:* on narrow screens, put the round first and the map under it.

**U19. Language** *(decision needed)*. The users are Paris maintenance staff, but the interface is in English. Decide whether a French version is in scope. If so, move UI strings into one module first, so they can be translated.

**U20. Contrast of secondary text.** Captions such as "Flagged stations, most unaccounted docks first." and the sidebar notes are light grey on light grey. Check them against WCAG AA (4.5:1). If any fails, darken the theme's `muted` token, and test it in `tests/test_themes.py`.

---

## Suggested order

1. **U1, U2, U3.** They change whether the detector can be trusted and used. They are mostly in `views/detector.py` and `ui.round_list_html`.
2. **U4, U7, U10.** The sidebar and the header strip, in the same file.
3. **U6, U8, U9.** Copy and chart consistency. These are small.
4. **U5 and U20,** with the tests in `tests/test_themes.py`.
5. **U12, U13, U14.** One pass over the analysis pages.
6. **U15, U16, U17.** Polish.
7. **U11, U18, U19** need a decision first, or are larger than the rest.

After each step, re-capture the screenshots in `docs/images/` so the README matches the app.
