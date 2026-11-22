# Branding Options — Argon Design Study

Five distinct project name and logo proposals for the open-data bike-share maintenance & analysis app (`velib-explorer`), created for ESILV's SUSI *Bike Sharing Evolution* project (Autumn 2026).

Every option avoids Vélib', Smovengo, and City of Paris trademarks, draws its colour palette directly from `velib-explorer/velib/themes.py` (`zinc`, `graphite`, `nocturne`, `signal`, `papier`), and encodes the core visual vocabulary of the application: the **135° red diagonal hatch** for unaccounted docks (`dock gap = capacity − bikes − free docks`), the **mechanic's morning round**, and the **60-second GBFS telemetry cadence**.

---

## Summary Table

| # | Name | Direction | Theme Pairing (`themes.py`) | Files |
|---|---|---|---|---|
| **1** | **DockGap** | Literal / Technical | `zinc` (light) · `graphite` (dark) | [`option-1.svg`](option-1.svg) · [`option-1-dark.svg`](option-1-dark.svg) |
| **2** | **La Tournée** | Parisian / French | `papier` (light) · `nocturne` (dark) | [`option-2.svg`](option-2.svg) · [`option-2-dark.svg`](option-2-dark.svg) |
| **3** | **Fantôme** | Playful / Depot Mascot | `zinc` + `signal` (light) · `signal` (dark) | [`option-3.svg`](option-3.svg) · [`option-3-dark.svg`](option-3-dark.svg) |
| **4** | **Alibi** | Data-Detective / Forensic | `zinc` (light) · `nocturne` (dark) | [`option-4.svg`](option-4.svg) · [`option-4-dark.svg`](option-4-dark.svg) |
| **5** | **C−B−F** | Minimal Wordmark / Algebraic | `zinc` (light) · `graphite` (dark) | [`option-5.svg`](option-5.svg) · [`option-5-dark.svg`](option-5-dark.svg) |

---

## 1. DockGap — *Literal / Technical*

- **Name**: **DockGap**
- **Tagline**: *Find the broken bikes before the riders do, from `capacity − bikes − free`.*
- **Idea behind name and mark**:
  - **Name**: Names the exact invariant the detector computes every minute (`dock gap = capacity − bikes − free docks`), which reached 93% precision on the 24-moment Lyon backtest and beat a blended staleness score by 13% more disabled bikes per round.
  - **Mark**: Turns the app's signature `.vstrip` dock strip component (`velib/themes.py`) into a five-dock engineering diagram under a `C − B − F` capacity bar: one green mechanical bike (`m`), one blue electric bike (`e`), one hollow outlined free dock (`f`), and two red-hatched unaccounted docks (`u`) displaced downward into a fault callout bracket (`Δ ≥ 5 DOCKS · 3 MIN`). The 45°/135° diagonal hatch makes the fault slots readable without telling red from green.
- **Colours (hex)** (`zinc` light / `graphite` dark):
  - `#1C2B33` / `#ECEEF0` — Deep Slate Ink / Graphite Text
  - `#FFFFFF` / `#15171B` — Card Surface
  - `#3C8D4E` / `#4FD08A` — Mechanical Bike Green (`ok`)
  - `#2F74B5` / `#7DB9FF` — Electric Bike Blue (`note` / `accent`)
  - `#C7372F` / `#F0685C` — Unaccounted Dock Hatch Red (`fault`)
  - `#56656C` / `#8D939D` — Free Dock Outline & Telemetry Muted (`muted`)
- **One honest weakness**: Naming the whole app after `dock gap` spotlights the broken-bike detector so strongly that the rebalancing van page and the 2020–21 vs 2026 empty/full historical analysis feel like secondary add-ons.

---

## 2. La Tournée — *Parisian / French*

- **Name**: **La Tournée**
- **Tagline**: *La tournée du matin pour les stations en panne — the morning mechanic's round across central Paris.*
- **Idea behind name and mark**:
  - **Name**: In French workshop and logistics usage, *la tournée* is the daily dispatch circuit — covering both the mechanic's morning walking/cargo-bike round and the rebalancing van's station run. It feels unmistakably Parisian and operational without touching any Vélib', Smovengo, or City of Paris trademark.
  - **Mark**: Redraws the 20-arrondissement escargot spiral of Paris (crossed by a subtle blue curve of the Seine) as a single continuous bottle-green walking-route polyline connecting station stops across the 1st–11th arrondissements, culminating in the detector's signature map marker: **a red hatched circle inside a dark outer ring, sized by its unaccounted docks**.
- **Colours (hex)** (`papier` light / `nocturne` dark):
  - `#FBF9F4` / `#141C1A` — Warm Paper / Nocturne Control-Room Surface
  - `#1C1B18` / `#EAEDE8` — Editorial Press Ink
  - `#0F6B50` / `#40E0A0` — Bottle-Green / Mint Route Line (`accent`)
  - `#1F8259` / `#2B9E73` — Healthy Station Stop (`ok` / `calm`)
  - `#C4432B` / `#F2614F` — Flagged Station Beacon (`fault`)
  - `#B8791A` / `#E7B53F` — Rebalancing Van Caution Node (`caution`)
  - `#3566B8` / `#6FB4FF` — Seine River Arc (`note`)
