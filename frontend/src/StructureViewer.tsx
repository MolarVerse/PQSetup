import {
  Box,
  ChevronDown,
  ChevronRight,
  Focus,
  Move3d,
  Rotate3d,
} from "lucide-react";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
} from "react";
import ChemicalFormula from "./ChemicalFormula";
import type { Atom, Structure, StructureAnalysis } from "./types";
import { useResolvedScheme } from "@molarverse/pq-design";

const SHOW_STRUCTURE_KEY = "pqsetup.showStructure";
const VIEWER_HEIGHT_KEY = "pqsetup.viewerHeight";
const VIEWER_HEIGHT_DEFAULT = 280;
const VIEWER_HEIGHT_MIN = 140;
const VIEWER_HEIGHT_MAX = 640;

function readStoredShowStructure(): boolean {
  try {
    return window.localStorage.getItem(SHOW_STRUCTURE_KEY) === "1";
  } catch {
    return false;
  }
}

function writeStoredShowStructure(open: boolean) {
  try {
    window.localStorage.setItem(SHOW_STRUCTURE_KEY, open ? "1" : "0");
  } catch {
    /* private mode / blocked storage */
  }
}

function readStoredViewerHeight(): number {
  try {
    const raw = window.localStorage.getItem(VIEWER_HEIGHT_KEY);
    if (raw == null) return VIEWER_HEIGHT_DEFAULT;
    const value = Number(raw);
    if (!Number.isFinite(value)) return VIEWER_HEIGHT_DEFAULT;
    return Math.min(VIEWER_HEIGHT_MAX, Math.max(VIEWER_HEIGHT_MIN, value));
  } catch {
    return VIEWER_HEIGHT_DEFAULT;
  }
}

function writeStoredViewerHeight(height: number) {
  try {
    window.localStorage.setItem(VIEWER_HEIGHT_KEY, String(Math.round(height)));
  } catch {
    /* private mode / blocked storage */
  }
}

interface StructureViewerProps {
  analysis: StructureAnalysis;
  /** Bump after a successful import to auto-expand once per session. */
  importNonce?: number;
  /** Initial open state override (tests). */
  defaultOpen?: boolean;
  variant?: "inline" | "stage";
  /** Always-open inline canvas without its own heading (page embeds). */
  chromeless?: boolean;
}

export type Point3 = [number, number, number];
type ViewPreset = "free" | "xy" | "xz" | "yz";
export type FitTarget = "atoms" | "cell";

const ATOM_RADIUS_MIN = 3;
// viewBox units; small molecules fill the stage, so a tighter cap left
// them as dots on long sticks.
const ATOM_RADIUS_MAX = 34;
const VIEW_FIT_PADDING = 1.12;
const CELL_FIT_FRACTION = 0.9;

const ELEMENT_COLORS: Record<string, string> = {
  H: "#d8ddd9",
  C: "#4b5560",
  N: "#315fbc",
  O: "#d94a42",
  F: "#55a65c",
  P: "#de8d31",
  S: "#d7b52f",
  Cl: "#4c9a59",
  Zn: "#6d79a8",
};

// Elements whose light-theme color disappears on a dark background.
const DARK_ELEMENT_COLORS: Record<string, string> = {
  C: "#9aa5b0",
};

const ELEMENT_RADII: Record<string, number> = {
  H: 0.31,
  C: 0.76,
  N: 0.71,
  O: 0.66,
  F: 0.57,
  P: 1.07,
  S: 1.05,
  Cl: 1.02,
  Zn: 1.22,
};

interface RotationTrig {
  cosX: number;
  sinX: number;
  cosY: number;
  sinY: number;
}

function rotationTrig(rotationX: number, rotationY: number): RotationTrig {
  return {
    cosX: Math.cos(rotationX),
    sinX: Math.sin(rotationX),
    cosY: Math.cos(rotationY),
    sinY: Math.sin(rotationY),
  };
}

function rotatePoint(point: Point3, trig: RotationTrig): Point3 {
  const [x, y, z] = point;
  const x1 = x * trig.cosY + z * trig.sinY;
  const z1 = -x * trig.sinY + z * trig.cosY;
  return [
    x1,
    y * trig.cosX - z1 * trig.sinX,
    y * trig.sinX + z1 * trig.cosX,
  ];
}

