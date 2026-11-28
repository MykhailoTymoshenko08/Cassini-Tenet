import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type MouseEvent, type ReactNode } from "react";
import heroMap from "../assets/hero-forecast.svg?raw";
import { Link, routes } from "@/shared/lib/router";
// Direct import: the shared/ui barrel also pulls in the map layers.
import { Logo } from "@/shared/ui/logo";
import { prepareMapAnimation, type MapMotion } from "../lib/animate-map";
import { isLowEndDevice } from "../lib/device";
import { useSectionScroll } from "../lib/use-section-scroll";
import { LIMITS, NEXT, PIPELINE, SPACE_DATA, STEPS, type SvgLoader } from "../model/content";
import N from "../model/demo-numbers.json";
import { CountUp } from "./count-up";
import styles from "./landing-page.module.css";

type PaperMapProps = { ratio: string; motion: MapMotion; label: string } & (
  | { svg: string; load?: never }
  | { svg?: never; load: SvgLoader }
);

/**
 * Illustration of that night, drawn as a topographic sheet; it animates in when its screen opens.
 * `svg` is drawn at once (the first screen); `load` fetches the drawing as its own chunk when
 * the screen is about a screen and a half away. Until then an empty sheet of the same size
 * holds the place, so nothing shifts.
 */
function PaperMap({ svg, load, ratio, motion, label }: PaperMapProps) {
  const ref = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    if (svg && ref.current) prepareMapAnimation(ref.current, motion);
  }, [svg, motion]);

  useEffect(() => {
    const host = ref.current;
    if (!host || !load) return;
    let cancelled = false;
    const io = new IntersectionObserver(
      ([entry]) => {
        if (!entry?.isIntersecting) return;
        io.disconnect();
        void load().then(({ default: markup }) => {
          if (cancelled) return;
          // The SVGs are bundled assets from this repo, not user input.
          host.innerHTML = markup;
          // The drawing carries its own role and label.
          for (const attr of ["aria-busy", "role", "aria-label"]) host.removeAttribute(attr);
          prepareMapAnimation(host, motion);
        });
      },
      { root: host.closest("[data-scroller]"), rootMargin: "150% 0px" },
    );
    io.observe(host);
    return () => {
      cancelled = true;
      io.disconnect();
    };
  }, [load, motion]);

  if (svg) {
    // The SVG is a bundled asset from this repo, not user input.
    return <div ref={ref} className={styles.map} style={{ aspectRatio: ratio }} dangerouslySetInnerHTML={{ __html: svg }} />;
  }
  return <div ref={ref} className={styles.map} style={{ aspectRatio: ratio }} role="img" aria-label={label} aria-busy="true" />;
}

/** Index for staggered list items. */
const nth = (i: number) => ({ "--i": i }) as CSSProperties;

const stepId = (i: number) => (i === 0 ? "night" : `night-${i + 1}`);

/** Screens in scroll order; each one is a full-height snap section. */
const SCREENS = [
  { id: "top", label: "Start" },
  ...STEPS.map((step, i) => ({ id: stepId(i), label: `${step.time} · ${step.title}` })),
  { id: "how", label: "How it works" },
  { id: "data", label: "Space data" },
  { id: "limits", label: "Limits" },
];

const SCREEN_IDS = SCREENS.map((s) => s.id);

/** One full-height screen; its content fades in the first time it is scrolled to. */
function Screen({ id, className, children }: { id: string; className?: string; children: ReactNode }) {
  return (
    <section
      id={id}
      className={`${styles.screen} ${className ?? ""}`}
      data-visible={id === "top" ? "true" : undefined}
    >
      {children}
    </section>
  );
}

