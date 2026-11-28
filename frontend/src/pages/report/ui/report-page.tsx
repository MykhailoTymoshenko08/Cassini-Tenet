import { useEffect } from "react";
import { Marker } from "react-map-gl/maplibre";
import { BacktrackLayers, LaunchAreas } from "@/entities/backtrack";
import { AllReports, FindMarkers, positionLine, useFinds, useLaunchStats } from "@/entities/find";
import { useScenarios } from "@/entities/scenario";
import { useSession, type BacktrackTarget } from "@/entities/session";
import { contoursBBox } from "@/entities/simulation";
import { ReportFindForm, ReportMarker, useReportDraft } from "@/features/report-find";
import { useActiveNight } from "@/features/select-night";
import type { FieldFindResponse } from "@/shared/api";
import { formatClock, formatLatLon, formatShortDateTime, localTimeToIso } from "@/shared/lib/format";
import { unionBBox, type BBox } from "@/shared/lib/geo";
import { navigate, routes } from "@/shared/lib/router";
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
import { Skeleton, SkeletonGroup, SkeletonText } from "@/shared/ui/skeleton";
import { AppHeader } from "@/widgets/app-header";
import { ConsoleLayout } from "@/widgets/console-layout";
import { MapView } from "@/widgets/map-view";
import styles from "./report-page.module.css";

/** When the find was made: the back-track's time, else the report's local time on its night. */
function findTimeOf(res: FieldFindResponse): string {
  const p = res.find.properties;
  return res.backtrack?.find.time ?? localTimeToIso(p.night_of ?? "", p.time_local ?? "") ?? res.meta.generated_at;
}

/** The report as an Analytics target, for "Open in Analytics". */
function targetFromReport(res: FieldFindResponse): BacktrackTarget | null {
  const p = res.find.properties;
  const coords = res.find.geometry?.coordinates;
  if (!coords) return null;
  const [lon, lat] = coords;
  return {
    find: { lat, lon, time: findTimeOf(res) },
    label: "Field report",
    exact: true,
    synthetic: p.synthetic ?? p.position_source === "map_click",
    eventId: p.event_id,
    fieldReportId: p.event_id,
    positionNote: p.position_note ?? null,
    accuracyM: p.accuracy_m ?? null,
    warnings: res.meta.warnings ?? undefined,
  };
}

/** About 5 km around a point, so a freshly placed find is shown up close. */
function around(lat: number, lon: number): BBox {
  return [lon - 0.08, lat - 0.05, lon + 0.08, lat + 0.05];
}

function FormSkeleton() {
  return (
    <SkeletonGroup label="Opening the report form…">
      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <Skeleton width="56%" height={28} />
        <SkeletonText lines={2} height={14} />
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <Skeleton width="30%" height={18} />
        <Skeleton width={160} height={44} />
        <Skeleton height={64} />
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
        <Skeleton height={44} />
        <Skeleton height={44} />
      </div>
      <Skeleton height={48} />
    </SkeletonGroup>
  );
}

/** The answer to a report: where the find is, how its position was taken, and where it came from. */
function ReportResult({
  res,
  onAnother,
  onOpenAnalytics,
}: {
  res: FieldFindResponse;
  onAnother: () => void;
  onOpenAnalytics: () => void;
}) {
  const p = res.find.properties;
  const coords = res.find.geometry?.coordinates;
  const launchStats = useLaunchStats();
  const bt = res.backtrack;
  const warnings = res.meta.warnings ?? [];

  return (
    <>
      <div className={styles.intro}>
        <div className={styles.titleRow}>
          <h1 className={styles.title}>Find reported</h1>
          {p.synthetic && <SyntheticBadge />}
        </div>
        <span className={styles.subtitle}>
          Field report {p.event_id}, {formatShortDateTime(new Date(findTimeOf(res)))}
        </span>
        {coords && (
          <span className={styles.coords}>
            {formatLatLon(coords[1], coords[0])}
            {p.accuracy_m != null && ` · ±${Math.round(p.accuracy_m)} m`}
          </span>
        )}
        {positionLine(p.position_note) && <span className={styles.positionNote}>{positionLine(p.position_note)}</span>}
        {warnings.length > 0 && (
          <ul className={styles.warnings}>
            {warnings.map((w) => (
              <li key={w}>{w}</li>
            ))}
          </ul>
        )}
        <DataSource meta={bt?.meta ?? res.meta} />
      </div>

      {bt ? (
        <>
          <PanelSection>
            <Stat value={`${Math.round(bt.share_in_belarus * 100)}%`} tone="friendly">
              of {bt.launch_points.features.length.toLocaleString("en-US").replace(/,/g, " ")} traced-back launch
              points are in Belarus
            </Stat>
          </PanelSection>
          <LaunchAreas data={bt} />
        </>
      ) : (
        <PanelSection>
          <Muted size={14}>
            The report is stored, but the server couldn’t work out its launch zone, so there’s nothing to draw yet.
          </Muted>
        </PanelSection>
      )}

      {launchStats.data && launchStats.data.n_finds_used > 0 && <AllReports stats={launchStats.data} />}

      <div className={styles.actions}>
        <Button onClick={onAnother}>Report another find</Button>
        <Button variant="ghost" onClick={onOpenAnalytics}>
          Open in Analytics
        </Button>
      </div>
    </>
  );
}