/**
 * The x/y/z gizmo, rotated exactly like the atoms so it always shows where
 * the structure's axes point. Sorted back to front; `front` dims axes that
 * point away from the viewer.
 */
function axisTriad(rotation: [number, number]) {
  const length = 28;
  const trig = rotationTrig(rotation[0], rotation[1]);
  return (["x", "y", "z"] as const)
    .map((name, index) => {
      const unit: Point3 = [0, 0, 0];
      unit[index] = 1;
      const [x, y, z] = rotatePoint(unit, trig);
      return { name, x: x * length, y: -y * length, z, front: z >= 0 };
    })
    .sort((left, right) => left.z - right.z);
}

function distance(left: Atom, right: Atom): number {
  return Math.hypot(
    left.position[0] - right.position[0],
    left.position[1] - right.position[1],
    left.position[2] - right.position[2],
  );
}

function cellCorners(cell: Point3[]): Point3[] {
  const [a, b, c] = cell;
  const corners: Point3[] = [];
  for (const i of [-0.5, 0.5]) {
    for (const j of [-0.5, 0.5]) {
      for (const k of [-0.5, 0.5]) {
        corners.push([
          i * a[0] + j * b[0] + k * c[0],
          i * a[1] + j * b[1] + k * c[1],
          i * a[2] + j * b[2] + k * c[2],
        ]);
      }
    }
  }
  return corners;
}

const CELL_EDGES: [number, number][] = [
  [0, 1],
  [0, 2],
  [0, 4],
  [1, 3],
  [1, 5],
  [2, 3],
  [2, 6],
  [3, 7],
  [4, 5],
  [4, 6],
  [5, 7],
  [6, 7],
];

const VIEW_ATOM_LIMIT = 1200;
const DRAG_ATOM_LIMIT = 300;

export interface Bond {
  left: number;
  right: number;
}

export interface GeometryAtom {
  atom: Atom;
  index: number;
  position: Point3;
  elementRadius: number;
}

export interface SceneGeometry {
  atoms: GeometryAtom[];
  corners: Point3[];
  fitRadius: number;
  maxElementRadius: number;
  sampled: boolean;
}

export interface ProjectedAtom {
  atom: Atom;
  index: number;
  x: number;
  y: number;
  z: number;
  baseRadius: number;
}

export interface ProjectedScene {
  atoms: ProjectedAtom[];
  positionMap: Map<number, ProjectedAtom>;
  cell: { x: number; y: number; z: number }[];
}

const EMPTY_BONDS: Bond[] = [];
const EMPTY_SCENE: ProjectedScene = {
  atoms: [],
  positionMap: new Map(),
  cell: [],
};

export function computeBonds(atoms: Atom[]): Bond[] {
  const bonds: Bond[] = [];
  if (atoms.length <= 280) {
    for (let i = 0; i < atoms.length; i += 1) {
      for (let j = i + 1; j < atoms.length; j += 1) {
        const cutoff =
          1.2 *
          ((ELEMENT_RADII[atoms[i].symbol] ?? 0.8) +
            (ELEMENT_RADII[atoms[j].symbol] ?? 0.8));
        const separation = distance(atoms[i], atoms[j]);
        if (separation > 0.2 && separation <= cutoff) {
          bonds.push({ left: i, right: j });
        }
      }
    }
  }
  return bonds;
}

