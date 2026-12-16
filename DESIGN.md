# CEREBUS Design System

Permanent design guidance for the CEREBUS intelligence terminal. The terminal
is a black-and-gold, chart-centered workspace for inspecting recorded market
history, structural model states and source-backed research.

## Design references reviewed

- `nextlevelbuilder/ui-ux-pro-max-skill` — semantic design tokens, explicit
  interaction states, keyboard focus, contrast, reduced motion, responsive
  checks and no decorative emoji icons.
- `Nutlope/hallmark` — build around the job the user came to do; hard floor for
  contrast, focus, reduced motion, honest content and a working phone layout;
  avoid machine-made tells such as empty frames or invented facts.
- `anthropics/skills/frontend-design` — ground visual choices in the subject
  matter, use deliberate typography and structure as information, keep copy in
  plain user language, and make motion answer a user action.

No third-party scripts from these references are executed by CEREBUS.

## Visual direction

The subject is a trading intelligence terminal: dense, calm, legible and
evidence-first. The chart is the primary surface. Panels support inspection;
they do not compete with the chart.

- **Palette**: near-black base `#0a0a0a`, raised surfaces `#111111` /
  `#181818` / `#1f1f1f`, borders `#2a2a2a` / `#3a3a3a`, text `#eaeaea`,
  muted `#9a9a9a`, dim `#6a6a6a`, gold accent `#d4af37` with soft wash
  `rgba(212, 175, 55, 0.12)`, semantic red `#b91c1c`, green `#10b981`, amber
  `#f59e0b`. Gold marks focus, active controls and structural levels; it is
  not used as decoration on every element.
- **Typography**: one monospace stack for the whole terminal
  (`ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono",
  monospace`) so prices, timestamps, identifiers and prose align. Headings are
  bold with slight tracking; body text stays at 15px / 1.55 line height.
- **Layout**: fixed top bar, left navigation rail, central chart workspace,
  right-side intelligence panels and contextual Ask CEREBUS. Panels are
  separated by borders and spacing, not by a uniform card kit. The chart keeps
  the largest area at desktop widths; on narrow screens panels stack below it.
- **Shape and depth**: 5px radius, restrained borders, one shadow token for
  overlays. No gradients as decoration and no rounded-card repetition.

## Interaction rules

- Every clickable control has hover, active, disabled and visible
  `:focus-visible` states. Gold focus ring: `0 0 0 2px rgba(212, 175, 55, 0.75)`.
- Controls use plain verbs and sentence case. Status labels state what the
  system knows: `RECORDED HISTORY — not live evidence`, `UNAVAILABLE`,
  `PARKED`, `CANDIDATE`, `VALIDATED_SMALL_N`.
- Missing or unsupported calculations are shown as explicitly unavailable.
  Never fill a gap with a placeholder value.
- Motion is limited to short state feedback (hover, active press, panel
  updates). Respect `prefers-reduced-motion`.
- Replay and timeframe controls always show the active timeframe, the loaded
  date range and the provenance label so the user knows what is on screen.

## Content rules

- Research answers keep conditional statistics, sample sizes, limitations and
  research status. A claim is not a trade recommendation.
- Historical candles are labelled with provider, source slice and replay
  provenance. Recorded history is never presented as live evidence.
- Errors state what happened and what to do next; they do not apologize and
  are never vague.
- Numbers, identifiers and timestamps are shown verbatim from the governed
  payloads. Do not round or invent values in the interface.

## Accessibility and responsiveness

- Text and UI contrast meet WCAG AA on the dark surfaces.
- All controls are reachable by keyboard in a logical order.
- Layouts are checked at 375px, 768px, 1024px and 1440px; labels and chips
  reflow without clipping.
- Icons, when added, are inline SVG rather than emoji.
- `prefers-reduced-motion` disables non-essential transitions.

## Implementation

Tokens live in `app/forge/frontend/static/css/cerebus.css` under `:root`.
The terminal is served at `/cerebus` with no build step and no CDN. Changes to
the interface must preserve the chart-first layout, the black-and-gold palette
and the explicit unavailable/recorded-history labels.
