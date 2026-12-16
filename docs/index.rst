.. _overview:

PQSetup
=======

.. container:: pq-hero

   Set up a PQ simulation in your browser: pick a structure and a method,
   plan the run, check the inputs, and download one package.

   .. image:: assets/screenshots/workspace-light.png
      :class: only-light
      :alt: PQSetup page with the water example under Structure, a QM calculator under Method, and the NVT run controls

   .. image:: assets/screenshots/workspace-dark.png
      :class: only-dark
      :alt: PQSetup page with the water example under Structure, a QM calculator under Method, and the NVT run controls, dark theme

.. code-block:: bash

   python -m pip install MolarVerse-PQSetup
   pqsetup

Python 3.11 or newer. The page opens with a small water example; replace its
structure, model, cell and run length before research use.

.. container:: pq-cards

   - :doc:`First package <getting-started>`
     Structure, run plan, review and download in three steps.
   - :doc:`Find a control <workflow>`
     What each section does, shortcuts, crystals and proteins.
   - :doc:`Run it <run-packages>`
     What the ZIP holds and how ``run.sh`` runs it.
   - :doc:`Remote access <remote-access>`
     Use PQSetup on a cluster through SSH or VPN.

Reference: :doc:`what the checks cover <validation>` ·
:doc:`files, cells and calculators <reference/compatibility>` ·
:doc:`PQ keywords <reference/settings>` · :doc:`CLI <reference/cli>` ·
:doc:`troubleshooting <troubleshooting>`

PQSetup is pre-1.0. File and Python interfaces may change.

.. toctree::
   :hidden:
   :maxdepth: 2
   :caption: Contents

   getting-started
   remote-access
   workflow
   validation
   run-packages
   reference/cli
   reference/compatibility
   reference/settings
   troubleshooting
   design-system
   development
