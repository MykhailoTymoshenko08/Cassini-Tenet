/**
 * Prepares one landing-page map (an inline SVG drawn as a topographic sheet) for animation.
 * Elements are recognised by how they are drawn and get a class plus timing variables;
 * the animations themselves are in landing-page.module.css and start when the map's
 * screen is first reached.
 *
 *  - a-zone      landing / launch zones 50 / 80 / 95%: grow in (or shrink in, after a contact)
 *  - a-particle  simulated balloons (one merged path per map): fade in
 *  - a-draw      solid routes and back-trajectories: drawn along their length
 *  - a-march     dashed routes (collectors, walk leg): dashes keep moving
 *  - a-pop       crews, checkpoints, collectors, contact, target, find, hotspots
 *  - a-ping      a ring sent out from the radar contact, on repeat
 *  - a-breathe   the target sector and launch hotspots pulse gently
 *  - a-spin      the airport buffer's dashes turn slowly
 *  - a-label     text, after the shapes
 */

export type MapMotion = "forecast" | "contact" | "narrowed" | "orders" | "backtrack";

const RED = "#C8102E";
const BLUE = "#1D5FC2";
const INK = "#15171A";
const PAPER = "#F7F9FC";

function setVars(el: Element, vars: Record<string, string | number>) {
  const style = (el as SVGElement).style;
  for (const [k, v] of Object.entries(vars)) style.setProperty(k, String(v));
}

function tag(el: Element, cls: string, vars: Record<string, string | number> = {}) {
  el.classList.add(cls);
  setVars(el, vars);
}

/** Sum of a dash pattern, so a moving dash loops without a jump. */
function dashPeriod(el: Element): number {
  const raw = el.getAttribute("stroke-dasharray") ?? el.parentElement?.getAttribute("stroke-dasharray") ?? "";
  const parts = raw.split(/[\s,]+/).map(Number).filter((n) => !Number.isNaN(n));
  const sum = parts.reduce((a, b) => a + b, 0);
  return sum > 0 ? sum * (parts.length % 2 === 1 ? 2 : 1) : 0;
}

export function prepareMapAnimation(host: HTMLElement, motion: MapMotion) {
  const svg = host.querySelector("svg");
  if (!svg || svg.dataset.animated) return;
  svg.dataset.animated = "true";
  const top = Array.from(svg.children);

  // Zones: the three contour paths drawn straight on the sheet in red or blue.
  const zones = top.filter(
    (el) => el.tagName === "path" && [RED, BLUE].includes(el.getAttribute("stroke") ?? ""),
  );
  const zoneFrom = motion === "narrowed" ? 2.6 : motion === "contact" ? 1 : 0.55;
  // Widest first (95% is dashed), so the zone builds up inwards.
  zones.forEach((el, i) => tag(el, "a-zone", { "--d": `${0.15 + i * 0.18}s`, "--from": zoneFrom }));

  // Particles: all simulated balloons of a map are one path (merged at build time),
  // so they come in together instead of as hundreds of separately animated nodes.
  for (const path of Array.from(svg.querySelectorAll("path[data-particles]"))) {
    tag(path, "a-particle", { "--d": "0.3s" });
  }

  // Routes and trajectories: groups of stroked paths.
  let route = 0;
  for (const g of top) {
    if (g.tagName !== "g" || g.getAttribute("fill") !== "none") continue;
    const stroke = g.getAttribute("stroke");
    if (stroke !== RED && stroke !== BLUE) continue;
    for (const path of Array.from(g.querySelectorAll("path"))) {
      const period = dashPeriod(path);
      if (period > 0) {
        tag(path, "a-march", { "--d": `${0.9 + route * 0.2}s`, "--period": -period * 2 });
      } else {
        const len = Math.ceil((path as SVGPathElement).getTotalLength());
        // Back-trajectories: one long multi-part path, drawn slower.
        const slow = g.getAttribute("stroke-opacity") !== null;
        tag(path, "a-draw", { "--len": len, "--d": `${0.7 + route * 0.22}s`, "--dur": slow ? "2.6s" : "1.4s" });
        (path as SVGPathElement).style.strokeDasharray = String(len);
      }
      route += 1;
    }
  }

  // Markers: groups holding a crew frame, a checkpoint pin, a collector or the radar contact.
  let marker = 0;
  const markerBase = motion === "orders" ? 1.5 : 0.8;
  for (const g of top) {
    if (g.tagName !== "g") continue;
    const isCrew = g.querySelector(':scope > rect[width="30"]');
    const isCheckpoint = g.querySelector(`:scope > path[fill="${PAPER}"][stroke="${BLUE}"]`);
    const isCollector = g.querySelector(':scope > circle[r="2.2"]');
    const contact = g.querySelector(':scope > circle[r="29"]');
    const airport = g.querySelector(':scope > circle[r="82"]');
    if (isCrew || isCheckpoint || isCollector) {
      tag(g, "a-pop", { "--d": `${markerBase + marker * 0.12}s` });
      marker += 1;
    } else if (contact) {
      tag(g, "a-pop", { "--d": "0.6s" });
      const ping = contact.cloneNode() as SVGCircleElement;
      ping.setAttribute("stroke", RED);
      ping.setAttribute("stroke-opacity", "0.8");
      ping.removeAttribute("stroke-dasharray");
      tag(ping, "a-ping");
      g.insertBefore(ping, contact);
    } else if (airport) {
      tag(airport, "a-spin", { "--period": -dashPeriod(airport) * 4 });
      tag(g, "a-pop", { "--d": "0.7s" });
    }
  }

  // Target sector: the 20 × 20 square.
  for (const rect of Array.from(svg.querySelectorAll(':scope > rect[width="20"][height="20"]'))) {
    tag(rect, "a-pop", { "--d": motion === "orders" ? "0.4s" : "1.2s" });
    rect.classList.add("a-breathe");
  }

  // Launch hotspots: wide rings and their numbered badges.
  let hot = 0;
  for (const c of Array.from(svg.querySelectorAll(":scope > circle"))) {
    const r = c.getAttribute("r");
    if (r === "66") {
      tag(c, "a-pop", { "--d": `${1.6 + hot * 0.2}s` });
      c.classList.add("a-breathe");
    } else if (r === "14") {
      tag(c, "a-pop", { "--d": `${1.75 + hot * 0.2}s` });
      hot += 1;
    }
  }

  // Find: the filled diamond.
  for (const f of Array.from(svg.querySelectorAll(`:scope > path[fill="${INK}"][stroke="${PAPER}"]`))) {
    tag(f, "a-pop", { "--d": "0.3s" });
  }

  // Labels last.
  for (const t of Array.from(svg.querySelectorAll("text"))) {
    tag(t, "a-label", { "--d": motion === "orders" || motion === "backtrack" ? "1.8s" : "1.1s" });
  }
}
