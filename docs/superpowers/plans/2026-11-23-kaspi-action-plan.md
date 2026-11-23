# Action Plan from the Kaspi Research, 2026-11-23

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan item by item. Before starting an item, write a detailed plan for it (superpowers:writing-plans). This file sets the order and the reasons; it does not give code.

**Source.** Kaspi, Raviv & Tzur, "Detection of unusable bicycles in bike-sharing systems", *Omega* 65 (2016) 10–16, doi:10.1016/j.omega.2015.12.003. It was read from the authors' December 2015 preprint, because the published version is paywalled. The sources are listed at the end.

**Starting point.** PR #7 tested bounce-backs (Kaspi §5.3) and they came out NO-GO, at 1.14× random off the round. Staleness (our version of Kaspi §5.2) has scored below random at every reading. The gap round scores 93% pooled. Improvement-plan items A1 (collect again), A2 (held-out check) and A3 (blind field walk) are still open.

## What the paper changes for this project

1. **Our staleness score is not Kaspi's method.** Their core method updates each bike's chance of being unusable every time a rental passes over it. That needs bike and dock IDs on every trip, and we only have station counts. What we built is their §5.2 add-on: time without a rental at a station that still has bikes. That add-on only fires when *nothing* at a station gets rented. It is a whole-station detector, not a per-bike one.
2. **Lyon's label cannot score it.** Lyon's `num_vehicles_disabled` counts bikes the operator has already taken out of service, and those are what the dock gap catches. Staleness, bounce-backs and anything else derived from Kaspi target bikes the feed still calls *available*. Lyon labels those as fine. So these signals cannot do well on the Lyon backtest even if they work. The below-random readings are partly a scoring problem, not only a signal problem. The blind field walk is the only test that can see them.
3. **Our demand rate is built from its own outcome.** Kaspi assume the renter-arrival rate is known. We estimate it from observed rentals, so a station whose bikes are broken looks like a quiet station, and its expected demand drops. That is the very effect we are trying to detect.
4. **The evidence should depend on how many bikes are available.** In the paper, an idle spell means more at a station with one bike than at one with eight. Our score ignores the count.
5. **This project already goes further than the paper on evaluation.** The paper is simulation only: the operators they contacted had no ground truth. We score against a real published label and have a blind field walk ready. The README should say so.

## Global constraints (carried over)

- `velib/validate.py` stays the only module that reads `disabled_bikes` / `disabled_docks`.
- No look-ahead. Fix a choice before looking at the data that confirms it. The stop rule goes into `docs/validation-log.md` before the run.
- 1–4 Oct has now been used to choose and to confirm three times (round ordering, dark stations, bounce-backs). New signals choose on 1–4 Oct and confirm only on days A1 collects.
- Report lift over random beside every precision figure.

## To-do list

**K. Act on the paper**
- [ ] K1: Put Kaspi-type signals on the blind field walk *(do first, with A3)*
- [ ] K2: Estimate demand where the station's own bikes cannot suppress it
- [ ] K3: Test a "floor" signal, the count-level version of Kaspi's core idea *(decision needed after K1)*
- [ ] K4: Settle staleness (improvement-plan B2) with the paper's reading
- [ ] K5: Cite the paper and state what the project adds
- [ ] K6 *(optional)*: The dock-side mirror (Kaspi §5.4)

---

### K1: Put Kaspi-type signals on the blind field walk

Point 2 above means the field walk is the only way to test any of these signals. A3 already mixes ranked stations with random controls, and the sheet shows no scores.

