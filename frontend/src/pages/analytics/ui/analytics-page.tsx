import { Marker } from "react-map-gl/maplibre";
import { BacktrackLayers, useBacktrack } from "@/entities/backtrack";
import {
  bestFindToTrace,
  FindMarkers,
  findPlace,
  findTypeLabel,
  positionKind,
  positionLabel,
  useFinds,
  useValidation,
} from "@/entities/find";
import { useSession, type BacktrackTarget } from "@/entities/session";
import { contoursBBox } from "@/entities/simulation";
import { useNightSimulation } from "@/features/select-night";
import type { BacktrackResponse, FindFeature, FindsResponse, ValidationResponse } from "@/shared/api";
import { downloadJson } from "@/shared/lib/clipboard";
import { formatClock, formatCoord, formatDuration, formatLatLon, formatNightRange, formatShortDateTime, localTimeToIso } from "@/shared/lib/format";
import { unionBBox, type BBox } from "@/shared/lib/geo";
import {
  Button,
  DataSource,
  ErrorAlert,
  FindSymbol,
  LegendRow,
  LineSwatch,
  MapOverlay,
  Muted,
  PanelSection,
  Stat,
  SyntheticBadge,
} from "@/shared/ui";
import { AppHeader } from "@/widgets/app-header";
import { ConsoleLayout } from "@/widgets/console-layout";
import { MapView } from "@/widgets/map-view";
import styles from "./analytics-page.module.css";
import { AnalyticsSkeleton, BacktrackSkeleton, ScoreSkeleton } from "./analytics-skeleton";

/** When a find has no usable reported time, assume the cargo was found at 06:00 the morning after. */
const ASSUMED_FIND_TIME = "06:00";

function targetFromFind(f: FindFeature, night: string): BacktrackTarget | null {
  if (!f.geometry) return null;
  const [lon, lat] = f.geometry.coordinates;
  // `time_local` is free text ("23:45", "22:00-02:00", "night"); use it only when it is one time.
  const reported = f.properties.time_local?.trim() ?? "";
  const exactTime = /^\d{1,2}:\d{2}$/.test(reported) ? reported : null;
  const time = localTimeToIso(f.properties.night_of ?? night, exactTime ?? ASSUMED_FIND_TIME);
  if (!time) return null;
  return {
    find: { lat, lon, time },
    label: findPlace(f),
    exact: positionKind(f) === "exact" && f.properties.precision === "point",
    synthetic: false,
    timeAssumed: exactTime === null,
    eventId: f.properties.event_id,
  };
}

function defaultTarget(finds: FindsResponse | undefined, night: string | null): BacktrackTarget | null {
  if (!finds || !night) return null;
  const best = bestFindToTrace(finds.features);
  return best ? targetFromFind(best, night) : null;
}

function median(values: number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length / 2)] ?? null;
}

function LaunchAreas({ data }: { data: BacktrackResponse }) {
  const flight = median(
    data.launch_points.features.map((f) => f.properties.flight_duration_min).filter((v): v is number => v !== null),
  );
  return (
    <PanelSection title="Most likely launch areas">
      <ul className={styles.list}>
        {data.top_hotspots.map((h) => (
          <li key={h.rank} className={styles.hotspot}>
            <span className={styles.rank}>{h.rank}</span>
            <div className={styles.rowText}>
              <span className={styles.rowTitle}>Launch area {h.rank}</span>
              <span className={styles.mono}>
                {formatCoord(h.lat, "N", "S", 3)} {formatCoord(h.lon, "E", "W", 3)} · within {h.radius_km} km
              </span>
            </div>
            <span className={styles.value}>{Math.round(h.share * 100)}%</span>
          </li>
        ))}
      </ul>
      <Muted size={12}>
        {flight !== null ? `Median flight ${formatDuration(flight)}. ` : ""}For briefings and diplomatic notes, not for
        targeting.
      </Muted>
    </PanelSection>
  );
}

function HitBar({ label, value, muted }: { label: string; value: number | null; muted?: boolean }) {
  const pct = value === null ? "—" : `${Math.round(value * 100)}%`;
  return (
    <div className={muted ? styles.hitMuted : styles.hit}>
      <span>{label}</span>
      <div className={styles.hitTrack}>
        <div className={muted ? styles.hitFillMuted : styles.hitFill} style={{ width: value === null ? 0 : pct }} />
      </div>
      <span className={styles.hitValue}>{pct}</span>
    </div>
  );
}

/**
 * How the forecast did that night, using the two scores the contract recommends:
 * `scored` (hit rates on real balloon landings with a usable position) and
 * `district_lift` (district-only reports scored against their municipalities' area).
 */
