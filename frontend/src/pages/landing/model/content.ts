
import type { MapMotion } from "../lib/animate-map";

/** Step maps are loaded only when their screen gets close, as separate chunks. */
export type SvgLoader = () => Promise<{ default: string }>;

/** Copy of the landing page. */

export const STEPS = [
  {
    time: "17:30",
    title: "Before dusk: the forecast",
    body: "South-east winds between 1.5 and 5.5 km. Two thousand simulated balloons, launched across the Belarusian side, mostly come down between the border and the west of Vilnius. 41% of their tracks pass within 10 km of the airport.",
    aside: "The duty officer warns the crisis centre and moves four crews south of the city.",
    map: (() => import("../assets/step-1-forecast.svg?raw")) as SvgLoader,
    ratio: "1000 / 775",
    motion: "forecast" as MapMotion,
  },
  {
    time: "23:41",
    title: "Radar reports a contact",
    body: "A contact over Rūdninkai forest, position good to about 1.5 km. Until this moment the area to search was 1 365 km².",
    aside: "The officer types the contact in. Radar data stays with the military; TENET only needs a point and a time.",
    map: (() => import("../assets/step-2-contact.svg?raw")) as SvgLoader,
    ratio: "1000 / 778",
    motion: "contact" as MapMotion,
  },
  {
    time: "23:42",
    title: "The zone shrinks to 8.0 km²",
    body: "Simulated balloons far from the contact are dropped and the rest keep flying from there. What is left is a small patch of forest. The best 1 km² sector sits next to a forest track.",
    aside: "This is the step that turns a radar blip into a place a crew can drive to.",
    map: (() => import("../assets/step-3-narrowed.svg?raw")) as SvgLoader,
    ratio: "1000 / 778",
    motion: "narrowed" as MapMotion,
  },
  {
    time: "23:43",
    title: "Orders go out",
    body: "Crew Alpha drives 17 minutes and walks the last 700 metres. The other three crews close the roads out of the forest: the model found three points that 83% of likely collector routes pass through.",
    aside: "Model estimate: crew at the cargo in 29 minutes, the fastest collector in 41.",
    map: (() => import("../assets/step-4-orders.svg?raw")) as SvgLoader,
    ratio: "1000 / 778",
    motion: "orders" as MapMotion,
  },
  {
    time: "06:12",
    title: "Cargo found, launch area traced",
    body: "The cargo is logged with Galileo coordinates. Running the winds backwards from it puts 90% of possible launch points in Belarus, 41% of them within 8 km of one place in the Ashmyany district.",
    aside: "That goes into the report for command and the foreign ministry, and back into the model.",
    map: (() => import("../assets/step-5-backtrack.svg?raw")) as SvgLoader,
    ratio: "1000 / 775",
    motion: "backtrack" as MapMotion,
  },
];

export const PIPELINE: [string, string][] = [
  ["Wind.", "u/v winds at 850–500 hPa: ERA5 for past nights, ECMWF IFS open data for tonight."],
  [
    "Monte Carlo.",
    "2 000 balloons with uncertain launch point and time, ascent rate, drift height and flight time, stepped every 60 seconds. Flight time is calibrated so distances from the border match known finds.",
  ],
  [
    "Particle filter.",
    "Each radar contact reweights the balloons by distance (σ 1–2 km, 500 m in height), resamples them and lets them fly on.",
  ],
  [
    "Roads.",
    "OpenStreetMap graph: shortest path for the nearest crew, and a minimum node cut around the 80% zone to find the few junctions every way out passes through.",
  ],
  ["Back-tracking.", "From a find, the same winds run backwards in time over a range of flight durations."],
];

export const SPACE_DATA: [string, string][] = [
  ["Copernicus C3S ERA5", "Past winds: back-tests, calibration, back-tracking"],
  ["ECMWF IFS open data", "Tonight’s winds. Produced by ECMWF; not a Copernicus product"],
  ["CORINE Land Cover, Sentinel-2", "Forest, field, wetland, built-up: how easy a sector is to reach and search"],
  ["Copernicus DEM GLO-30", "Terrain for the walking part of a route"],
  ["Galileo", "Exact position of each find in the field form; crew navigation"],
];

export const LIMITS = [
  "Accurate positions of past finds aren’t public, so accuracy so far comes from back-tests and synthetic data.",
  "Radar data is classified. A contact is typed in by the officer or passed on by the crisis centre.",
  "We don’t see balloons from space, and we don’t promise an interception rate. The service itself doesn’t know its current one.",
  "The forecast method isn’t new. The new part is getting from a forecast to a crew on the right road.",
];

export const NEXT = [
  "1–3 months: letter to VSAT, validation on their finds, live IFS forecast.",
  "3–6 months: pilot on one stretch of border, Galileo field form, a module for drone drop points.",
  "6–12 months: Latvia and Poland; feed from the crisis centre’s radar picture.",
  "Pilot €30–60k for three months with KPIs agreed with VSAT; country licence €80–150k a year.",
];