export function LandingPage({ onConsoleIntent }: { onConsoleIntent?: () => void }) {
  const { scrollerRef, scrollTo } = useSectionScroll(SCREEN_IDS);
  const [lite] = useState(isLowEndDevice);

  /** In-page links scroll smoothly instead of changing the router's hash. */
  const jump = (id: string) => (e: MouseEvent<HTMLAnchorElement>) => {
    e.preventDefault();
    scrollTo(id);
  };

  return (
    <div ref={scrollerRef} className={styles.page} data-scroller="" data-lite={lite ? "" : undefined}>
      <header className={styles.header}>
        <div className={styles.headerInner}>
          <a href="#top" aria-label="TENET home" className={styles.home} onClick={jump("top")}>
            <Logo markSize={24} wordHeight={17} />
          </a>
          <nav aria-label="Sections" className={styles.sections}>
            <a href="#night" className={styles.navLink} onClick={jump("night")}>
              The night
            </a>
            <a href="#how" className={styles.navLink} onClick={jump("how")}>
              How it works
            </a>
            <a href="#data" className={styles.navLink} onClick={jump("data")}>
              Space data
            </a>
            <a href="#limits" className={styles.navLink} onClick={jump("limits")}>
              Limits
            </a>
          </nav>
        </div>
      </header>

      <nav aria-label="Screens" className={styles.dots}>
        {SCREENS.map((s) => (
          <a
            key={s.id}
            href={`#${s.id}`}
            className={styles.dot}
            aria-label={s.label}
            title={s.label}
            data-dot={s.id}
            onClick={jump(s.id)}
          />
        ))}
      </nav>

      <Screen id="top" className={styles.heroScreen}>
        <div className={`${styles.hero} ${styles.reveal}`}>
          <figure className={styles.heroFigure}>
            <PaperMap svg={heroMap} ratio="1000 / 775" motion="forecast" label="Forecast landing zone for the night of 4 October 2025" />
            <figcaption className={styles.caption}>
              Illustration. The model on ERA5 winds for the night of 4–5 October 2025 puts 80% of landings inside{" "}
              {N.zone80_km2.toLocaleString("en-US").replace(/,/g, " ")} km².
            </figcaption>
          </figure>
          <div className={styles.heroText}>
            <h1 className={styles.h1}>On 4 October 2025 Vilnius airport closed because of balloons from Belarus.</h1>
            <p className={styles.lead}>
              Each balloon carries cigarettes and a GPS tracker, so the smugglers know exactly where it lands. The
              border guard on duty has a radar blip and a map.
            </p>
            <p className={`${styles.lead} ${styles.muted}`}>
              TENET gives them the landing zone and a route for the nearest crew that gets there before the
              collectors.
            </p>
            <div className={styles.actions}>
              <Link
                to={routes.forecast}
                className={styles.cta}
                onPointerEnter={onConsoleIntent}
                onFocus={onConsoleIntent}
                onTouchStart={onConsoleIntent}
              >
                Open the console
              </Link>
              <a href="#night" className={styles.ctaOutline} onClick={jump("night")}>
                Follow that night
              </a>
            </div>
          </div>
        </div>
        <div className={`${styles.band} ${styles.reveal} ${styles.revealLate}`}>
          <div className={styles.bandInner}>
            <div className={styles.fact} style={{ flexBasis: 300 }}>
              <span className={styles.factValue}>
                <CountUp value={3} duration={600} delay={500} /> → <CountUp value={226} delay={700} /> →{" "}
                <CountUp value={623} delay={900} />
              </span>
              <span className={styles.factText}>balloons found in Lithuania in 2023, 2024 and 2025 (to 8 December)</span>
            </div>
            <div className={styles.fact}>
              <span className={`${styles.factValue} ${styles.red}`}>
                <CountUp value={15} delay={800} />
              </span>
              <span className={styles.factText}>airport closures between 4 October and 7 December 2025</span>
            </div>
            <div className={styles.fact}>
              <span className={styles.factValue}>
                <CountUp value={122} delay={900} />
              </span>
              <span className={styles.factText}>
                collectors detained in 2025, up from 46 in 2024. The service doesn’t know what share of cargo it
                intercepts.
              </span>
            </div>
            <span className={styles.sources}>Sources: LRT; Ministry of Foreign Affairs of Lithuania</span>
          </div>
        </div>
      </Screen>

      {STEPS.map((step, i) => (
        <Screen key={stepId(i)} id={stepId(i)} className={styles.ruledScreen}>
          <div className={styles.inner}>
            {i === 0 && (
              <div className={`${styles.sectionIntro} ${styles.reveal}`}>
                <h2 className={styles.h2}>The night of 4 October, step by step</h2>
                <p className={`${styles.body} ${styles.muted}`}>
                  A reconstruction on real ERA5 winds and real roads. The radar contacts, the crews and the found cargo
                  are invented for the demo and are marked as synthetic in the console. The maps are illustrations;
                  the numbers come from the model run.
                </p>
              </div>
            )}
            <article className={styles.step}>
              <div className={`${styles.stepMap} ${styles.reveal}`}>
                <PaperMap load={step.map} ratio={step.ratio} motion={step.motion} label={`Map: ${step.title}`} />
              </div>
              <div className={`${styles.stepText} ${styles.reveal} ${styles.revealLate}`}>
                <span className={styles.stepTime}>{step.time}</span>
                <h3 className={styles.h3}>{step.title}</h3>
                <p className={styles.body}>{step.body}</p>
                <p className={`${styles.body} ${styles.muted}`}>{step.aside}</p>
              </div>
            </article>
            {i === STEPS.length - 1 && (
              <blockquote className={`${styles.quote} ${styles.reveal} ${styles.revealLate}`}>
                [Quote from a VSAT duty officer about a night shift with balloons — to collect before the pitch]
              </blockquote>
            )}
          </div>
        </Screen>
      ))}

      <Screen id="how" className={styles.ruledScreen}>
        <div className={`${styles.split} ${styles.reveal}`}>
          <h2 className={`${styles.h2} ${styles.splitHead}`}>What runs underneath</h2>
          <div className={styles.splitBody}>
            {PIPELINE.map(([title, text], i) => (
              <p key={title} className={`${styles.pipelineItem} ${styles.item}`} style={nth(i)}>
                <b>{title}</b> {text}
              </p>
            ))}
          </div>
        </div>
      </Screen>

      <Screen id="data" className={styles.ruledScreen}>
        <div className={`${styles.split} ${styles.reveal}`}>
          <div className={styles.splitHead}>
            <h2 className={styles.h2}>EU space data</h2>
            <p className={`${styles.body} ${styles.muted}`}>
              Satellites can’t see the balloons: they fly at night and are smaller than a pixel, and Sentinel-2 passes
              every 2–5 days in the morning. Radar detects them. Space data tells us about the wind, the ground and
              where things are.
            </p>
          </div>
          <div className={`${styles.splitBody} ${styles.tableWrap}`}>
            <table className={styles.table}>
              <tbody>
                {SPACE_DATA.map(([source, use], i) => (
                  <tr key={source} className={styles.item} style={nth(i)}>
                    <th scope="row">{source}</th>
                    <td>{use}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </Screen>

      <Screen id="limits" className={styles.ruledScreen}>
        <div className={`${styles.split} ${styles.reveal}`}>
          <div className={styles.column}>
            <h2 className={styles.h2}>What we don’t claim</h2>
            <ul className={styles.list}>
              {LIMITS.map((l, i) => (
                <li key={l} className={styles.item} style={nth(i)}>
                  {l}
                </li>
              ))}
            </ul>
          </div>
          <div className={styles.column}>
            <h2 className={styles.h2}>Next</h2>
            <ul className={styles.list}>
              {NEXT.map((l, i) => (
                <li key={l} className={styles.item} style={nth(i + 2)}>
                  {l}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </Screen>
    </div>
  );
}