function ForecastScore({ v }: { v: ValidationResponse }) {
  const { scored, district_lift: lift } = v;
  const side = Math.round(Math.sqrt(v.sector_km2));
  const lifted = lift.share_lift_gt1 == null ? 0 : Math.round(lift.share_lift_gt1 * lift.n_entries);
  const finds = (n: number) => `${n} find${n === 1 ? "" : "s"}`;

  return (
    <PanelSection title="How the forecast did that night">
      {scored.n_finds === 0 ? (
        <Muted size={12}>
          No balloon landing that night has a position precise enough to score against, so there are no hit rates.
        </Muted>
      ) : (
        <>
          <Muted size={12}>
            Balloon landings in Lithuania with a known spot, village or district that fell in the forecast’s most likely{" "}
            {side} × {side} km squares. Based on {finds(scored.n_finds)}.
          </Muted>
          {[
            { label: "In the best 20 squares", ens: scored.hit_rate_top20, base: scored.baseline_single_trajectory_top20 },
            { label: "In the best 50 squares", ens: scored.hit_rate_top50, base: scored.baseline_single_trajectory_top50 },
          ].map((h) => (
            <div key={h.label} className={styles.hitGroup}>
              <span className={styles.hitLabel}>{h.label}</span>
              <HitBar label="TENET" value={h.ens} />
              <HitBar label="One trajectory" value={h.base} muted />
            </div>
          ))}
        </>
      )}

      {lift.n_entries > 0 && (
        <div className={styles.hitGroup}>
          <span className={styles.hitLabel}>Reports given only by district</span>
          <Muted size={12}>
            The forecast put more weight than an even guess on the reported districts in {lifted} of{" "}
            {finds(lift.n_entries)}
            {lift.median_lift != null && <>; typical lift {lift.median_lift.toFixed(1)}×</>}. Above 1× means the
            forecast pointed at the right districts.
          </Muted>
        </div>
      )}
    </PanelSection>
  );
}

