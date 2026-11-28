import { create } from "zustand";
import type { FieldFindRequest, FieldFindResponse } from "@/shared/api";
import { vilniusDateTimeParts } from "@/shared/lib/format";

export type FindType = FieldFindRequest["type"];
export type PositionSource = FieldFindRequest["position_source"];

/** Nominal accuracy for a map click; the contract's demo find uses the same. */
export const MAP_CLICK_ACCURACY_M = 15;

export type ReportDraft = {
  open: boolean;
  lat: number | null;
  lon: number | null;
  accuracyM: number | null;
  source: PositionSource;
  /** Vilnius-local date and time of the find. */
  date: string;
  time: string;
  type: FindType;
  packs: string;
  notes: string;
  /**
   * Idempotency key: minted on the first send of these exact fields and reused on retries,
   * so a double tap or a retry after a timeout never stores the report twice.
   */
  requestId: string | null;
  locating: boolean;
  geoError: string | null;
  /** The server's answer to the last report sent from this tab. */
  result: FieldFindResponse | null;
};

type DraftState = ReportDraft & {
  start: (demo?: FieldFindRequest | null) => void;
  close: () => void;
  setResult: (result: FieldFindResponse) => void;
  set: (patch: Partial<ReportDraft>) => void;
  placeOnMap: (lat: number, lon: number) => void;
  useDeviceLocation: () => void;
  mintRequestId: () => string;
};

function now(): Pick<ReportDraft, "date" | "time"> {
  return vilniusDateTimeParts(new Date());
}

function newId(): string {
  // crypto.randomUUID needs a secure context; a phone on plain http over the LAN may lack it.
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `r-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

const EMPTY: ReportDraft = {
  open: false,
  lat: null,
  lon: null,
  accuracyM: null,
  source: "map_click",
  date: "",
  time: "",
  type: "balloon",
  packs: "",
  notes: "",
  requestId: null,
  locating: false,
  geoError: null,
  result: null,
};

function geoErrorText(err: GeolocationPositionError): string {
  if (err.code === err.PERMISSION_DENIED) {
    return window.isSecureContext
      ? "Location access is blocked. Allow it for this site in the browser, or click the map instead."
      : "The browser only shares location over HTTPS. Open the console over HTTPS, or click the map instead.";
  }
  if (err.code === err.TIMEOUT) return "The phone couldn’t get a fix in time. Step outside or try again, or click the map.";
  return "The phone couldn’t work out its position. Try again, or click the map instead.";
}

export const useReportDraft = create<DraftState>()((set, get) => ({
  ...EMPTY,

  /** Open the form; prefill the night's demo find when the API gives one. */
  start: (demo) => {
    if (demo) {
      const parts = vilniusDateTimeParts(new Date(demo.time));
      set({
        ...EMPTY,
        open: true,
        lat: demo.lat,
        lon: demo.lon,
        accuracyM: demo.accuracy_m,
        source: demo.position_source,
        ...parts,
        type: demo.type,
        packs: demo.packs == null ? "" : String(demo.packs),
        notes: demo.notes ?? "",
      });
      return;
    }
    set({ ...EMPTY, open: true, ...now() });
  },

  close: () => set({ ...EMPTY }),

  setResult: (result) => set({ result, open: false, requestId: null }),

  // Any change makes it a different report, so it gets a new idempotency key on send.
  set: (patch) => set({ ...patch, requestId: null }),

  placeOnMap: (lat, lon) =>
    set({ lat, lon, source: "map_click", accuracyM: MAP_CLICK_ACCURACY_M, geoError: null, requestId: null }),

  /** Phone GNSS fix (Galileo-enabled receivers use Galileo with GPS and others); time = now. */
  useDeviceLocation: () => {
    if (!("geolocation" in navigator)) {
      set({ geoError: "This browser can’t share its location. Click the map instead." });
      return;
    }
    set({ locating: true, geoError: null });
    navigator.geolocation.getCurrentPosition(
      (pos) =>
        set({
          lat: pos.coords.latitude,
          lon: pos.coords.longitude,
          accuracyM: pos.coords.accuracy,
          source: "gnss",
          ...now(),
          locating: false,
          requestId: null,
        }),
      (err) => set({ locating: false, geoError: geoErrorText(err) }),
      { enableHighAccuracy: true, timeout: 20_000, maximumAge: 0 },
    );
  },

  mintRequestId: () => {
    const existing = get().requestId;
    if (existing) return existing;
    const id = newId();
    set({ requestId: id });
    return id;
  },
}));
