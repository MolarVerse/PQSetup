from __future__ import annotations

import io
import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import pqsetup.api
import pqsetup.cli
from pqsetup import __version__
from pqsetup.api import create_app
from pqsetup.cli import _print_doctor, build_parser, main
from pqsetup.models import (
    DoctorReport,
    PQStatus,
    PQValidationResult,
    RunnerStatus,
    SimulationSetup,
)
from pqsetup.release import TARGET_PQ_RELEASE
from pqsetup.structures import parse_structure_bytes
from pqsetup.structures import perturb_structure


DATA = Path(__file__).parent / "data"


def test_cli_reports_version(capsys) -> None:
    with pytest.raises(SystemExit) as error:
        build_parser().parse_args(["--version"])

    assert error.value.code == 0
    assert capsys.readouterr().out.strip() == f"pqsetup {__version__}"


def test_bootstrap_reports_pq_runners_and_presets(monkeypatch) -> None:
    monkeypatch.setattr(
        pqsetup.api,
        "discover_pq",
        lambda _: PQStatus(
            found=True,
            executable="/tools/PQ",
            version=TARGET_PQ_RELEASE,
            detail="Ready.",
        ),
    )
    response = TestClient(create_app()).get("/api/bootstrap")

    assert response.status_code == 200
    payload = response.json()
    assert payload["pq"]["found"]
    assert payload["pq"]["version"].startswith(TARGET_PQ_RELEASE)
    assert payload["target_pq_release"] == TARGET_PQ_RELEASE
    assert {item["id"] for item in payload["presets"]} == {
        "ambient-npt",
        "ambient-nvt",
        "nve",
    }
    runner_ids = {item["id"] for item in payload["runners"]}
    assert "g16" not in runner_ids
    assert "fennol" not in runner_ids
    assert "mace_cpp" not in runner_ids


def test_bootstrap_respects_selected_pq_build_capabilities(monkeypatch) -> None:
    monkeypatch.setattr(
        pqsetup.api,
        "discover_pq",
        lambda _: PQStatus(
            found=True,
            executable="/tools/PQ",
            version="v0.7.0",
            detail="Ready.",
            capabilities={
                "schema": "pq.capabilities",
                "schema_version": 1,
                "input": {"qm_programs": ["dftbplus", "pyscf", "turbomole"]},
            },
        ),
    )
    monkeypatch.setattr(
        pqsetup.api,
        "detect_runners",
        lambda _: [
            RunnerStatus(
                id="ase_xtb",
                label="ASE · xTB",
                supported=True,
                installed=True,
                ready=True,
                detail="ASE and DFTB+ detected.",
            )
        ],
    )

    payload = TestClient(create_app()).get("/api/bootstrap").json()

    assert payload["runners"][0]["installed"]
    assert payload["runners"][0]["ready"]
    assert payload["runners"][0]["available_in_pq"] is False
    assert payload["runners"][0]["detail"] == "ASE and DFTB+ detected."


def test_untrusted_host_is_rejected() -> None:
    response = TestClient(create_app()).get(
        "/api/health",
        headers={"host": "example.org"},
    )

    assert response.status_code == 400


def test_private_proxy_accepts_only_the_configured_hostname() -> None:
    client = TestClient(create_app(proxy_host="server.example.ts.net"))
    for host in ("localhost", "server.example.ts.net", "server.example.ts.net:8443"):
        assert client.get("/api/health", headers={"host": host}).status_code == 200
    assert client.get(
        "/api/health", headers={"host": "other.example.ts.net"}
    ).status_code == 400


@pytest.mark.parametrize("host", ["*", "https://example.org", "example.org:443"])
def test_proxy_host_requires_a_hostname(host: str) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["serve", "--proxy-host", host])


def test_local_api_does_not_expose_interactive_docs() -> None:
    client = TestClient(create_app())

    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_analyze_and_perturb_upload_end_to_end() -> None:
    client = TestClient(create_app())
    content = (DATA / "water.rst").read_bytes()

    analysis = client.post(
        "/api/structure/analyze",
        files={"file": ("water.rst", content, "text/plain")},
    )
    perturbation = client.post(
        "/api/structure/perturb",
        files={"file": ("water.rst", content, "text/plain")},
        data={"sigma": "0.01", "seed": "17"},
    )

    assert analysis.status_code == 200
    assert analysis.json()["summary"]["formula"] == "H2O"
    assert analysis.json()["valid"]
    assert perturbation.status_code == 200
    assert perturbation.json()["seed"] == 17
    assert perturbation.json()["restart_filename"] == "water-prepared.rst"


