import { useIsMutating } from "@tanstack/react-query";
import { useState } from "react";
import { accessText, checkpointOf, leakSummary, PlanLayers, sortedRoutes } from "@/entities/plan";
import { CollectorMarkers, CrewMarkers } from "@/entities/scenario";
import { useSession } from "@/entities/session";
import { contoursBBox, dominantLandcover, ZoneLayers, ZoneLegend } from "@/entities/simulation";
import {
  ContactMarker,
  draftPosition,
  NARROW_AND_PLAN,
  RadarContactForm,
  useContactDraft,
} from "@/features/radar-contact";
import { useNightSimulation } from "@/features/select-night";
import type { AssimilationResponse, PlanResponse, RouteProps, Scenarios } from "@/shared/api";
import { useCopy } from "@/shared/lib/clipboard";
import { formatArea, formatMinutes, formatShortDateTime } from "@/shared/lib/format";
import { bboxOfPoints, unionBBox } from "@/shared/lib/geo";
import { navigate, routes } from "@/shared/lib/router";
import { Button, CrewIcon, ErrorAlert, MapOverlay, Muted, PanelSection, Segmented } from "@/shared/ui";
import { AppHeader } from "@/widgets/app-header";
import { ConsoleLayout } from "@/widgets/console-layout";
import { MapView } from "@/widgets/map-view";
import styles from "./intercept-page.module.css";
import { InterceptSkeleton, PlanSkeleton } from "./intercept-skeleton";

type View = "before" | "after";

function crewName(scenarios: Scenarios, id: string): string {
  return scenarios.crews.find((c) => c.id === id)?.name ?? id;
}

function destination(route: RouteProps, plan: PlanResponse): string {
  if (route.role === "to_cargo") return "sector 1";
  const ckp = checkpointOf(plan, route);
  return ckp ? `CKP ${ckp.properties.rank}, ${ckp.properties.road_name}` : `CKP ${route.checkpoint_rank ?? "?"}`;
}

function legs(route: RouteProps): string {
  const parts = [`drive ${Math.round(route.drive_min)}`];
  if (route.walk_min > 0) parts.push(`walk ${Math.round(route.walk_min)}`);
  parts.push(`${route.distance_km.toFixed(1)} km`);
  return parts.join(" · ");
}

function ordersText(plan: PlanResponse, scenarios: Scenarios, a: AssimilationResponse): string {
  const lines = sortedRoutes(plan).map((r) => {
    const late = checkpointOf(plan, r)?.properties.feasible === false ? " (arrives after the collectors)" : "";
    return `${crewName(scenarios, r.crew_id)} → ${destination(r, plan)}: ${legs(r)}, ETA ${Math.round(r.eta_min)} min${late}`;
  });
  const [lon, lat] = plan.target.geometry.coordinates;
  return [
    `TENET orders · radar contact ${formatShortDateTime(new Date(a.observation.time))} (synthetic: ${a.observation.synthetic})`,
    `Target sector 1: ${lat.toFixed(4)} N ${lon.toFixed(4)} E, p ${plan.target.properties.p.toFixed(2)}`,
    ...lines,
    `Fastest collector: ${Math.round(plan.collector_eta_min)} min.`,
  ].join("\n");
}

