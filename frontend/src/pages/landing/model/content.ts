
import type { MapMotion } from "../lib/animate-map";
import N from "./demo-numbers.json";

type Contact = (typeof N.contacts)[number];

/** Step maps are loaded only when their screen gets close, as separate chunks. */
export type SvgLoader = () => Promise<{ default: string }>;

/** Copy of the landing page. */

/** Every number below comes from demo-numbers.json (model/scripts/export_landing_numbers.py). */
const fmt = (n: number) => n.toLocaleString("en-US").replace(/,/g, " ");
const [c1, c2, lost] = N.contacts as [Contact, Contact, Contact];
const plan = N.plan;

export const STEPS = [
  {
    time: N.launch_window_local[0],
    title: "Before dusk: the forecast",
    body: `ERA5 winds at 1.5–5.5 km blow from the ${N.wind.from_compass} at about ${fmt(N.wind.speed_ms)} m/s that night. ${fmt(N.n_balloons)} simulated balloons that land in Lithuania, launched along the Belarusian side of the border between ${N.launch_window_local[0]} and ${N.launch_window_local[1]}: 80% of them come down inside ${fmt(N.zone80_km2)} km², and ${N.airport_risk_pct}% of their tracks pass within ${N.airport_buffer_km} km of Vilnius airport.`,
    aside: "The duty officer warns the crisis centre and moves crews closer to the zone.",
    map: (() => import("../assets/step-1-forecast.svg?raw")) as SvgLoader,
    ratio: "1000 / 775",
    motion: "forecast" as MapMotion,
  },
  {
    time: c1.time_local,
    title: "Radar reports a contact",
    body: `A synthetic radar contact, position good to about ${c1.sigma_km} km. The area to search drops from ${fmt(N.zone80_km2)} km² to ${fmt(c1.zone80_after_km2)} km². A second contact at ${c2.time_local} brings it to ${fmt(c2.zone80_after_km2)} km².`,
    aside: "The officer types the contact in. Radar data stays with the military; TENET only needs a point and a time.",
    map: (() => import("../assets/step-2-contact.svg?raw")) as SvgLoader,
    ratio: "1000 / 778",
    motion: "contact" as MapMotion,
  },
  {
    time: lost.time_local,
    title: `Contact lost: the zone shrinks to ${fmt(lost.zone80_after_km2)} km²`,
    body: `The radar loses the balloon as it starts to come down. Only balloons descending there are kept: 80% of landings inside ${fmt(lost.zone80_after_km2)} km², half of them inside ${fmt(lost.core50_after_km2)} km².`,
    aside: "This is the step that turns a radar track into a place a crew can drive to.",
    map: (() => import("../assets/step-3-narrowed.svg?raw")) as SvgLoader,
    ratio: "1000 / 778",
    motion: "narrowed" as MapMotion,
  },
  {
    time: lost.time_local,
    title: "Orders go out",
    body: plan
      ? `On the real road network the nearest crew reaches the most likely sector in ${plan.crew_eta_min} minutes (${plan.crew_drive_min} min driving, ${plan.crew_walk_min} min on foot); the fastest collector needs ${plan.collector_eta_min}.` +
        (plan.feasible_checkpoints === 0
          ? " No crew reaches a road checkpoint before the collectors could pass it, so the zone is not sealed."
          : ` Crews reach ${plan.feasible_checkpoints} of ${plan.n_checkpoints} road checkpoints before the collectors.`)
      : "The nearest crew gets a route to the most likely sector.",
    aside: "Model estimate on OpenStreetMap roads; the crews are synthetic.",
    map: (() => import("../assets/step-4-orders.svg?raw")) as SvgLoader,
    ratio: "1000 / 778",
    motion: "orders" as MapMotion,
  },
  {
    time: N.find_time_local ?? lost.time_local,
    title: "Cargo found, launch area traced",
    body: `Running the winds backwards from the find, ${N.backtrack.share_belarus_pct}% of the backward tracks start in Belarus; 80% of those launch points lie inside ${fmt(N.backtrack.zone80_km2)} km², centred ${N.backtrack.centroid_border_km} km from the border` +
      (N.backtrack.nearest_town ? `, about ${N.backtrack.nearest_town_km} km from ${N.backtrack.nearest_town}.` : "."),
    aside: "That goes into the report for command and the foreign ministry, and back into the model.",
    map: (() => import("../assets/step-5-backtrack.svg?raw")) as SvgLoader,
    ratio: "1000 / 775",
    motion: "backtrack" as MapMotion,
  },
];

export const PIPELINE: [string, string][] = [
  ["Wind.", "u/v winds at 925–400 hPa from ERA5 for past nights."],
  [
    "Monte Carlo.",
    `${fmt(N.n_balloons)} balloons with uncertain launch point and time, ascent rate, drift height and float time, stepped every 60 seconds.`,
  ],
  [
    "Particle filter.",
    "Each radar contact reweights the balloons by distance (σ 1.5 km, 500 m in height), resamples them and lets them fly on. The last contact, when the radar loses the balloon, keeps only those coming down.",
  ],
  [
    "Roads.",
    "OpenStreetMap graph: shortest path for the nearest crew; for zones up to 40 km², a minimum node cut to find the junctions every way out passes through.",
  ],
  ["Back-tracking.", "From a find, the same winds run backwards in time over a range of flight durations."],
];

export const SPACE_DATA: [string, string][] = [
  ["Copernicus C3S ERA5", "Past winds: forecast, radar filter and back-tracking"],
  ["CORINE Land Cover 2018", "Forest, field, wetland, built-up: how easy a sector is to reach and search"],
  ["Galileo", "Position of a reported find (GNSS fix in the find report)"],
];

export const LIMITS = [
  "Accurate positions of past finds aren’t public, so accuracy so far comes from back-tests and synthetic data.",
  "Radar data is classified. A contact is typed in by the officer or passed on by the crisis centre.",
  "We don’t see balloons from space, and we don’t promise an interception rate. The service itself doesn’t know its current one.",
  "The forecast method isn’t new. The new part is getting from a forecast to a crew on the right road.",
];

export const NEXT = [
  "1–3 months: letter to VSAT, validation on their finds, live ECMWF IFS forecast for tonight, Copernicus DEM for the walking part of a route.",
  "3–6 months: pilot on one stretch of border, Galileo field form, a module for drone drop points.",
  "6–12 months: Latvia and Poland; feed from the crisis centre’s radar picture.",
  "Pilot €30–60k for three months with KPIs agreed with VSAT; country licence €80–150k a year.",
];