def test_invalid_structure_uploads_are_recoverable() -> None:
    client = TestClient(create_app(), raise_server_exceptions=False)
    uploads = [
        ("empty.xyz", b""),
        ("truncated.xyz", b"2\nincomplete\nH 0 0 0\n"),
        ("thing.weird", b"not a structure\n"),
    ]

    for filename, content in uploads:
        response = client.post(
            "/api/structure/analyze",
            files={"file": (filename, content, "application/octet-stream")},
        )

        assert response.status_code == 400
        assert isinstance(response.json()["detail"], str)


def test_oversized_structure_upload_is_rejected(
    monkeypatch,
) -> None:
    monkeypatch.setattr(pqsetup.api, "_MAX_STRUCTURE_BYTES", 16)
    response = TestClient(create_app()).post(
        "/api/structure/analyze",
        files={"file": ("large.xyz", b"x" * 17, "text/plain")},
    )

    assert response.status_code == 413
    assert response.json()["detail"] == "Structure files must be 100 MB or smaller."


def test_non_finite_ase_coordinates_are_rejected() -> None:
    client = TestClient(create_app(), raise_server_exceptions=False)

    for value in ("nan", "inf", "-inf"):
        content = f"1\ninvalid\nH {value} 0 0\n".encode()
        response = client.post(
            "/api/structure/analyze",
            files={"file": ("invalid.xyz", content, "text/plain")},
        )

        assert response.status_code == 400
        assert response.json()["detail"] == "All coordinates must be finite."


def test_ase_format_named_without_an_extension_is_supported() -> None:
    client = TestClient(create_app())
    poscar = b"hydrogen\n1.0\n10 0 0\n0 10 0\n0 0 10\nH\n1\nCartesian\n0 0 0\n"

    response = client.post(
        "/api/structure/analyze",
        files={"file": ("POSCAR", poscar, "text/plain")},
    )

    assert response.status_code == 200
    assert response.json()["summary"]["formula"] == "H"
    assert response.json()["structure"]["periodic"] == [True, True, True]


def test_render_and_export_project() -> None:
    client = TestClient(create_app())
    setup = SimulationSetup(
        ensemble="NVT",
        runner="ase_xtb",
    )
    structure = parse_structure_bytes("water.rst", (DATA / "water.rst").read_bytes())

    render = client.post("/api/input/render", json=setup.model_dump(mode="json"))
    export = client.post(
        "/api/project/export",
        json={
            "setup": setup.model_dump(mode="json"),
            "structure": structure.model_dump(mode="json"),
            "project_name": "water-run",
        },
    )

    assert render.status_code == 200
    assert render.json()["valid"]
    assert export.status_code == 200
    with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
        assert set(archive.namelist()) == {
            "water-run.in",
            "structure.rst",
            "pqproject.json",
        }
        setup_text = archive.read("water-run.in").decode()
        assert "start_file = structure.rst;" in setup_text
        manifest = json.loads(archive.read("pqproject.json"))
        assert manifest["project_name"] == "water-run"
        assert manifest["schema_version"] == 1
        assert manifest["target_pq_release"] == TARGET_PQ_RELEASE
        assert manifest["structure"]["velocities"] == "initialized_by_pq"
        assert manifest["files"]["structure"]["name"] == "structure.rst"
        assert "atoms" not in manifest["structure"]


def test_generated_vacuum_cell_is_exportable_except_for_npt() -> None:
    client = TestClient(create_app())
    structure = parse_structure_bytes("water.xyz", (DATA / "water.xyz").read_bytes())
    payload = {
        "setup": SimulationSetup(ensemble="NVT").model_dump(mode="json"),
        "structure": structure.model_dump(mode="json"),
        "project_name": "isolated-water",
    }

    nvt = client.post("/api/project/export", json=payload)
    payload["setup"] = SimulationSetup(
        ensemble="NPT",
        pressure_bar=1.01325,
        manostat="stochastic_rescaling",
    ).model_dump(mode="json")
    npt = client.post("/api/project/export", json=payload)

    assert nvt.status_code == 200
    assert npt.status_code == 422
    assert [item["code"] for item in npt.json()["detail"]] == [
        "conditions.generated_cell_npt"
    ]


