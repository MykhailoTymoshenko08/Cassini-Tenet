import type { components } from "./schema";

/** Short aliases for the contract schemas (contracts/openapi.json). */
type S = components["schemas"];

export type Meta = S["Meta"];
export type Scenarios = S["Scenarios"];
export type ScenarioNight = S["ScenarioNight"];
export type ScenarioCrew = S["ScenarioCrew"];
export type Crew = S["Crew"];
export type Agency = S["Crew"]["agency"];
export type StageRequest = S["StageRequest"];
export type StageResponse = S["StageResponse"];
export type StagePosition = S["StagePosition"];
export type StagingCollection = S["StagingCollection"];
export type StagingComparison = S["StagingComparison"];
export type StagingMode = S["StagingProps"]["mode"];
export type NamedPlace = S["NamedPlace"];
export type Airport = S["Airport"];
export type Bounds = S["Bounds"];

export type SimulationResponse = S["SimulationResponse"];
export type AssimilationResponse = S["AssimilationResponse"];
export type Observation = S["Observation"];
export type ContourCollection = S["ContourCollection"];
export type HeatmapCollection = S["HeatmapCollection"];
export type ParticleCollection = S["ParticleCollection"];
export type LandcoverShares = S["LandcoverShares"];

export type PlanRequest = S["PlanRequest"];
export type PlanResponse = S["PlanResponse"];
export type RouteProps = S["RouteProps"];
export type CheckpointFeature = S["CheckpointFeature"];

/** A find for /backtrack; time is optional (null: landings are sampled over the incident night). */
export type Find = S["BacktrackFind"];
export type FindFeature = S["FindFeature"];
export type FindsResponse = S["FindsResponse"];
export type BacktrackResponse = S["BacktrackResponse"];
export type Hotspot = S["Hotspot"];
export type ValidationResponse = S["ValidationResponse"];
export type ScoredValidation = S["ScoredValidation"];
export type DistrictLift = S["DistrictLift"];
export type FindProps = S["FindProps"];
export type FieldFindRequest = S["FieldFindRequest"];
export type FieldFindResponse = S["FieldFindResponse"];
export type FindDetailResponse = S["FindDetailResponse"];
export type LaunchStatsResponse = S["LaunchStatsResponse"];
export type PlanKpi = S["PlanKpi"];

export type LandcoverLayer = S["LandcoverLayer"];
export type LandcoverClass = S["LegendItem"]["class"];
export type LegendItem = S["LegendItem"];
export type Health = S["Health"];

/** A Polygon or MultiPolygon, as used by contour features. */
export type AreaGeometry = S["Polygon"] | S["MultiPolygon"];
