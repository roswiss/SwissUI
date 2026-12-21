import type { Point } from "./model";
export type Vertex = Point & { in?: Point; out?: Point; link?: symbol; mode?: "free" | "mirror" | "smooth" };
export type Subpath = { points: Vertex[]; closed: boolean };
export type VectorAction = { action: string; path?: number; index?: number; layer?: number; [key: string]: unknown };
export function parseVector(layer: {type:string; d?:string}): Subpath[];
export function editScene<T extends { layers: unknown[] }>(scene:T, edits:VectorAction[]): T;
export function nearestSegment(paths:Subpath[], point:Point): {path:number; index:number; t:number; distance:number} | undefined;