export function buildSceneGeometry(
  structure: Structure,
  displayCell: boolean,
  fitTarget: FitTarget,
  optimizing: boolean,
): SceneGeometry {
  const allAtoms = structure.atoms;
  // Fewer atoms while dragging keeps rotation smooth on phones.
  const limit = optimizing ? DRAG_ATOM_LIMIT : VIEW_ATOM_LIMIT;
  const stride = Math.max(1, Math.ceil(allAtoms.length / limit));
  const sampledAtoms: { atom: Atom; index: number }[] = [];
  for (let index = 0; index < allAtoms.length; index += stride) {
    sampledAtoms.push({ atom: allAtoms[index], index });
  }
  const corners =
    displayCell && structure.cell ? cellCorners(structure.cell) : [];
  let center: Point3 = [0, 0, 0];
  if (
    !(fitTarget === "cell" && displayCell && structure.cell) &&
    sampledAtoms.length > 0
  ) {
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    let minZ = Infinity;
    let maxZ = -Infinity;
    for (const { atom } of sampledAtoms) {
      const [x, y, z] = atom.position;
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
      if (z < minZ) minZ = z;
      if (z > maxZ) maxZ = z;
    }
    center = [(minX + maxX) / 2, (minY + maxY) / 2, (minZ + maxZ) / 2];
  }
  let maxElementRadius = 0;
  let atomExtent = 0.01;
  const atoms: GeometryAtom[] = sampledAtoms.map(({ atom, index }) => {
    const position: Point3 = [
      atom.position[0] - center[0],
      atom.position[1] - center[1],
      atom.position[2] - center[2],
    ];
    const extent = Math.hypot(position[0], position[1], position[2]);
    if (extent > atomExtent) atomExtent = extent;
    const elementRadius = ELEMENT_RADII[atom.symbol] ?? 0.8;
    if (elementRadius > maxElementRadius) maxElementRadius = elementRadius;
    return { atom, index, position, elementRadius };
  });
  const centeredCorners: Point3[] = corners.map((point) => [
    point[0] - center[0],
    point[1] - center[1],
    point[2] - center[2],
  ]);
  let fitRadius = 1;
  if (atoms.length > 0) {
    fitRadius = atomExtent * VIEW_FIT_PADDING;
    if (fitTarget === "cell" && centeredCorners.length > 0) {
      const cellExtent = Math.max(
        ...centeredCorners.map((point) =>
          Math.hypot(point[0], point[1], point[2]),
        ),
      );
      fitRadius = Math.max(fitRadius, cellExtent * CELL_FIT_FRACTION);
    }
  } else if (centeredCorners.length > 0) {
    fitRadius = Math.max(
      ...centeredCorners.map((point) =>
        Math.hypot(point[0], point[1], point[2]),
      ),
    );
  }
  fitRadius = Math.max(fitRadius, 0.75);
  return {
    atoms,
    corners: centeredCorners,
    fitRadius,
    maxElementRadius,
    sampled: allAtoms.length > VIEW_ATOM_LIMIT,
  };
}

export function projectScene(
  geometry: SceneGeometry,
  rotation: [number, number],
  zoom: number,
): ProjectedScene {
  const scale = (155 / geometry.fitRadius) * zoom;
  const maxElementDrawRadius = Math.max(
    geometry.maxElementRadius * scale,
    0.001,
  );
  const atomDrawScale =
    maxElementDrawRadius > ATOM_RADIUS_MAX
      ? ATOM_RADIUS_MAX / maxElementDrawRadius
      : 1;
  const trig = rotationTrig(rotation[0], rotation[1]);
  const project = (point: Point3) => {
    const rotated = rotatePoint(point, trig);
    return {
      x: 300 + rotated[0] * scale,
      y: 205 - rotated[1] * scale,
      z: rotated[2],
    };
  };
  const atoms = geometry.atoms
    .map(({ atom, index, position, elementRadius }) => {
      const projected = project(position);
      const baseRadius = elementRadius * scale * atomDrawScale;
      return {
        atom,
        index,
        ...projected,
        baseRadius: Math.max(ATOM_RADIUS_MIN, baseRadius),
      };
    })
    .sort((left, right) => left.z - right.z);
  const cell = geometry.corners.map(project);
  const positionMap = new Map(atoms.map((atom) => [atom.index, atom]));
  return { atoms, positionMap, cell };
}