def test_export_records_and_verifies_perturbation() -> None:
    client = TestClient(create_app())
    source = parse_structure_bytes("water.rst", (DATA / "water.rst").read_bytes())
    prepared = perturb_structure(source, 0.01, 17)
    setup = SimulationSetup(
        ensemble="NVT",
        runner="ase_xtb",
        start_file=prepared.restart_filename,
    )
    metadata = {
        "kind": "gaussian-position-jitter",
        "sigma_angstrom": prepared.sigma_angstrom,
        "seed": prepared.seed,
        "source_sha256": prepared.source_sha256,
        "prepared_sha256": prepared.prepared_sha256,
    }
    payload = {
        "setup": setup.model_dump(mode="json"),
        "structure": prepared.structure.model_dump(mode="json"),
        "project_name": "prepared-water",
        "preparation": metadata,
    }

    response = client.post("/api/project/export", json=payload)

    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        manifest = json.loads(archive.read("pqproject.json"))
        assert manifest["preparation"] == metadata
        assert manifest["files"]["structure"]["sha256"] == prepared.prepared_sha256

    payload["preparation"] = {
        **metadata,
        "prepared_sha256": "0" * 64,
    }
    mismatch = client.post("/api/project/export", json=payload)
    assert mismatch.status_code == 422
    assert "do not match" in mismatch.json()["detail"]


def test_export_velocity_choice_is_explicit() -> None:
    client = TestClient(create_app())
    structure = parse_structure_bytes("legacy.rst", (DATA / "legacy.rst").read_bytes())

    def exported_restart(initialize: bool) -> str:
        setup = SimulationSetup(
            ensemble="NVT",
            runner="ase_xtb",
            initialize_velocities=initialize,
        )
        response = client.post(
            "/api/project/export",
            json={
                "setup": setup.model_dump(mode="json"),
                "structure": structure.model_dump(mode="json"),
                "project_name": "legacy",
            },
        )
        assert response.status_code == 200
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            return archive.read("structure.rst").decode()

    regenerated = exported_restart(True).splitlines()[2].split()
    preserved = exported_restart(False).splitlines()[2].split()

    assert len(regenerated) == 6
    assert len(preserved) == 12