function Orders({ plan, scenarios, assimilation }: { plan: PlanResponse; scenarios: Scenarios; assimilation: AssimilationResponse }) {
  const { copied, copy } = useCopy();
  const setBacktrack = useSession((s) => s.setBacktrack);
  const routesSorted = sortedRoutes(plan);
  const dispatch = routesSorted[0]?.dispatch_min ?? 0;
  const { kpi } = plan;
  const leak = leakSummary(kpi);
  const nCheckpoints = plan.checkpoints.features.length;

  const traceLaunch = () => {
    const [lon, lat] = plan.target.geometry.coordinates;
    // the cargo is found when the assigned crew gets there: last contact + its ETA (landing comes before)
    const lead = plan.routes.features.find((f) => f.properties.is_assigned)?.properties.eta_min ?? 0;
    const foundAt = new Date(Date.parse(assimilation.observation.time) + lead * 60_000).toISOString();
    setBacktrack({
      find: { lat, lon, time: foundAt },
      label: "sector 1 (synthetic cargo)",
      exact: true,
      synthetic: true,
    });
    navigate(routes.analytics);
  };

  return (
    <>
      <PanelSection title="Orders">
        <ul className={styles.orders}>
          {routesSorted.map((r) => {
            const late = checkpointOf(plan, r)?.properties.feasible === false;
            return (
              <li key={r.crew_id} className={late ? `${styles.order} ${styles.orderLate}` : styles.order}>
                <CrewIcon lead={r.is_assigned} />
                <div className={styles.orderText}>
                  <span className={styles.orderTitle}>
                    {crewName(scenarios, r.crew_id)} → {destination(r, plan)}
                  </span>
                  <span className={styles.mono}>
                    {legs(r)}
                    {late && " · arrives after the collectors"}
                  </span>
                </div>
                <span className={styles.eta}>{formatMinutes(r.eta_min)}</span>
              </li>
            );
          })}
        </ul>
        <Muted size={12}>
          ETAs include {Math.round(dispatch)} min to dispatch. {nCheckpoints} checkpoints cover{" "}
          {Math.round(kpi.checkpoints_coverage * 100)}% of likely collector routes; the fastest collector needs{" "}
          {Math.round(plan.collector_eta_min)} min.
        </Muted>
      </PanelSection>

      <PanelSection title="Sealing the zone">
        {kpi.checkpoints_needed_to_seal != null && (
          <Muted size={14}>
            {kpi.sealed
              ? `Zone sealed: all ${kpi.checkpoints_needed_to_seal} road entries are staffed.`
              : `${kpi.staffed_checkpoints ?? nCheckpoints} of ${kpi.checkpoints_needed_to_seal} road entries staffed: the zone is not sealed.`}
          </Muted>
        )}
        {kpi.feasible_checkpoints != null && (
          <Muted size={14}>
            {kpi.feasible_checkpoints === nCheckpoints
              ? `Crews reach all ${nCheckpoints} checkpoints before the collectors.`
              : kpi.feasible_checkpoints === 0
                ? `No crew reaches a checkpoint before the collectors could pass it.`
                : `Crews reach ${kpi.feasible_checkpoints} of ${nCheckpoints} checkpoints before the collectors.`}
          </Muted>
        )}
        {leak ? (
          <>
            <span className={styles.leadText}>{leak.lead}</span>
            {leak.small && <span className={styles.mono}>{leak.small}</span>}
          </>
        ) : (
          <Muted size={12}>The leak test needs the real road network; this server runs on demo routing.</Muted>
        )}
        {kpi.margin_min < 0 && (
          <p role="alert" className={styles.warning}>
            The fastest collector can be there {Math.abs(Math.round(kpi.margin_min))} min before the crew. Close the
            checkpoints first.
          </p>
        )}
      </PanelSection>
      <Button variant="friendly" onClick={() => void copy(ordersText(plan, scenarios, assimilation))}>
        {copied ? "Orders copied" : "Send orders to crews"}
      </Button>
      <button type="button" className={styles.textLink} onClick={traceLaunch}>
        Cargo found? Trace where it was launched
      </button>
    </>
  );
}

function SearchArea({
  a,
  plan,
  forecastArea,
  nContacts,
}: {
  a: AssimilationResponse;
  plan: PlanResponse | null;
  /** 80% zone of the forecast the contact chain started from. */
  forecastArea: number;
  nContacts: number;
}) {
  const after = a.before_after.zone80_area_km2_after;
  const reduction = forecastArea > 0 ? (100 * (forecastArea - after)) / forecastArea : 0;
  return (
    <PanelSection title="Search area, 80% zone">
      <div className={styles.areaRow}>
        <span className={styles.areaBefore}>{formatArea(forecastArea)}</span>
        <span className={styles.areaAfter}>{formatArea(after)}</span>
        <span className={styles.mono}>−{reduction.toFixed(1)}%</span>
      </div>
      {nContacts > 1 && (
        <Muted size={12}>
          After {nContacts} contacts; the last one took it from {formatArea(a.before_after.zone80_area_km2_before)}.
        </Muted>
      )}
      <Muted>
        Mostly {dominantLandcover(a.landcover_summary)}.
        {plan &&
          ` Best 1 km² sector holds ${Math.round(plan.target.properties.p * 100)}% of landings, ${accessText(plan.target.properties.access_type)}.`}
      </Muted>
    </PanelSection>
  );
}

