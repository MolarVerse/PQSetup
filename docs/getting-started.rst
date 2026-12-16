Get started
===========

Install PQSetup, then build your first package in three steps.

Install and open
----------------

.. code-block:: bash

   python3 -m venv .venv
   source .venv/bin/activate
   python -m pip install MolarVerse-PQSetup
   pqsetup

Your browser opens ``http://127.0.0.1:8888``. You need Python 3.11 or newer.
PQ and the calculator are only needed on the machine that runs the
simulation.

.. raw:: html

   <details>
   <summary>Another port, no browser, remote servers</summary>

.. code-block:: bash

   pqsetup serve --port 8890 --no-browser

Keep remote servers on loopback and use an SSH tunnel. The direct, VPN, and
compute-node commands are in :doc:`remote-access`.

.. raw:: html

   </details>

1. Choose the structure and method
----------------------------------

Import a structure or run folder and check its formula, atom count, and cell.
Then choose QM or MM and add the method files.

.. image:: assets/screenshots/workspace-light.png
   :class: only-light
   :alt: Structure section with the water example, Method section with QM selected and the ASE xTB calculator

.. image:: assets/screenshots/workspace-dark.png
   :class: only-dark
   :alt: Structure section with the water example, Method section with QM selected and the ASE xTB calculator, dark theme

The water example uses ASE · xTB in a generated vacuum cell. **not detected**
means the calculator is not installed on this computer; you can still create
the inputs.

Press **3D** to look at the structure.

.. image:: assets/screenshots/structure-3d-light.png
   :class: only-light
   :alt: 3D preview of the water molecule with view and fit buttons

.. image:: assets/screenshots/structure-3d-dark.png
   :class: only-dark
   :alt: 3D preview of the water molecule with view and fit buttons, dark theme

2. Plan the run
---------------

Choose the ensemble, then set temperature, timestep, length, number of runs,
and optional equilibration.

.. image:: assets/screenshots/run-plan-light.png
   :class: only-light
   :alt: Run section with NVT selected, a thermostat, 1000 sampling steps, three runs, and equilibration switched on

.. image:: assets/screenshots/run-plan-dark.png
   :class: only-dark
   :alt: Run section with NVT selected, a thermostat, 1000 sampling steps, three runs, and equilibration switched on, dark theme

This plan writes one equilibration input and three sampling inputs.

3. Review and package
---------------------

Read the summary and every input, then press **Package**.

.. image:: assets/screenshots/input-review-light.png
   :class: only-light
   :alt: Review summary of structure, method, equilibration and sampling, one warning, and four input tabs

.. image:: assets/screenshots/input-review-dark.png
   :class: only-dark
   :alt: Review summary of structure, method, equilibration and sampling, one warning, and four input tabs, dark theme

Errors block **Package**. Warnings stay in **Review** and are written to
``pqproject.json``.

.. warning::

   A valid package does not show that the model is suitable, the run is
   stable, or the sampling is long enough. The water example is a short
   demonstration. Read :doc:`validation` before a research run.

Run the package
---------------

On the machine that has PQ and the calculator:

.. code-block:: bash

   pqsetup doctor
   unzip water-nvt.zip -d water-nvt
   cd water-nvt
   pqsetup validate run-01.in
   ./run.sh /opt/pq/bin/PQ

``run.sh`` runs the inputs in order and stops at the first failed or
incomplete run. Copying files and submitting to a scheduler stay with you;
see :doc:`run-packages`.

Light and dark
--------------

PQSetup follows your system setting. Press the theme button at the right end
of the header (monitor, sun or moon icon) to move to the next of **System**,
**Light** and **Dark**. The 3D preview switches with the page. The choice is
saved in this browser and shared with other PQ apps on the same address.

Phones
------

On a narrow screen the sections stack and **Package** stays at the bottom.

.. image:: assets/screenshots/phone-workspace-light.png
   :class: only-light
   :width: 280px
   :alt: PQSetup on a phone with Structure, Method and Run stacked and a Package button at the bottom

.. image:: assets/screenshots/phone-workspace-dark.png
   :class: only-dark
   :width: 280px
   :alt: PQSetup on a phone with Structure, Method and Run stacked and a Package button at the bottom, dark theme

Next
----

.. container:: pq-cards

   - :doc:`Find a control <workflow>`
     Every section, shortcuts, crystals and proteins.
   - :doc:`Validation <validation>`
     What the checks cover and what they cannot prove.
   - :doc:`Compatibility <reference/compatibility>`
     Structure formats, cells and calculators.
   - :doc:`Advanced settings <reference/settings>`
     Optional PQ keywords and constraints.