def test_validate_cli_checks_input_and_structure(
    tmp_path: Path,
    capsys,
    monkeypatch,
) -> None:
    (tmp_path / "structure.rst").write_bytes((DATA / "water.rst").read_bytes())
    input_file = tmp_path / "run.in"
    input_file.write_text(
        "jobtype = qm-md; nstep = 5; timestep = 0.5; start_file = structure.rst;\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        pqsetup.cli,
        "discover_pq",
        lambda _: PQStatus(found=False, detail="PQ was not found."),
    )

    exit_code = main(["validate", str(input_file), "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert payload == [
        {
            "code": "environment.pq_validation_not_run",
            "severity": "warning",
            "message": "PQ validation was not run: PQ was not found.",
            "atom_indices": [],
        }
    ]


def test_validate_cli_names_an_unsupported_capability_schema(
    tmp_path: Path,
    capsys,
    monkeypatch,
) -> None:
    (tmp_path / "structure.rst").write_bytes((DATA / "water.rst").read_bytes())
    input_file = tmp_path / "run.in"
    input_file.write_text(
        "jobtype = qm-md; nstep = 5; timestep = 0.5; start_file = structure.rst;\n",
        encoding="utf-8",
    )
    issue = "PQ v9.0.0 reports capability schema 3; update PQSetup."
    monkeypatch.setattr(
        pqsetup.cli,
        "discover_pq",
        lambda _: PQStatus(
            found=True,
            executable="/tools/PQ",
            version="v9.0.0",
            detail=issue,
            capabilities_issue=issue,
        ),
    )

    exit_code = main(["validate", str(input_file), "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert payload[0]["message"] == f"PQ validation was not run: {issue}"

    _print_doctor(
        DoctorReport(pq=pqsetup.cli.discover_pq(None), runners=[], diagnostics=[])
    )
    assert issue in capsys.readouterr().out


def test_validate_cli_rejects_an_explicitly_missing_pq(
    tmp_path: Path,
    capsys,
) -> None:
    (tmp_path / "structure.rst").write_bytes((DATA / "water.rst").read_bytes())
    input_file = tmp_path / "run.in"
    input_file.write_text(
        "jobtype = qm-md; nstep = 5; timestep = 0.5; start_file = structure.rst;\n",
        encoding="utf-8",
    )

    exit_code = main(
        [
            "validate",
            str(input_file),
            "--pq-executable",
            str(tmp_path / "missing-PQ"),
            "--json",
        ]
    )
    payload = json.loads(capsys.readouterr().out)

    assert exit_code == 2
    assert payload[0]["severity"] == "error"
    assert "not executable" in payload[0]["message"]


def test_validate_cli_uses_advertised_pq_validation(
    tmp_path: Path,
    capsys,
    monkeypatch,
) -> None:
    (tmp_path / "structure.rst").write_bytes((DATA / "water.rst").read_bytes())
    input_file = tmp_path / "run.in"
    input_file.write_text(
        "jobtype = qm-md; nstep = 5; timestep = 0.5; start_file = structure.rst;\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        pqsetup.cli,
        "discover_pq",
        lambda _: PQStatus(
            found=True,
            executable="/tools/PQ",
            version="v0.7.0",
            detail="Ready.",
            validation_available=True,
            validation_scopes=["installed"],
        ),
    )
    monkeypatch.setattr(
        pqsetup.cli,
        "validate_pq_input",
        lambda _, path, *, scope: PQValidationResult(
            schema="pq.validation",
            schema_version=1,
            valid=False,
            input=path.name,
            scope=scope,
            diagnostics=[
                {
                    "severity": "error",
                    "message": "qm_prog is required",
                    "file": path.name,
                    "line": 1,
                }
            ],
        ),
    )

    exit_code = main(["validate", str(input_file), "--json"])
    payload = json.loads(capsys.readouterr().out)

    assert exit_code == 1
    assert payload == [
        {
            "severity": "error",
            "message": "qm_prog is required",
            "file": "run.in",
            "line": 1,
        }
    ]


def test_pq_executable_option_works_before_or_after_serve() -> None:
    parser = build_parser()

    default_serve = parser.parse_args(["--pq-executable", "/tmp/PQ-custom"])
    explicit_serve = parser.parse_args(["serve", "--pq-executable", "/tmp/PQ-other"])

    assert default_serve.pq_executable == "/tmp/PQ-custom"
    assert explicit_serve.command_pq_executable == "/tmp/PQ-other"
    assert parser.parse_args(["serve"]).port == 8888
    assert parser.parse_args(["--log-level", "debug", "serve"]).log_level == "debug"
    assert parser.parse_args(["serve", "--log-level", "warning"]).command_log_level == "warning"


def test_serve_rejects_network_bind_addresses() -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["serve", "--host", "0.0.0.0"])


@pytest.mark.parametrize("port", ["0", "-1", "65536"])
def test_serve_rejects_ports_without_a_usable_browser_address(
    port: str,
    capsys,
) -> None:
    with pytest.raises(SystemExit):
        build_parser().parse_args(["serve", "--port", port])

    assert "port must be between 1 and 65535" in capsys.readouterr().err


def test_cli_import_keeps_web_and_structure_processing_lazy() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; import pqsetup.cli; "
                "raise SystemExit(any(name in sys.modules for name in "
                "('pqsetup.api', 'ase', 'numpy', 'scipy')))"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def test_doctor_reports_incomplete_setup_without_calling_it_missing(capsys) -> None:
    _print_doctor(
        DoctorReport(
            pq=PQStatus(
                found=True,
                executable="/tools/PQ",
                version="v0.6.4",
                detail="Detected.",
            ),
            runners=[
                RunnerStatus(
                    id="dftbplus",
                    label="DFTB+",
                    supported=True,
                    installed=True,
                    ready=False,
                    detail="DFTB+ detected. PQ script not found.",
                )
            ],
            diagnostics=[],
        )
    )

    output = capsys.readouterr().out
    assert "PQ             detected" in output
    assert "DFTB+          setup incomplete · DFTB+ detected." in output
    assert "missing" not in output
    assert "ready" not in output


def test_doctor_reports_selected_pq_build_support_separately(capsys) -> None:
    _print_doctor(
        DoctorReport(
            pq=PQStatus(
                found=True,
                executable="/tools/PQ",
                version="v0.7.0",
                detail="Detected.",
            ),
            runners=[
                RunnerStatus(
                    id="ase_xtb",
                    label="ASE · xTB",
                    supported=True,
                    installed=True,
                    ready=True,
                    available_in_pq=False,
                    detail="ASE and DFTB+ detected.",
                )
            ],
            diagnostics=[],
        )
    )

    output = capsys.readouterr().out
    assert "ASE · xTB      calculator ready · PQ build mismatch" in output


@pytest.mark.parametrize("available", [False, True])
def test_crystal_availability_matches_endpoint(monkeypatch, available) -> None:
    def prepare(source, repeats, *, block):
        assert Path(source).read_bytes() == b"data_test"
        assert repeats == (2, 1, 1)
        assert block == "test"
        return "prepared"

    def write(system, destination):
        assert system == "prepared"
        Path(destination).write_text("restart")

    monkeypatch.setattr(
        pqsetup.api, "_load_crystal_tools", lambda: (prepare, write) if available else None
    )
    client = TestClient(create_app())
    assert client.get("/api/bootstrap").json()["can_prepare_crystal"] is available

    response = client.post(
        "/api/structure/crystal",
        files={"file": ("test.cif", b"data_test")},
        data={"repeat_a": 2, "block": "test"},
    )
    assert response.status_code == (200 if available else 503)
    if available:
        assert response.text == "restart"


def test_serve_keeps_idle_connections_open(monkeypatch: pytest.MonkeyPatch) -> None:
    import uvicorn

    from pqsetup import cli

    servers = []
    monkeypatch.setattr(
        uvicorn.Server,
        "run",
        lambda server, *args, **kwargs: servers.append(server),
    )

    cli.main(["serve", "--no-browser", "--port", "18999"])

    assert servers[0].config.timeout_keep_alive == cli.KEEP_ALIVE_SECONDS


def test_health_reports_pq_status_and_watch_flag(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(
        pqsetup.api,
        "discover_pq",
        lambda _: PQStatus(
            found=True,
            executable="/tools/PQ",
            version=TARGET_PQ_RELEASE,
            detail="Ready.",
            validation_available=True,
            validation_scopes=["portable"],
        ),
    )

    payload = TestClient(create_app(watch_run=tmp_path)).get("/api/health").json()

    assert payload == {
        "status": "ok",
        "version": __version__,
        "watching_run": True,
        "pq": {
            "found": True,
            "version": TARGET_PQ_RELEASE,
            "validation_available": True,
            "capabilities_issue": None,
        },
    }


@pytest.mark.parametrize(
    "check",
    [
        pqsetup.api.guests_available,
        pqsetup.api.amber_available,
        pqsetup.api.protein_available,
    ],
)
def test_optional_availability_checks_are_cached(monkeypatch, check) -> None:
    import builtins

    check.cache_clear()
    real_import = builtins.__import__
    imports = 0

    def counting_import(name, *args, **kwargs):
        nonlocal imports
        imports += 1
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", counting_import)
    first = check()
    after_first = imports
    second = check()

    assert isinstance(first, bool)
    assert second is first
    assert after_first >= 1
    assert imports == after_first


def test_bootstrap_caches_optional_checks_across_requests(monkeypatch) -> None:
    calls = {"guests": 0, "amber": 0, "protein": 0}

    def count(key: str, value: bool):
        def check() -> bool:
            calls[key] += 1
            return value

        return check

    monkeypatch.setattr(pqsetup.api, "guests_available", count("guests", True))
    monkeypatch.setattr(pqsetup.api, "amber_available", count("amber", False))
    monkeypatch.setattr(pqsetup.api, "protein_available", count("protein", False))

    client = TestClient(create_app())
    first = client.get("/api/bootstrap").json()
    second = client.get("/api/bootstrap").json()

    assert calls == {"guests": 1, "amber": 1, "protein": 1}
    assert first["can_load_guests"] is True
    assert first["can_import_amber"] is False
    assert first["can_prepare_protein"] is False
    assert second["can_load_guests"] is True
    assert second["can_import_amber"] is False
    assert second["can_prepare_protein"] is False