export default function StructureViewer({
  analysis,
  importNonce = 0,
  defaultOpen,
  variant = "inline",
  chromeless = false,
}: StructureViewerProps) {
  const scheme = useResolvedScheme();
  const isStage = variant === "stage";
  const [open, setOpen] = useState(
    () => defaultOpen ?? readStoredShowStructure(),
  );
  const showViewer = isStage || chromeless || open;
  const [stageHeight, setStageHeight] = useState(readStoredViewerHeight);
  const [optimizing, setOptimizing] = useState(false);
  const stageHeightRef = useRef(stageHeight);
  stageHeightRef.current = stageHeight;
  const [rotation, setRotation] = useState<[number, number]>([-0.42, 0.58]);
  const [zoom, setZoom] = useState(1);
  const [fitTarget, setFitTarget] = useState<FitTarget>("atoms");
  const [showGeneratedCell, setShowGeneratedCell] = useState(false);
  const stage = useRef<SVGSVGElement>(null);
  const drag = useRef<{ x: number; y: number; rx: number; ry: number } | null>(
    null,
  );
  const pendingRotation = useRef<[number, number] | null>(null);
  const rotationFrame = useRef<number | null>(null);
  useEffect(() => () => {
    if (rotationFrame.current !== null) cancelAnimationFrame(rotationFrame.current);
  }, []);
  const heightDrag = useRef<{ startY: number; startHeight: number } | null>(
    null,
  );
  const importNudged = useRef(false);

  useEffect(() => {
    if (!open || isStage || chromeless) return;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      const target = event.target as HTMLElement | null;
      if (target?.matches("input, textarea, select, [contenteditable=true]")) {
        return;
      }
      event.preventDefault();
      setOpen(false);
      writeStoredShowStructure(false);
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, isStage, chromeless]);

  useEffect(() => {
    if (!importNonce || importNudged.current) return;
    importNudged.current = true;
    setOpen(true);
  }, [importNonce]);

  useEffect(() => {
    if (!showViewer) return;
    const element = stage.current;
    if (!element) return;
    function handleWheel(event: WheelEvent) {
      event.preventDefault();
      setZoom((value) =>
        Math.min(
          2.5,
          Math.max(0.45, value * (event.deltaY > 0 ? 0.9 : 1.1)),
        ),
      );
    }
    element.addEventListener("wheel", handleWheel, { passive: false });
    return () => element.removeEventListener("wheel", handleWheel);
  }, [showViewer]);

  useEffect(() => {
    setShowGeneratedCell(false);
    setFitTarget("atoms");
    setZoom(1);
  }, [analysis.structure]);

  const generatedCell = analysis.structure.cell_generated;
  const displayCell = Boolean(
    analysis.structure.cell && (!generatedCell || showGeneratedCell),
  );

  const bonds = useMemo(
    () => (showViewer ? computeBonds(analysis.structure.atoms) : EMPTY_BONDS),
    [showViewer, analysis.structure],
  );

  const dragCapActive =
    optimizing && analysis.structure.atoms.length > DRAG_ATOM_LIMIT;

  const geometry = useMemo(
    () =>
      showViewer
        ? buildSceneGeometry(
            analysis.structure,
            displayCell,
            fitTarget,
            dragCapActive,
          )
        : null,
    [showViewer, analysis.structure, displayCell, fitTarget, dragCapActive],
  );

  const scene = useMemo(
    () => (geometry ? projectScene(geometry, rotation, zoom) : EMPTY_SCENE),
    [geometry, rotation, zoom],
  );

  const collisionAtoms = useMemo(
    () =>
      new Set(
        analysis.collisions.flatMap((collision) => [
          collision.atom_i,
          collision.atom_j,
        ]),
      ),
    [analysis.collisions],
  );

  function toggleOpen() {
    setOpen((value) => {
      const next = !value;
      writeStoredShowStructure(next);
      return next;
    });
  }

  function onHeightPointerDown(event: ReactPointerEvent<HTMLButtonElement>) {
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    heightDrag.current = {
      startY: event.clientY,
      startHeight: stageHeight,
    };
  }

  function onHeightPointerMove(event: ReactPointerEvent<HTMLButtonElement>) {
    if (!heightDrag.current) return;
    const next = Math.min(
      VIEWER_HEIGHT_MAX,
      Math.max(
        VIEWER_HEIGHT_MIN,
        heightDrag.current.startHeight +
          (event.clientY - heightDrag.current.startY),
      ),
    );
    setStageHeight(next);
  }

  function onHeightPointerUp(event: ReactPointerEvent<HTMLButtonElement>) {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    if (heightDrag.current) {
      writeStoredViewerHeight(stageHeightRef.current);
      heightDrag.current = null;
    }
  }

  function setPreset(preset: ViewPreset) {
    const rotations: Record<ViewPreset, [number, number]> = {
      free: [-0.42, 0.58],
      xy: [0, 0],
      xz: [Math.PI / 2, 0],
      yz: [0, Math.PI / 2],
    };
    setRotation(rotations[preset]);
    setZoom(1);
  }

  function onPointerDown(event: ReactPointerEvent<SVGSVGElement>) {
    event.currentTarget.setPointerCapture(event.pointerId);
    setOptimizing(true);
    drag.current = {
      x: event.clientX,
      y: event.clientY,
      rx: rotation[0],
      ry: rotation[1],
    };
  }

  function onPointerMove(event: ReactPointerEvent<SVGSVGElement>) {
    const start = drag.current;
    if (!start) return;
    pendingRotation.current = [
      start.rx + (event.clientY - start.y) * 0.008,
      start.ry + (event.clientX - start.x) * 0.008,
    ];
    // At most one redraw per screen frame, however fast the pointer reports.
    if (rotationFrame.current !== null) return;
    rotationFrame.current = requestAnimationFrame(() => {
      rotationFrame.current = null;
      if (pendingRotation.current) setRotation(pendingRotation.current);
    });
  }

  function onPointerUp(event: ReactPointerEvent<SVGSVGElement>) {
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    drag.current = null;
    setOptimizing(false);
  }

  return (
    <section
      className={`viewer${showViewer ? "" : " viewer-collapsed"}${
        isStage ? " viewer-stage-mode" : ""
      }${chromeless ? " viewer-chromeless" : ""}`}
      aria-labelledby={chromeless ? undefined : "viewer-title"}
      aria-label={chromeless ? "Structure preview" : undefined}
    >
      {!chromeless && (
      <div className="viewer-heading">
        <div className="viewer-heading-text">
          <h2 id="viewer-title">
            <ChemicalFormula formula={analysis.summary.formula} fallback="Structure" />
            {" · "}
            {analysis.summary.atom_count}{" "}
            {analysis.summary.atom_count === 1 ? "atom" : "atoms"}
          </h2>
          {analysis.structure.source_name && (
            <small>{analysis.structure.source_name}</small>
          )}
        </div>
        {!isStage && (
          <div className="viewer-heading-actions">
            <button
              type="button"
              className="viewer-toggle"
              aria-expanded={open}
              aria-controls="viewer-stage"
              onClick={toggleOpen}
            >
              {open ? (
                <ChevronDown size={16} aria-hidden="true" />
              ) : (
                <ChevronRight size={16} aria-hidden="true" />
              )}
              {open ? "Hide structure" : "Show structure"}
            </button>
          </div>
        )}
      </div>
      )}

      {showViewer && (
      <>
      <div
        className={`viewer-stage${optimizing ? " optimize-speed" : ""}`}
        id={isStage ? undefined : "viewer-stage"}
        style={isStage ? undefined : { height: stageHeight }}
      >
        <svg
          ref={stage}
          viewBox="0 0 600 420"
          role="img"
          aria-label={`Interactive view of ${
            analysis.summary.formula || "the structure"
          }${
            generatedCell
              ? `. Generated cell ${showGeneratedCell ? "shown" : "hidden"}`
              : ""
          }`}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
        >
          <rect width="600" height="420" className="viewer-background" />
          {scene.cell.length === 8 &&
            CELL_EDGES.map(([left, right]) => (
              <line
                key={`cell-${left}-${right}`}
                x1={scene.cell[left].x}
                y1={scene.cell[left].y}
                x2={scene.cell[right].x}
                y2={scene.cell[right].y}
                className={`cell-edge ${
                  generatedCell ? "generated-cell-edge" : ""
                }`}
              />
            ))}
          {bonds.map(({ left, right }) => {
            const start = scene.positionMap.get(left);
            const end = scene.positionMap.get(right);
            if (!start || !end) return null;
            return (
              <line
                key={`bond-${left}-${right}`}
                x1={start.x}
                y1={start.y}
                x2={end.x}
                y2={end.y}
                className="bond"
              />
            );
          })}
          {analysis.collisions.map((collision) => {
            const start = scene.positionMap.get(collision.atom_i);
            const end = scene.positionMap.get(collision.atom_j);
            if (!start || !end) return null;
            return (
              <line
                key={`collision-${collision.atom_i}-${collision.atom_j}`}
                x1={start.x}
                y1={start.y}
                x2={end.x}
                y2={end.y}
                className="collision-link"
              />
            );
          })}
          {scene.atoms.map(({ atom, index, x, y, z, baseRadius }, slot) => {
            const depth = Math.max(0.72, Math.min(1.22, 1 + z * 0.012));
            const radius = baseRadius * depth;
            // Keyed by depth slot: rotating updates attributes instead of moving nodes.
            return (
              <g key={`slot-${slot}`}>
                {collisionAtoms.has(index) && (
                  <circle
                    cx={x}
                    cy={y}
                    r={radius + 5}
                    className="collision-halo"
                  />
                )}
                <circle
                  cx={x}
                  cy={y}
                  r={radius}
                  fill={(scheme === "dark" ? DARK_ELEMENT_COLORS[atom.symbol] : undefined) ?? ELEMENT_COLORS[atom.symbol] ?? "#8c6db0"}
                  className={`atom ${atom.symbol === "H" ? "atom-light" : ""}`}
                />
              </g>
            );
          })}
          <g className="axis" transform="translate(42 368)" aria-hidden="true">
            {axisTriad(rotation).map(({ name, x, y, front }) => (
              <g key={name} className={front ? "" : "axis-back"}>
                <line x1="0" y1="0" x2={x} y2={y} className={`axis-${name}`} />
                <text x={x * 1.25} y={y * 1.25}>
                  {name}
                </text>
              </g>
            ))}
          </g>
        </svg>
        <div
          className="viewer-help"
          title="Drag to rotate · Scroll to zoom"
          aria-label="Drag to rotate · Scroll to zoom"
        >
          <Move3d size={14} aria-hidden="true" />
        </div>
        {geometry?.sampled && (
          <div className="sample-label">Sampled</div>
        )}
        {generatedCell && showGeneratedCell && (
          <div className="generated-cell-label">Preview box</div>
        )}
      </div>

      <div className="view-controls" aria-label="View orientation">
        <button type="button" onClick={() => setPreset("free")}>
          <Rotate3d size={15} aria-hidden="true" />
          3D
        </button>
        <button type="button" onClick={() => setPreset("xy")}>XY</button>
        <button type="button" onClick={() => setPreset("xz")}>XZ</button>
        <button type="button" onClick={() => setPreset("yz")}>YZ</button>
        <button
          type="button"
          className="fit-view fit-atoms"
          aria-pressed={fitTarget === "atoms"}
          onClick={() => {
            setFitTarget("atoms");
            setZoom(1);
          }}
        >
          <Focus size={15} aria-hidden="true" />
          Fit atoms
        </button>
        {analysis.structure.cell && (
          <button
            type="button"
            className="fit-view"
            aria-pressed={fitTarget === "cell"}
            onClick={() => {
              setShowGeneratedCell(true);
              setFitTarget("cell");
              setZoom(1);
            }}
          >
            <Box size={14} aria-hidden="true" />
            Fit cell
          </button>
        )}
        {generatedCell && (
          <button
            type="button"
            aria-pressed={showGeneratedCell}
            title="Preview box"
            onClick={() => {
              if (showGeneratedCell) setFitTarget("atoms");
              setShowGeneratedCell(!showGeneratedCell);
              setZoom(1);
            }}
          >
            <Box size={14} aria-hidden="true" />
            box
          </button>
        )}
      </div>
      {!isStage && (
        <button
          type="button"
          className="viewer-resize"
          aria-label="Resize structure view"
          title="Drag to resize structure"
          onPointerDown={onHeightPointerDown}
          onPointerMove={onHeightPointerMove}
          onPointerUp={onHeightPointerUp}
          onPointerCancel={onHeightPointerUp}
          onDoubleClick={() => {
            setStageHeight(VIEWER_HEIGHT_DEFAULT);
            writeStoredViewerHeight(VIEWER_HEIGHT_DEFAULT);
          }}
        />
      )}
      </>
      )}
    </section>
  );
}