export function InterceptPage() {
  const { scenarios, simulation: sim, regionBBox } = useNightSimulation();
  const assimilation = useSession((s) => s.assimilation);
  const plan = useSession((s) => s.plan);
  const chainRoot = useSession((s) => s.chainRoot);
  const nContacts = useSession((s) => s.nContacts);
  const draft = useContactDraft();
  const [view, setView] = useState<View>("after");
  const planning = useIsMutating({ mutationKey: NARROW_AND_PLAN }) > 0;

  const s = scenarios.data;
  // Results belong to the simulation they were made from; a new night clears them.
  // results belong to the forecast their contact chain started from; a new night clears them
  const current = assimilation && sim.data && chainRoot === sim.data.simulation_id ? assimilation : null;
  const after = view === "after" && !!current;
  const currentPlan = current ? plan : null;

  const draftPos = draftPosition(draft);
  const contact = after && current ? current.observation : draftPos ? { ...draftPos, sigma_km: draft.sigmaKm } : null;

  const assigned = currentPlan?.routes.features.find((f) => f.properties.is_assigned)?.properties.crew_id ?? null;
  const crewLabels =
    after && currentPlan && s
      ? Object.fromEntries(
          currentPlan.routes.features.map((f) => [
            f.properties.crew_id,
            `${crewName(s, f.properties.crew_id)} · ${Math.round(f.properties.eta_min)} min`,
          ]),
        )
      : undefined;

  const fitTo =
    after && current
      ? unionBBox(
          contoursBBox(current.contours),
          currentPlan ? bboxOfPoints(currentPlan.checkpoints.features.map((c) => c.geometry.coordinates)) : null,
        )
      : ((sim.data && contoursBBox(sim.data.contours)) ?? regionBBox);

  const legendContours = after && current ? current.contours : sim.data?.contours;

  const map = (
    <MapView
      fitTo={fitTo}
      attribution="C3S ERA5"
      cursor="crosshair"
      onClick={({ lat, lng }) => {
        draft.setPosition(lat, lng);
        setView("before");
      }}
    >
      {sim.data && <ZoneLayers id="base" data={sim.data} show={{ heat: true, contours: true }} visible={!after} />}
      {current && <ZoneLayers id="narrowed" data={current} show={{ heat: true, contours: true, particles: true }} visible={after} />}
      {after && currentPlan && <PlanLayers plan={currentPlan} />}
      {s && <CrewMarkers crews={s.crews} labels={crewLabels} leadId={after ? assigned : null} />}
      {after && currentPlan && s && <CollectorMarkers origins={s.collector_origins} />}
      {contact && <ContactMarker lat={contact.lat} lon={contact.lon} sigmaKm={contact.sigma_km} />}
      <MapOverlay corner="top-left">
        <Segmented<View>
          label="Compare zones"
          value={after ? "after" : "before"}
          onChange={setView}
          options={[
            { value: "before", label: "Forecast only" },
            { value: "after", label: "With radar contact", disabled: !current },
          ]}
        />
      </MapOverlay>
      {legendContours && <ZoneLegend contours={legendContours} />}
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
  else if (!s || !sim.data) panel = <InterceptSkeleton />;
  else
    panel = (
      <>
        <RadarContactForm simulation={sim.data} scenarios={s} onDone={() => setView("after")} />
        {planning && <PlanSkeleton />}
        {!planning && !after && (
          <PanelSection>
            <Muted size={16}>
              Without a contact the 80% zone is {formatArea(sim.data.stats.zone80_area_km2)}, too large to search
              tonight.
            </Muted>
          </PanelSection>
        )}
        {!planning && after && current && (
          <>
            <SearchArea a={current} plan={currentPlan} forecastArea={sim.data.stats.zone80_area_km2} nContacts={nContacts} />
            {currentPlan && <Orders plan={currentPlan} scenarios={s} assimilation={current} />}
          </>
        )}
      </>
    );

  return (
    <ConsoleLayout header={<AppHeader />} mapLabel="Interception map" panelLabel="Interception plan" map={map} panel={panel} />
  );
}