- Extend `velib.fieldwork.build_walk` to take a third group: the top stations by staleness (and by K3's floor signal once it exists) that are **not** on the gap round. The sheet still shows no scores and no group names. The key records the groups.
- At each station the walker records what they find, bike by bike: flat tyre, broken chain, missing saddle, saddle turned backwards (the Paris riders' sign for a broken bike), dead e-bike battery, broken dock.
- `fieldwork.score_walk` reports the hit rate per group with its own random-control rate, and separately counts broken bikes that the feed was still showing as available. That last count is the blind spot neither Lyon nor the gap can see.
- Size: about 15 stations per group is one morning. Even that gives the project its first measure of the blind spot.
- Pass: decide the threshold and log it before the walk, for example "Kaspi group finds broken *available* bikes at ≥ 1.5× the control rate".

### K2: Estimate demand where the station's own bikes cannot suppress it

Point 3 above. Today `demand.estimate_rates` uses every clean interval with at least one bike, so broken bikes lower their own station's rate.

- Estimate each station-hour's rate only from intervals where the station had **more than a few bikes of that type**, such as ≥ 3, so one or two dead bikes cannot hold demand down. Keep mechanical and electric separate.
- For stations that rarely have that many bikes, shrink toward neighbouring stations in the same hour (within 400 m) rather than toward the whole network. `velib.geo.metres` gives the distance.
- Test: on a synthetic station whose last two bikes are never rented, the rate must match the rate set while it was full. Today it comes out lower.
- This is a prerequisite for K3 and K4. Log the change in rates on 1–4 Oct, without reading labels.

### K3: Test a "floor" signal, the count-level version of Kaspi's core idea *(decision needed after K1)*

The paper's evidence is "rentals passed this bike over". With counts alone, the nearest equivalent is a **floor**: a station whose count of one bike type keeps falling to the same small number (1–3) and stopping there, while K2 says renters keep arriving. If people come for bikes and leave the last two behind, those two are probably broken.

- Per station and type, over a look-back: the floor `m` (the lowest count reached, if reached more than once), the time spent at the floor, and the renters expected in that time from K2's rate.
- Score with the paper's §5.2 update, applied to the floor bikes only: P(the floor bikes are unusable) = 1 − (1 − p)·e^(−μt), with p the prior from the paper (0.01), or one fitted on 1–4 Oct without labels. Expected unusable = m × that chance.
- E-bikes need care: a dead battery is unusable but the feed may still count it as available. That is exactly the blind spot, and a good reason to run electric separately.
- Lyon can check only a proxy: whether floor bikes later turn into disabled ones within 6 hours. The bounce-back run showed that proxy mostly follows the daily cycle, so treat it as weak. The real gate is K1.
- **Decision needed:** build K3 only if the K1 walk shows that staleness-type stations do hold broken available bikes, or if you want it on the walk sheet from the start. It costs about the same as the bounce-back plan.

### K4: Settle staleness (improvement-plan B2) with the paper's reading

The paper suggests the reason staleness fails: it is a whole-station detector being scored as a per-bike one, on a label that cannot see its target.

- Re-point it at what §5.2 really detects: stations where nothing can be rented. Score it on Lyon against "station is out of service or dark within the next hour" (the feed has `is_renting` and our `dark` flag). That label is fair to it.
- If it predicts those, move it from the ranking into the station panel as "this station may have stopped renting". If not, drop it from the ranking for good, as B2 already allows.
- Either way, use K2's rates, and log the answer to B2.

### K5: Cite the paper and state what the project adds

- In the root README's method section and in `velib-explorer/README.md`: name the paper. Say that staleness is its §5.2 add-on and that the core method needs bike IDs the open feed lacks. Say that bounce-backs are its §5.3 and did not pass.
- Add one line on what is new here: the paper was tested only in simulation, and this project scores against a real published label (Lyon) and a blind field walk (Paris). No published method found works from open station counts alone.
- Link the validation-log entries for staleness and bounce-backs.

### K6 *(optional)*: The dock-side mirror (Kaspi §5.4)

The paper notes the same logic finds broken docks: returns that pass over an empty dock. With counts: a station that never fills its last one or two docks while riders return elsewhere nearby. The gap already catches docks the operator has marked broken; this would catch docks the feed still calls free. Only the field walk can check it. Leave it until K1 shows the blind spot is worth chasing.

## Suggested order

K5 now (docs only). K1 alongside A3, since it needs only staleness, which exists today. K2 next, because it is label-free and K3 and K4 need it. Then K4, which also closes B2. Decide on K3 after the walk. K6 last, if ever.

## Sources

- Preprint (archived): http://web.archive.org/web/20250106214238/https://www.talraviv.sites.tau.ac.il/_files/ugd/f40624_6f0fe42822e54395addbb22a374ceac2.pdf
- Record and citing works: https://ideas.repec.org/a/eee/jomega/v65y2016icp10-16.html
- Companion paper, Kaspi, Raviv & Tzur, *IISE Transactions* 49(2) (2017) 144–158, on how unusable bikes hurt service: https://ideas.repec.org/a/taf/uiiexx/v49y2017i2p144-158.html
- Zhou et al., *Reliability Engineering & System Safety* 229 (2023), cancelled rentals as availability evidence (not read in full, paywalled): https://ideas.repec.org/a/eee/reensy/v229y2023ics0951832022004616.html
- Citi Bike system data (drops trips under 60 s as false starts): https://citibikenyc.com/system-data
