import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import StructureViewer, {
  buildSceneGeometry,
  computeBonds,
  projectScene,
} from "./StructureViewer";
import type { Structure, StructureAnalysis } from "./types";

const ANALYSIS: StructureAnalysis = {
  structure: {
    atoms: [
      {
        symbol: "O",
        position: [0, 0, 0],
        molecule_type: 0,
        velocity: null,
        force: null,
      },
      {
        symbol: "H",
        position: [0.96, 0, 0],
        molecule_type: 0,
        velocity: null,
        force: null,
      },
      {
        symbol: "H",
        position: [-0.24, 0.93, 0],
        molecule_type: 0,
        velocity: null,
        force: null,
      },
    ],
    cell: [
      [12, 0, 0],
      [0, 12, 0],
      [0, 0, 12],
    ],
    periodic: [true, true, true],
    source_name: "water.xyz",
    source_format: "xyz",
    wrapped_centered: true,
    cell_generated: true,
    cell_padding_angstrom: 6,
  },
  summary: {
    atom_count: 3,
    formula: "H2O",
    volume_angstrom3: 1728,
    density_g_cm3: null,
    minimum_distance_angstrom: 0.96,
  },
  diagnostics: [],
  collisions: [],
  collisions_truncated: false,
  valid: true,
};

describe("StructureViewer cell presentation", () => {
  it("keeps a generated run cell hidden until requested", () => {
    const markup = renderToStaticMarkup(
      <StructureViewer
        analysis={ANALYSIS}
        defaultOpen
      />,
    );

    expect(markup).not.toContain('class="cell-edge');
    expect(markup).toContain('title="Preview box"');
    expect(markup).toContain('aria-pressed="true"><svg');
    expect(markup).toContain("Fit atoms");
    expect(markup).toContain("Fit cell");
    expect(markup).not.toContain("No cell");
  });

  it("shows an imported physical cell without an extra control", () => {
    const physicalAnalysis: StructureAnalysis = {
      ...ANALYSIS,
      structure: {
        ...ANALYSIS.structure,
        source_name: "water.rst",
        source_format: "pq-restart",
        cell_generated: false,
        cell_padding_angstrom: null,
      },
    };
    const markup = renderToStaticMarkup(
      <StructureViewer
        analysis={physicalAnalysis}
        defaultOpen
      />,
    );

    expect(
      [...markup.matchAll(new RegExp('class="cell-edge', "g"))],
    ).toHaveLength(12);
    expect(markup).not.toContain('title="Preview box"');
  });

  it("offers a box toggle for density-derived molecular-mechanics cells", () => {
    const markup = renderToStaticMarkup(
      <StructureViewer
        analysis={ANALYSIS}
        defaultOpen
      />,
    );

    expect(markup).toContain('title="Preview box"');
  });

  it("renders stage variant without collapse controls", () => {
    const markup = renderToStaticMarkup(
      <StructureViewer
        analysis={ANALYSIS}
        variant="stage"
        defaultOpen
      />,
    );

    expect(markup).toContain('class="viewer-stage');
    expect(markup).not.toContain("Show structure");
    expect(markup).not.toContain('class="viewer-resize');
    expect(markup).not.toContain('class="viewer-toggle');
  });

  it("stays collapsed by default and keeps the summary header", () => {
    const markup = renderToStaticMarkup(
      <StructureViewer
        analysis={ANALYSIS}
        defaultOpen={false}
      />,
    );

    expect(markup).toContain("Show structure");
    expect(markup).toContain("viewer-collapsed");
    expect(markup).not.toContain('class="viewer-stage');
    expect(markup).toContain("H2O");
  });
});

function makeStructure(count: number): Structure {
  return {
    ...ANALYSIS.structure,
    atoms: Array.from({ length: count }, (_, index) => ({
      symbol: "C",
      position: [index * 2, (index % 5) * 1.5, (index % 3) * 1.2] as [
        number,
        number,
        number,
      ],
      molecule_type: 0,
      velocity: null,
      force: null,
    })),
  };
}

