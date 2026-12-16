.. _workflow:

Build a run
===========

The page reads top to bottom: **Structure**, **Method**, **Run**, then
**Output**.

.. image:: assets/screenshots/workspace-light.png
   :class: only-light
   :alt: PQSetup page with Structure, Method and Run sections and the Package button at the bottom

.. image:: assets/screenshots/workspace-dark.png
   :class: only-dark
   :alt: PQSetup page with Structure, Method and Run sections and the Package button at the bottom, dark theme

Control map
-----------

.. list-table::
   :header-rows: 1
   :widths: 16 39 45

   * - Area
     - Task
     - Check
   * - Structure
     - Import a structure or run folder; inspect it in **3D**; optionally apply
       seeded **Jitter**.
     - Confirm formula, atom count, cell, and close-contact warnings. A
       generated vacuum cell cannot be used for NPT.
   * - Method
     - Choose QM or MM, select the calculator or force-field mode, and add the
       files shown under **Files**.
     - Detection reports software availability. It is not an energy, force, or
       dynamics calculation.
   * - Run
     - Set the ensemble, initial velocities, coupling, timestep, sampling
       length, chained runs, resets, and optional equilibration.
     - Check that the physical protocol and total duration suit the system.
   * - Output
     - Set the package name and output frequency; inspect **Review** and every
       tab under **Inputs**.
     - Errors block packaging. Warnings are recorded in ``pqproject.json``.

Resume a setup
--------------

The page remembers your setup in this browser. A refresh or a new tab on the
same address brings it back with a note. **New setup** in the header starts
clean and forgets it.

.. raw:: html

   <details>
   <summary>Large structures and exported run folders</summary>

A very large structure is not kept; the note then asks to import it again.

Importing an exported run folder reads ``pqproject.json`` and restores the
calculator, ensemble, steps, timestep, run count, equilibration, seed and
package name, together with the packaged structure and method files. The note
lists what was imported and names files missing from the folder.

.. raw:: html

   </details>

Good to know
------------

* The bundled water structure is one molecule in a generated vacuum cell.
* Imported trajectories use their final frame; the original file is unchanged.
* Generated cells use 6 Å of padding and are preparation aids, not convergence
  evidence.
* A hydrogen-containing structure above a 0.5 fs timestep is flagged for
  review.
* More than one sampling run creates ``run-01.in`` through ``run-NN.in``;
  equilibration adds ``run-eq.in`` first.

Reference pages
---------------

* :doc:`reference/compatibility` lists structure formats, cell rules,
  calculators, and platform support.
* :doc:`reference/settings` lists optional PQ keywords, constraints, and
  kinetic resets.
* :doc:`validation` explains local preflight, environment discovery, PQ parser
  validation, and what those checks cannot prove.
* :doc:`run-packages` documents the archive, manifest, restart order, and
  launcher.

Shortcuts
---------

.. list-table::
   :header-rows: 1
   :widths: 65 35

   * - Action
     - Shortcut
   * - Search settings and issues
     - :kbd:`Ctrl+K` / :kbd:`Cmd+K` or :kbd:`/`
   * - Jump to Structure, Method, Run, or Inputs
     - :kbd:`Alt+1` through :kbd:`Alt+4`
   * - Create the package
     - :kbd:`Ctrl+Enter` / :kbd:`Cmd+Enter`
   * - Close a dialog or search
     - :kbd:`Esc`

Prepare a crystal
-----------------

Choose **Prepare crystal** in Structure, select an ordered CIF, and enter
the repeats along its three lattice vectors. For a multi-structure CIF,
enter the data block name without the ``data_`` prefix. **Prepare and
preview** opens the generated cell in 3D.

**Prepare crystal** appears only when the server can load the crystal
converter from PQAnalysis. Ordinary CIF import works without it.
Install PQAnalysis 1.10.0 or newer in the same environment as PQSetup
(Python 3.12 or newer):

.. code-block:: console

   python -m pip install "PQAnalysis>=1.10.0"

Restart PQSetup after installing it.

The result is geometry only: no force field is assigned, and attached
setup files are cleared. Check the cell and model before running.

Prepare a protein in water
--------------------------

Install the optional dependencies with
``python -m pip install 'MolarVerse-PQSetup[protein]'`` in Python 3.12 or newer.
Choose **Import → Protein in water**, select an ordered protein ``.pdb``,
and set 1–2 nm of water padding. The first PDB model is used. Resolve alternate
locations and missing heavy atoms before preparing; this is not a PDB repair
or ligand parameterization tool.

Preparation adds hydrogens at pH 7, TIP3P water, and neutralizing ions
(no added salt) using ff14SB, then minimizes the box with OpenMM. Success
replaces the draft structure and method files and opens the 3D preview.
Check **Review** before packaging: the PQ run uses the imported PQ
electrostatics settings, not the PME method used during minimization.

Load guest molecules
--------------------

With PQAnalysis installed, load an orthorhombic periodic CIF or PQ restart
without attached setup files. In **Import → Load guests**, choose a single
molecule in XYZ format, enter the number of copies, and select **Preview
geometry**. If placement fails, try fewer guests or a larger supercell.

Placement provides starting coordinates only. It does not identify
accessible pores, assign a force field, or calculate adsorption at a
given pressure. Parameterize the combined structure before running it.