function FindsTable({
  night,
  finds,
  validation,
  selectedId,
  onSelect,
}: {
  night: string;
  finds: FindsResponse;
  validation: ValidationResponse | undefined;
  selectedId: string | undefined;
  onSelect: (f: FindFeature) => void;
}) {
  /** Sector rank, only for finds the score actually uses (the legacy rank treats every report as a point). */
  const used = new Set(validation?.scored.finds_used ?? []);
  const rankOf = (id: string) =>
    used.has(id) ? (validation?.finds.find((h) => h.event_id === id)?.sector_rank ?? null) : null;
  return (
    <PanelSection title={`Finds, night of ${formatNightRange(night)}`}>
      <div className={styles.tableWrap}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col">Place</th>
              <th scope="col">Position</th>
              <th scope="col" className={styles.right}>
                Sector
              </th>
            </tr>
          </thead>
          <tbody>
            {finds.features.map((f) => {
              const rank = rankOf(f.properties.event_id);
              const selected = f.properties.event_id === selectedId;
              const typeTag = findTypeLabel(f);
              return (
                <tr key={f.id} className={selected ? styles.selected : undefined}>
                  <td>
                    {f.geometry ? (
                      <button
                        type="button"
                        className={styles.rowButton}
                        aria-pressed={selected}
                        onClick={() => onSelect(f)}
                        title="Trace this find back"
                      >
                        {findPlace(f)}
                      </button>
                    ) : (
                      findPlace(f)
                    )}
                    {typeTag && <span className={styles.typeTag}>{typeTag}</span>}
                  </td>
                  <td className={styles.mono}>{positionLabel(f)}</td>
                  <td
                    className={`${styles.right} ${rank !== null && rank <= 20 ? styles.monoStrong : styles.mono}`}
                    title={used.has(f.properties.event_id) ? undefined : "Not used in the score"}
                  >
                    {rank === null ? "—" : `#${rank}`}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {finds.features.length === 0 && <Muted size={12}>No finds recorded for this night.</Muted>}
    </PanelSection>
  );
}

export function AnalyticsPage() {
  const { night, scenarios, simulation: sim, regionBBox } = useNightSimulation();
  const finds = useFinds(night);
  const validation = useValidation(sim.data?.simulation_id);
  const chosen = useSession((s) => s.backtrack);
  const setBacktrack = useSession((s) => s.setBacktrack);

  const target = chosen ?? defaultTarget(finds.data, night);
  const backtrack = useBacktrack(target?.find);
  const bt = backtrack.data;

  const fitTo: BBox | null =
    unionBBox(
      bt ? contoursBBox(bt.launch_contours) : null,
      target ? [target.find.lon, target.find.lat, target.find.lon, target.find.lat] : null,
    ) ?? regionBBox;

  const findTime = target?.find.time ? new Date(target.find.time) : null;

  const map = (
    <MapView fitTo={fitTo} attribution="C3S ERA5, reversed · finds geocoded approximately">
      {bt && <BacktrackLayers data={bt} />}
      {finds.data && <FindMarkers finds={finds.data.features} hideId={target?.eventId} />}
      {target && (
        <Marker longitude={target.find.lon} latitude={target.find.lat} anchor="center">
          <FindSymbol exact={target.exact} selected label={findTime ? `Find · ${formatClock(findTime)}` : "Find · time unknown"} />
        </Marker>
      )}
      <MapOverlay corner="bottom-left">
        <LegendRow swatch={<LineSwatch color="#4C8DFF" width={3} />}>Launch area, 80%</LegendRow>
        <LegendRow
          swatch={
            <svg width="24" height="12">
              <circle cx="6" cy="6" r="1.6" fill="#9CC0FF" />
              <circle cx="13" cy="4" r="1.6" fill="#9CC0FF" />
              <circle cx="18" cy="8" r="1.6" fill="#9CC0FF" />
            </svg>
          }
        >
          Launch point, traced back
        </LegendRow>
        <LegendRow
          swatch={
            <svg width="24" height="16">
              <path d="M12 2l6 6-6 6-6-6z" fill="#E6E8EB" />
            </svg>
          }
        >
          Find, exact position
        </LegendRow>
        <LegendRow
          swatch={
            <svg width="24" height="16">
              <path d="M12 2l6 6-6 6-6-6z" fill="none" stroke="#E6E8EB" strokeWidth="1.4" strokeDasharray="2.5 2" />
            </svg>
          }
        >
          Find, approximate
        </LegendRow>
      </MapOverlay>
    </MapView>
  );

  const exportPack = () => {
    downloadJson(`tenet-evidence-${night ?? "night"}.json`, {
      generated_at: new Date().toISOString(),
      night,
      find: target,
      backtrack: bt ?? null,
      validation: validation.data ?? null,
      simulation: sim.data
        ? { simulation_id: sim.data.simulation_id, stats: sim.data.stats, meta: sim.data.meta }
        : null,
    });
  };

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
  else if (finds.isError)
    panel = (
      <ErrorAlert
        error={finds.error}
        title="We couldn’t load the night’s finds"
        onRetry={() => void finds.refetch()}
        retrying={finds.isFetching}
      />
    );
  else if (!finds.data) panel = <AnalyticsSkeleton />;
  else
    panel = (
      <>
        <div className={styles.intro}>
          <div className={styles.titleRow}>
            <h1 className={styles.title}>Where it was launched</h1>
            {(target?.synthetic || bt?.meta.synthetic) && <SyntheticBadge />}
          </div>
          {target && findTime ? (
            <>
              <span className={styles.subtitle}>
                Find in {target.label}, {formatShortDateTime(findTime)}
              </span>
              <span className={styles.coords}>
                {formatLatLon(target.find.lat, target.find.lon)} ·{" "}
                {target.synthetic
                  ? "synthetic cargo at the target sector"
                  : `${target.exact ? "exact" : "approximate"} position${target.timeAssumed ? ", time assumed" : ""}`}
              </span>
            </>
          ) : (
            <Muted>No find with a position for this night. Trace one from the Intercept screen.</Muted>
          )}
          {bt && <DataSource meta={bt.meta} />}
        </div>

        {backtrack.isError && (
          <ErrorAlert
            error={backtrack.error}
            title="We couldn’t trace where it was launched"
            onRetry={() => void backtrack.refetch()}
            retrying={backtrack.isFetching}
          />
        )}
        {target && backtrack.isPending && <BacktrackSkeleton />}
        {bt && (
          <>
            <PanelSection>
              <Stat value={`${Math.round(bt.share_in_belarus * 100)}%`} tone="friendly">
                of {bt.launch_points.features.length.toLocaleString("en-US").replace(/,/g, " ")} traced-back
                launch points are in Belarus
              </Stat>
            </PanelSection>
            <LaunchAreas data={bt} />
          </>
        )}

        {validation.isError && (
          <ErrorAlert
            error={validation.error}
            title="We couldn’t check the forecast against the finds"
            onRetry={() => void validation.refetch()}
            retrying={validation.isFetching}
          />
        )}
        {validation.isLoading && <ScoreSkeleton />}
        {validation.data && <ForecastScore v={validation.data} />}

        <FindsTable
          night={night ?? ""}
          finds={finds.data}
          validation={validation.data}
          selectedId={target?.eventId}
          onSelect={(f) => night && setBacktrack(targetFromFind(f, night))}
        />

        <Button variant="ghost" className={styles.export} disabled={!bt} onClick={exportPack}>
          Export evidence pack
        </Button>
      </>
    );

  return (
    <ConsoleLayout header={<AppHeader />} mapLabel="Back-tracking map" panelLabel="Find analysis" map={map} panel={panel} />
  );
}