/**
 * "Report find" tab: a guard at the cargo sends its position (phone GNSS, Galileo-enabled;
 * or a map click in the demo) and the time; the server stores it and answers with the
 * launch zone, drawn here straight away.
 */
export function ReportPage() {
  const night = useActiveNight();
  const scenarios = useScenarios();
  const finds = useFinds(night);
  const draft = useReportDraft();
  const setNight = useSession((s) => s.setNight);
  const setBacktrack = useSession((s) => s.setBacktrack);
  const result = draft.result;

  const demoFind = scenarios.data?.nights.find((n) => n.night === night)?.demo_find ?? null;

  // First visit: open the form, prefilled with the night's demo find when there is one.
  useEffect(() => {
    if (!scenarios.data || draft.open || draft.result) return;
    useReportDraft.getState().start(demoFind);
  }, [scenarios.data, demoFind, draft.open, draft.result]);

  const onReported = (res: FieldFindResponse) => {
    draft.setResult(res);
    const nightOf = res.find.properties.night_of;
    // Show it among its own night's finds when that night is one of the demo nights.
    if (nightOf && nightOf !== night && scenarios.data?.nights.some((n) => n.night === nightOf)) setNight(nightOf);
  };

  const openInAnalytics = () => {
    if (!result) return;
    setBacktrack(targetFromReport(result));
    navigate(routes.analytics);
  };

  const b = scenarios.data?.bounds;
  const regionBBox: BBox | null = b ? [b.lon_min, b.lat_min, b.lon_max, b.lat_max] : null;
  const coords = result?.find.geometry?.coordinates;
  const fitTo: BBox | null = result
    ? unionBBox(
        result.backtrack ? contoursBBox(result.backtrack.launch_contours) : null,
        coords ? [coords[0], coords[1], coords[0], coords[1]] : null,
      )
    : draft.lat !== null && draft.lon !== null
      ? around(draft.lat, draft.lon)
      : regionBBox;

  const map = (
    <MapView
      fitTo={fitTo}
      attribution="C3S ERA5, reversed"
      cursor={result ? undefined : "crosshair"}
      onClick={result ? undefined : ({ lat, lng }) => draft.placeOnMap(lat, lng)}
    >
      {result?.backtrack && <BacktrackLayers data={result.backtrack} />}
      {finds.data && <FindMarkers finds={finds.data.features} hideId={result?.find.properties.event_id} />}
      {result && coords ? (
        <Marker longitude={coords[0]} latitude={coords[1]} anchor="center">
          <FindSymbol exact selected label={`Find · ${formatClock(new Date(findTimeOf(result)))}`} />
        </Marker>
      ) : (
        <ReportMarker />
      )}
      <MapOverlay corner="bottom-left">
        {result ? (
          <>
            <LegendRow swatch={<LineSwatch color="#4C8DFF" width={3} />}>Launch area, 80%</LegendRow>
            <LegendRow
              swatch={
                <svg width="24" height="16">
                  <path d="M12 2l6 6-6 6-6-6z" fill="#E6E8EB" />
                </svg>
              }
            >
              Reported find
            </LegendRow>
          </>
        ) : (
          <span>Click the map where the cargo was found.</span>
        )}
      </MapOverlay>
    </MapView>
  );

  let panel;
  if (scenarios.isError)
    panel = (
      <ErrorAlert
        error={scenarios.error}
        title="We couldn’t open the report form"
        onRetry={() => void scenarios.refetch()}
        retrying={scenarios.isFetching}
      />
    );
  else if (!scenarios.data) panel = <FormSkeleton />;
  else if (result)
    panel = <ReportResult res={result} onAnother={() => draft.start(null)} onOpenAnalytics={openInAnalytics} />;
  else
    panel = (
      <ReportFindForm
        scenarios={scenarios.data}
        onReported={onReported}
        onCancel={() => draft.start(null)}
        cancelLabel="Clear"
      />
    );

  return (
    <ConsoleLayout header={<AppHeader />} mapLabel="Report map" panelLabel="Report a find" map={map} panel={panel} />
  );
}