describe("StructureViewer scene geometry and projection", () => {
  it("reuses geometry and bonds across rotations and zoom without redoing distance work", () => {
    const geometry = buildSceneGeometry(
      ANALYSIS.structure,
      true,
      "atoms",
      false,
    );
    const bonds = computeBonds(ANALYSIS.structure.atoms);
    expect(bonds).toEqual([
      { left: 0, right: 1 },
      { left: 0, right: 2 },
    ]);

    const hypotSpy = vi.spyOn(Math, "hypot");
    try {
      const frameA = projectScene(geometry, [0, 0], 1);
      const frameB = projectScene(geometry, [0.4, 0.9], 1);
      const frameC = projectScene(geometry, [0.4, 0.9], 1.5);

      expect(hypotSpy).not.toHaveBeenCalled();
      expect(frameA.cell).toHaveLength(8);
      expect(frameB.cell).toHaveLength(8);
      expect(frameB.positionMap.size).toBe(3);

      for (const { left, right } of bonds) {
        expect(frameB.positionMap.get(left)).toBeDefined();
        expect(frameB.positionMap.get(right)).toBeDefined();
      }

      expect(frameB.atoms[0].z).toBeLessThanOrEqual(frameB.atoms[1].z);
      expect(frameB.atoms[1].z).toBeLessThanOrEqual(frameB.atoms[2].z);

      const h1A = frameA.positionMap.get(1)!;
      const h1B = frameB.positionMap.get(1)!;
      const h1C = frameC.positionMap.get(1)!;
      expect(h1B.x).not.toBeCloseTo(h1A.x, 2);
      expect(h1C.x - 300).toBeCloseTo((h1B.x - 300) * 1.5, 10);
      expect(h1C.y - 205).toBeCloseTo((h1B.y - 205) * 1.5, 10);
      expect(h1C.z).toBeCloseTo(h1B.z, 10);
    } finally {
      hypotSpy.mockRestore();
    }
  });

  it("computes rotation trig once per frame rather than per atom", () => {
    const geometry = buildSceneGeometry(makeStructure(50), true, "atoms", false);
    const cosSpy = vi.spyOn(Math, "cos");
    const sinSpy = vi.spyOn(Math, "sin");
    try {
      const scene = projectScene(geometry, [-0.42, 0.58], 1);
      expect(cosSpy).toHaveBeenCalledTimes(2);
      expect(sinSpy).toHaveBeenCalledTimes(2);
      expect(scene.atoms).toHaveLength(50);
    } finally {
      cosSpy.mockRestore();
      sinSpy.mockRestore();
    }
  });

  it("preserves rotation depth ordering, 300-atom drag cap, and bond cutoff", () => {
    const dimer: Structure = {
      ...ANALYSIS.structure,
      cell: null,
      atoms: [
        {
          symbol: "C",
          position: [0, 0, 0],
          molecule_type: 0,
          velocity: null,
          force: null,
        },
        {
          symbol: "C",
          position: [2, 0, 0],
          molecule_type: 0,
          velocity: null,
          force: null,
        },
      ],
    };
    const dimerGeometry = buildSceneGeometry(dimer, false, "atoms", false);
    const projected = projectScene(dimerGeometry, [0, Math.PI / 2], 1);
    expect(projected.atoms.map((entry) => entry.index)).toEqual([1, 0]);
    expect(projected.atoms[0].x).toBeCloseTo(300, 10);
    expect(projected.atoms[0].y).toBeCloseTo(205, 10);
    expect(projected.atoms[0].z).toBeCloseTo(-1, 10);
    expect(projected.atoms[1].z).toBeCloseTo(1, 10);
    expect(projected.atoms[0].baseRadius).toBeCloseTo(34, 10);

    const large = makeStructure(1500);
    const fullGeometry = buildSceneGeometry(large, false, "atoms", false);
    const dragGeometry = buildSceneGeometry(large, false, "atoms", true);
    expect(fullGeometry.atoms).toHaveLength(750);
    expect(fullGeometry.sampled).toBe(true);
    expect(dragGeometry.atoms).toHaveLength(300);
    expect(dragGeometry.sampled).toBe(true);
    expect(computeBonds(large.atoms)).toEqual([]);
  });
});
