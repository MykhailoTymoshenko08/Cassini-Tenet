import { useState } from "react";
import { isLandcoverRenderable, LandcoverLayer, useLandcover } from "@/entities/landcover";
import type { LegendItem } from "@/shared/api";
import { AirportZone, CrewMarkers } from "@/entities/scenario";
import { contoursBBox, landcoverItems, ZoneLayers, ZoneLegend } from "@/entities/simulation";
import { useNightSimulation } from "@/features/select-night";
import type { Scenarios, SimulationResponse } from "@/shared/api";
import { useCopy } from "@/shared/lib/clipboard";
import { formatArea, formatLatLon, formatNightRange, formatPct } from "@/shared/lib/format";
import { Link, routes } from "@/shared/lib/router";
import {
  Button,
  buttonClass,
  CrewIcon,
  DataSource,
  ErrorAlert,
  Muted,
  PanelSection,
  ShareBar,
  SOURCE_LABEL,
  Stat,
  SwapLabel,
  SyntheticBadge,
} from "@/shared/ui";
import { AppHeader } from "@/widgets/app-header";
import { ConsoleLayout } from "@/widgets/console-layout";
import { MapView } from "@/widgets/map-view";
import styles from "./forecast-page.module.css";
import { ForecastSkeleton } from "./forecast-skeleton";

type LayerKey = "heat" | "contours" | "particles" | "crews" | "landcover" | "airport";

const LAYER_DEFS: [LayerKey, string][] = [
  ["heat", "Landing density"],
  ["contours", "Zones 50 / 80 / 95%"],
  ["particles", "Individual balloons"],
  ["crews", "Crews"],
  ["landcover", "Land cover"],
  ["airport", "Airport zone"],
];

function warningText(sim: SimulationResponse, scenarios: Scenarios): string {
  const { airport } = scenarios;
  const risk = sim.stats.airport_risk;
  return [
    `TENET balloon forecast, night ${formatNightRange(sim.night)}.`,
    `${formatPct(risk.probability)} of ${sim.n_particles} simulated tracks cross the ${risk.buffer_km} km zone around ${airport.name} airport.`,
    `80% of landings inside ${formatArea(sim.stats.zone80_area_km2)}.`,
    sim.meta.source === "mock"
      ? "NOTE: mock model output, not a forecast."
      : `Source: ${SOURCE_LABEL[sim.meta.source]}. Simulation ${sim.simulation_id}.`,
  ].join("\n");
}

