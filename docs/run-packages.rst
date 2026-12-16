.. _run-packages:

Run packages
============

**Package** downloads one ZIP with everything the run needs. Unpacked, an NVT
plan with equilibration and three runs looks like this:

.. code-block:: text

   water-nvt/
   ├── run-eq.in
   ├── run-01.in
   ├── run-02.in
   ├── run-03.in
   ├── water-example.rst
   ├── run.sh
   └── pqproject.json

Required force-field files or calculator templates are included when the
method needs them.

Restart order
-------------

The input sequence is explicit:

.. code-block:: text

   run-eq.in → run-01.in → run-02.in → run-03.in

Each input writes the restart consumed by the next stage. Filenames use ``eq``
for equilibration and zero-padded sampling indices up to ``999``.

Run launcher
------------

``run.sh`` is an executable Bash script that reads the recorded execution
order. Supply the PQ executable as an argument:

.. code-block:: bash

   ./run.sh /opt/pq/bin/PQ

You can also set it once:

.. code-block:: bash

   PQ_EXECUTABLE=/opt/pq/bin/PQ ./run.sh

It runs each input in order, writes one log per input under ``run-logs/``, and
stops at the first failure. It does not submit a scheduler job.

.. raw:: html

   <details>
   <summary>Every check the script makes</summary>

#. resolves and checks the executable;
#. checks that the Python modules the calculator imports are found
   (``ase`` for the ASE calculators, ``ase`` and ``mace`` for MACE through
   ``python3``, ``pyscf`` through ``python``);
#. stops if outputs of an earlier attempt are in the folder;
#. runs each input in order;
#. writes one log per input under ``run-logs/``;
#. stops at the first non-zero exit or missing ``PQ ended normally`` marker.

Nothing is run when a check fails.

.. raw:: html

   </details>

.. raw:: html

   <details>
   <summary>Python environment of the calculator</summary>

PQ starts its embedded Python from the ``python3`` on ``PATH`` and reads
``PYTHONPATH``, so activate the calculator environment before ``./run.sh``.
If PQ is built against a different Python, skip the module check with
``./run.sh --skip-check``.

.. raw:: html

   </details>

Retry after a failure
---------------------

PQ does not overwrite the outputs of an earlier attempt. After fixing the
cause, start again in the same folder with:

.. code-block:: bash

   ./run.sh --fresh /opt/pq/bin/PQ

``--fresh`` moves the earlier logs and PQ outputs into ``attempt-1/``
(``attempt-2/`` next time) and runs the plan from the start. It deletes
nothing.

Project manifest
----------------

``pqproject.json`` is the machine-readable record of the package.

.. raw:: html

   <details>
   <summary>What it records</summary>

* the PQSetup version and target PQ release;
* the scientific plan and execution order;
* input, structure, setup-file, and run-script SHA-256 hashes;
* structure and preparation provenance;
* the PQ build, calculator readiness, and method availability seen during
  export;
* warnings and the result of each PQ validation layer.

The input header is a readable summary for people reviewing individual
``.in`` files; it does not replace the manifest or change PQ settings.

.. raw:: html

   </details>

Move to another machine
-----------------------

Copy the package to the machine that has the required PQ build and
calculator. Run the environment checks there before a long simulation:

.. code-block:: bash

   pqsetup --pq-executable /cluster/apps/PQ doctor
   pqsetup --pq-executable /cluster/apps/PQ validate run-01.in

``pqsetup validate`` requires PQSetup on that machine. The packaged ``run.sh``
only requires Bash, PQ, the selected calculator and its runtime dependencies.
Use the launcher directly or call it from the site's scheduler script.

Start from PQSetup
------------------

To run PQ on the same computer as your browser, enable the local launcher:

.. code-block:: bash

   pqsetup serve --run-directory ./runs

Choose **Start simulation** instead of **Package**. Each attempt uses a new
directory under ``runs``. Keep the server running to see live progress.

.. raw:: html

   <details>
   <summary>Logs, companion apps and limits</summary>

The launcher log is ``.pqsetup/launcher.log`` in the run directory.

Once output is readable, open a stage in PQViewer or PQEnalyzer. Both must be
installed and on the server's PATH; PQEnalyzer needs a version with
``--run-progress`` support.

This launch mode is not available through a reverse proxy.

.. raw:: html

   </details>