- **One honest weakness**: Non-French speakers may drop the acute accent (*La Tournee*) or read it as a tourist cycling route rather than a maintenance & validation tool, and the Paris-centric mark underplays that validation happens on Lyon.

---

## 3. Fantôme — *Playful / Depot Mascot*

- **Name**: **Fantôme**
- **Tagline**: *Chasing the ghost bikes hiding in the public feed.*
- **Idea behind name and mark**:
  - **Name**: When `capacity − bikes − free docks ≥ 5`, bikes or docks have vanished from public availability while still occupying physical space at the station — *vélos fantômes* (ghost bikes in the feed).
  - **Mark**: A bold depot-signage badge where a ghost silhouette (with five dock-slot teeth along its bottom hem) houses a geometric bicycle. Its two wheels double as the ghost's wide eyes: the left wheel is a healthy live green ring, while the right wheel is a "ghosted" dashed red fault wheel filled with the 135° hatch and a 15mm open-end mechanic's wrench bite at its hub.
- **Colours (hex)** (`zinc` + `signal` light / `signal` dark):
  - `#191918` / `#0F0F0E` — Depot Sign Charcoal (`surface` / `ground`)
  - `#F3F1E7` / `#FFFFFF` — Chalk Stencil White (`text`)
  - `#FFD21F` — Hazard Depot Yellow (`accent`)
  - `#FF5240` / `#C7372F` — Fault Coral Red (`fault`)
  - `#5FD37A` / `#3C8D4E` — Live Wheel Green (`ok`)
- **One honest weakness**: In urban cycling advocacy, "ghost bike" (*vélo fantôme*) also refers to white roadside memorial bicycles, and a characterful mascot can feel slightly too playful next to academic backtest tables and statsmodels outputs.

---

## 4. Alibi — *Data-Detective / Forensic*

- **Name**: **Alibi**
- **Tagline**: *Every dock accounted for — or flagged when its story doesn't add up.*
- **Idea behind name and mark**:
  - **Name**: Every dock at a healthy station has an alibi: it either holds a rentable bike or stands free. When five or more docks do neither for three consecutive 60-second polls, the station's numbers fail to add up. The name also speaks directly to the **Analysis** group (cross-examining the detector on Lyon's ground truth and generating blind field-walk sheets for Paris).
  - **Mark**: A circular forensic loupe / radar reticle centered over a row of station telemetry bars. Outside the lens, the green, blue, and hollow dock bars look ordinary; inside the crosshairs, the magnified center dock is exposed as a 135° red-hatched fault gap under three crimson poll indicators (`3 polls · 60s`).
- **Colours (hex)** (`zinc` light / `nocturne` dark):
  - `#FFFFFF` / `#141C1A` — Forensic Card / Nocturne Surface
  - `#1C2B33` / `#EAEDE8` — Reticle & Monospace Ink
  - `#3C8D4E` / `#40E0A0` — Mint Telemetry Ring & Live Signal (`ok` / `accent`)
  - `#C7372F` / `#F2614F` — Anomaly Hatch Crimson (`fault`)
  - `#2F74B5` / `#6FB4FF` — Electric Dock Signal (`note`)
  - `#56656C` / `#93A09A` — Muted Grid & Caption (`muted`)
- **One honest weakness**: "Alibi" sounds like an investigative journalism or security tool on first encounter; without the dock-strip reticle or tagline, a newcomer will not immediately guess it is for bike-share operations.

---

## 5. C−B−F — *Minimal Wordmark / Algebraic Monogram*

- **Name**: **C−B−F**
- **Tagline**: *Capacity minus Bikes minus Free. Nothing else.*
- **Idea behind name and mark**:
  - **Name**: Strips away all metaphor in favour of the three public GBFS fields that outperformed the Kaspi-style rental-staleness signal at 24 of 24 checks: **`C − B − F`** (`Capacity − Bikes − Free docks`).
  - **Mark**: A Swiss-grid instrument plate where the bold geometric letterforms **`C`**, **`B`**, and **`F`** are drawn as heavy architectural strokes separated by minus bars, underscored by a wide **135° red-hatched dock-gap bar** and a solid red **`≥ 5`** threshold badge. Because the formula itself *is* the mark, it reads effortlessly at both 32×32px favicon size and 240×240px poster size.
- **Colours (hex)** (`zinc` light / `graphite` dark):
  - `#FFFFFF` / `#15171B` — Instrument Plate Surface
  - `#1C2B33` / `#ECEEF0` — Architectural Monogram Ink
  - `#56656C` / `#7DB9FF` — Minus Operators & Legend
  - `#C7372F` / `#F0685C` — Fault Hatch Bar & `≥ 5` Badge (`fault`)
  - `#3C8D4E` / `#4FD08A` — Live Status Dot (`ok`)
- **One honest weakness**: An algebraic initialism (`C−B−F`) can feel austere or cryptic in casual conversation until someone learns what the three letters stand for.

---

## Recommendation

**Top Pick: Option 1 — DockGap** (`option-1.svg` / `option-1-dark.svg`)

**Why**: It turns the app's single best visual and statistical invention — the `.vstrip` row of green mechanical, blue electric, hollow free, and **135° red-hatched unaccounted docks** — directly into the brand mark, so anyone who sees the logo already knows how to read the dispatch board.