function ForecastPanel({
  sim,
  scenarios,
  layers,
  toggle,
  landcoverAvailable,
  landcoverLegend,
}: {
  sim: SimulationResponse;
  scenarios: Scenarios;
  layers: Record<LayerKey, boolean>;
  toggle: (key: LayerKey) => void;
  landcoverAvailable: boolean;
  landcoverLegend: LegendItem[];
}) {
  const { copied, copy } = useCopy();
  const nightLabel = scenarios.nights.find((n) => n.night === sim.night)?.label;
  const { stats } = sim;
  const anySynthetic = scenarios.crews.some((c) => c.synthetic);

  return (
    <>
      <div className={styles.intro}>
        <h1 className={styles.title}>Night forecast</h1>
        <Muted size={16}>
          {nightLabel ? `${nightLabel}. ` : ""}
          80% of simulated balloons come down inside {formatArea(stats.zone80_area_km2)}.
        </Muted>
        <DataSource meta={sim.meta}>
          {" "}
          · {sim.n_particles.toLocaleString("en-US").replace(/,/g, " ")} balloons · {sim.simulation_id}
        </DataSource>
      </div>

      <PanelSection title={`${scenarios.airport.name} airport`}>
        <Stat value={formatPct(stats.airport_risk.probability)} tone="hostile">
          of simulated tracks cross the {stats.airport_risk.buffer_km} km zone around the airport
        </Stat>
        <Button
          variant="hostile"
          onClick={() => void copy(warningText(sim, scenarios))}
          aria-describedby="warn-hint"
        >
          <SwapLabel off="Warn NCMC and the airport" on="Warning copied" active={copied} />
        </Button>
        <span id="warn-hint" className={styles.hint}>
          Copies a warning to paste into the NCMC channel.
        </span>
      </PanelSection>

      <PanelSection title="Where they come down">
        <ShareBar
          swatches
          items={[
            { key: "lt", label: "Lithuania", share: stats.share_in_lithuania, color: "var(--color-hostile)" },
            { key: "by", label: "Back in Belarus", share: stats.share_back_to_belarus, color: "var(--color-text-muted)" },
            {
              key: "other",
              label: "Latvia, Poland, Russia",
              share: stats.share_outside_lithuania,
              color: "var(--color-lc-other)",
            },
          ]}
        />
      </PanelSection>

      <PanelSection title="Ground inside the 80% zone">
        <ShareBar items={landcoverItems(sim.landcover_summary)} swatches />
      </PanelSection>

      <PanelSection title="Crews before dusk" aside={anySynthetic ? <SyntheticBadge /> : undefined}>
        <ul className={styles.crews}>
          {scenarios.crews.map((c) => (
            <li key={c.id} className={styles.crew}>
              <CrewIcon />
              <span>{c.name}</span>
              <span className={styles.mono}>{formatLatLon(c.lat, c.lon, 3)}</span>
            </li>
          ))}
        </ul>
      </PanelSection>

      <fieldset className={styles.layers}>
        <legend className={styles.legend}>Map layers</legend>
        {LAYER_DEFS.map(([key, label]) => (
          <div key={key}>
            <label className={styles.layer}>
              <input type="checkbox" checked={layers[key]} onChange={() => toggle(key)} />
              <span>{label}</span>
            </label>
            {key === "landcover" && layers.landcover && (
              <div className={styles.lcLegend}>
                {!landcoverAvailable && (
                  <span className={styles.mono}>The map tiles aren’t set up on the server yet; legend only.</span>
                )}
                <ul className={styles.lcList}>
                  {landcoverLegend.map((item) => (
                    <li key={item.class}>
                      <i style={{ background: item.color }} aria-hidden="true" />
                      {item.label}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        ))}
      </fieldset>

      <Link to={routes.intercept} className={`${buttonClass("primary")} ${styles.next}`}>
        Enter a radar contact
      </Link>
    </>
  );
}

export function ForecastPage() {
  const { scenarios, simulation: sim, regionBBox } = useNightSimulation();
  const landcover = useLandcover();
  const [layers, setLayers] = useState<Record<LayerKey, boolean>>({
    heat: true,
    contours: true,
    particles: false,
    crews: true,
    landcover: true,
    airport: true,
  });
  const toggle = (key: LayerKey) => setLayers((l) => ({ ...l, [key]: !l[key] }));

  const s = scenarios.data;
  const fitTo = (sim.data && contoursBBox(sim.data.contours)) ?? regionBBox;

  const map = (
    <MapView fitTo={fitTo} attribution="C3S ERA5 · Copernicus Land Monitoring">
      {landcover.data && <LandcoverLayer config={landcover.data} visible={layers.landcover} />}
      {sim.data && <ZoneLayers id="forecast" data={sim.data} show={layers} />}
      {s && layers.airport && <AirportZone airport={s.airport} probability={sim.data?.stats.airport_risk.probability} />}
      {s && layers.crews && <CrewMarkers crews={s.crews} />}
      {sim.data && <ZoneLegend contours={sim.data.contours} />}
    </MapView>
  );

  let panel;
  if (scenarios.isError)
    panel = (
      <ErrorAlert
        error={scenarios.error}
        title="We couldn’t open the console"
        onRetry={() => void scenarios.refetch()}
        retrying={scenarios.isFetching}
      />
    );
  else if (sim.isError)
    panel = (
      <ErrorAlert
        error={sim.error}
        title="We couldn’t run the forecast for this night"
        onRetry={() => void sim.refetch()}
        retrying={sim.isFetching}
      />
    );
  else if (!s || !sim.data) panel = <ForecastSkeleton />;
  else
    panel = (
      <ForecastPanel
        sim={sim.data}
        scenarios={s}
        layers={layers}
        toggle={toggle}
        landcoverAvailable={isLandcoverRenderable(landcover.data)}
        landcoverLegend={landcover.data?.legend ?? []}
      />
    );

  return <ConsoleLayout header={<AppHeader />} mapLabel="Forecast map" panelLabel="Night summary" map={map} panel={panel} />;
}
