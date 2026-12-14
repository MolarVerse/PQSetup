from __future__ import annotations

import io
import json
import logging
import tempfile
import zipfile

import httpx
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from hashlib import sha256
from threading import Lock
from pathlib import Path
from threading import Lock
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__
from .amber import AmberImport, amber_available, import_amber
from .delivery import FastDelivery
from .companions import (
    SEEDABLE_ROLES,
    discover_slakos_3ob,
    role_needs_seed,
    seed_missing_setup_files,
    structure_fits_water_companions,
    with_seeded_setup_references,
)
from .executable import discover_pq
from .guests import guests_available, load_guests
from .input_writer import render_input
from .managed_run import ManagedRun
from .protein import ProteinImport, prepare_protein_import, protein_available
from .mm import (
    mm_method_label,
    validate_mm_setup_contents,
    validate_mm_structure,
)
from .models import (
    Diagnostic,
    Bootstrap,
    ExportRequest,
    PlanRenderResult,
    PlannedInput,
    PerturbationResult,
    PQStatus,
    PQValidationResult,
    RenderResult,
    RunPlanRequest,
    RunnerStatus,
    SetupFile,
    SetupFileReference,
    SetupFileRole,
    SimulationSetup,
    Structure,
    StructureAnalysis,
)
from .pq_validation import PQValidationError, validate_pq_input
from .presets import list_presets
from .release import TARGET_PQ_RELEASE
from .runners import apply_pq_capabilities, detect_runners
from .run_app import serve_run_app
from .run_plan import plan_requested, render_run_plan
from .run_script import RUN_SCRIPT_NAME, python_requirements, render_run_script
from .setup_files import required_qm_file_roles
from .structures import (
    analyze_structure,
    format_pq_restart,
    parse_structure_bytes,
    perturb_structure,
)

_MAX_STRUCTURE_BYTES = 100 * 1024 * 1024
_MAX_SETUP_FILE_BYTES = 100 * 1024 * 1024
_TRUSTED_HOSTS = ["127.0.0.1", "localhost", "[::1]", "testserver"]


def _load_crystal_tools():
    try:
        from PQAnalysis.io.crystal import prepare_crystal
        from PQAnalysis.io.restart_file.api import write_restart_file
    except ImportError:
        return None
    return prepare_crystal, write_restart_file


PLAN_STRUCTURE_CACHE = 4


def create_app(
    *,
    pq_executable: str | None = None,
    logger: logging.Logger | None = None,
    proxy_host: str | None = None,
    watch_run: Path | None = None,
    run_directory: Path | None = None,
    companion_origin: str | None = None,
) -> FastAPI:
    event_log = logger if logger is not None else logging.Logger("PQSetup.api")
    if logger is None:
        event_log.addHandler(logging.NullHandler())
        event_log.propagate = False
    managed = ManagedRun(run_directory, portal_origin=companion_origin) if run_directory is not None and not proxy_host else None

    @asynccontextmanager
    async def lifespan(_app):
        async with httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(15, read=None)) as client:
            _app.state.run_app_client = client
            try:
                yield
            finally:
                if managed:
                    managed.close()

    app = FastAPI(
        lifespan=lifespan,
        title="PQSetup",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    trusted_hosts = [*_TRUSTED_HOSTS, proxy_host] if proxy_host else _TRUSTED_HOSTS
    app.add_middleware(FastDelivery)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=trusted_hosts, www_redirect=False
    )
    pq = discover_pq(pq_executable)
    runner_context = pq.executable if pq.found else None
    runners = apply_pq_capabilities(
        (
            detect_runners(runner_context, external_qm=pq.external_qm)
            if pq.external_qm is not None
            else detect_runners(runner_context)
        ),
        pq.capabilities,
    )
    app.state.pq = pq
    app.state.runners = runners
    crystal_tools = _load_crystal_tools()
    can_load_guests = guests_available()
    can_import_amber = amber_available()
    can_prepare_protein = protein_available()

    @app.middleware("http")
    async def log_request(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        try:
            response = await call_next(request)
        except Exception:
            event_log.exception("Request failed · %s %s", request.method, request.url.path)
            raise
        if response.status_code >= 500:
            event_log.error(
                "Request failed · %s %s · HTTP %d",
                request.method,
                request.url.path,
                response.status_code,
            )
        elif response.status_code >= 400:
            event_log.warning(
                "Request rejected · %s %s · HTTP %d",
                request.method,
                request.url.path,
                response.status_code,
            )
        else:
            event_log.debug(
                "%s %s · HTTP %d",
                request.method,
                request.url.path,
                response.status_code,
            )
        return response

    if watch_run is not None:
        progress_path = watch_run.resolve() / "run-logs" / "progress.tsv"

        @app.get("/api/run/progress")
        def run_progress() -> Response:
            try:
                with progress_path.open(encoding="ascii") as progress:
                    version, state, *counts = progress.read(256).strip().split("\t")
                stage, completed, total, exit_code = map(int, counts)
                if (
                    version != "1"
                    or state not in {"running", "completed", "failed"}
                    or not 0 <= completed <= stage <= total
                    or total < 1
                ):
                    raise ValueError("Invalid progress")
                payload = dict(
                    state=state, stage=stage, completed=completed, total=total,
                    exit_code=exit_code,
                )
            except FileNotFoundError:
                payload = {"state": "waiting"}
            except (OSError, ValueError) as error:
                raise HTTPException(503, "Run progress is unavailable.") from error
            return Response(
                json.dumps(payload), media_type="application/json",
                headers={"Cache-Control": "no-store"},
            )

    @app.get("/api/health")
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "version": __version__,
            "watching_run": watch_run is not None,
            "pq": {
                "found": pq.found,
                "version": pq.version,
                "validation_available": pq.validation_available,
                "capabilities_issue": pq.capabilities_issue,
            },
        }

    protein_lock = Lock()
    guest_lock = Lock()

    @app.get("/api/bootstrap", response_model=Bootstrap)
    def bootstrap() -> Bootstrap:
        return Bootstrap(
            version=__version__,
            target_pq_release=TARGET_PQ_RELEASE,
            pq=pq,
            runners=runners,
            presets=list_presets(),
            can_load_guests=can_load_guests,
            can_import_amber=can_import_amber,
            can_prepare_protein=can_prepare_protein,
            watching_run=watch_run is not None,
            can_prepare_crystal=crystal_tools is not None,
            can_start_run=managed is not None and pq.supports_validation("portable"),
        )

    @app.post(
        "/api/structure/analyze",
        response_model=StructureAnalysis,
    )
    async def analyze(file: UploadFile = File(...)) -> StructureAnalysis:
        try:
            structure = parse_structure_bytes(
                file.filename or "structure", await _read_structure(file)
            )
            result = analyze_structure(structure)
            event_log.info(
                "Structure loaded · %d atoms · %s",
                result.summary.atom_count,
                structure.source_format,
            )
            return result
        except (UnicodeDecodeError, ValueError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @app.post("/api/structure/crystal")
    def prepare_crystal_structure(
        file: UploadFile = File(...),
        repeat_a: int = Form(1),
        repeat_b: int = Form(1),
        repeat_c: int = Form(1),
        block: str | None = Form(None),
    ) -> Response:
        if Path(file.filename or "").suffix.lower() != ".cif":
            raise HTTPException(400, "Choose a CIF file.")
        if crystal_tools is None:
            raise HTTPException(503, "Crystal preparation requires PQAnalysis with CIF support.")
        prepare_crystal, write_restart_file = crystal_tools
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.cif"
            restart = Path(directory) / "supercell.rst"
            content = file.file.read(_MAX_STRUCTURE_BYTES + 1)
            if len(content) > _MAX_STRUCTURE_BYTES:
                raise HTTPException(413, "The CIF exceeds the upload limit.")
            source.write_bytes(content)
            try:
                system = prepare_crystal(
                    str(source), (repeat_a, repeat_b, repeat_c), block=block or None,
                )
                write_restart_file(system, str(restart))
            except (ValueError, AssertionError, IndexError, KeyError) as error:
                raise HTTPException(400, str(error) or "Invalid CIF geometry.") from error
            return Response(restart.read_bytes(), media_type="text/plain")

    @app.post("/api/structure/guests")
    async def place_guest_molecules(
        framework: UploadFile = File(...),
        guest: UploadFile = File(...),
        count: int = Form(...),
    ) -> Response:
        if not can_load_guests:
            raise HTTPException(503, "Guest placement requires PQAnalysis.")
        if Path(guest.filename or "").suffix.lower() != ".xyz":
            raise HTTPException(400, "Choose an XYZ guest file.")
        if not guest_lock.acquire(blocking=False):
            raise HTTPException(409, "Guest placement is already running.")
        try:
            host_bytes = await _read_structure(framework)
            guest_bytes = await guest.read(32769)
            if len(guest_bytes) > 32768:
                raise HTTPException(413, "The XYZ exceeds the upload limit.")
            with tempfile.TemporaryDirectory() as directory:
                structure = await run_in_threadpool(
                    Structure.model_validate_json, host_bytes,
                )
                result = await run_in_threadpool(
                    load_guests, structure, guest_bytes, count, Path(directory),
                )
            return Response(result, media_type="text/plain")
        except (ValueError, AssertionError, KeyError) as error:
            raise HTTPException(400, str(error) or "Invalid structure.") from error
        finally:
            guest_lock.release()

    @app.post("/api/structure/amber", response_model=AmberImport)
    async def import_amber_pair(
        topology: UploadFile = File(...),
        coordinates: UploadFile = File(...),
    ) -> AmberImport:
        if not can_import_amber:
            raise HTTPException(status_code=503, detail="AMBER import requires the PQSetup amber extra.")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            topology_file = root / "system.prmtop"
            coordinates_file = root / "system.inpcrd"
            topology_file.write_bytes(await _read_structure(topology))
            coordinates_file.write_bytes(await _read_structure(coordinates))
            try:
                return await run_in_threadpool(import_amber, topology_file, coordinates_file, root)
            except ValueError as error:
                raise HTTPException(status_code=400, detail=str(error)) from error

    @app.post("/api/structure/protein", response_model=ProteinImport)
    async def prepare_protein_structure(
        file: UploadFile = File(...),
        padding_nm: float = Form(1.0),
    ) -> ProteinImport:
        if Path(file.filename or "").suffix.lower() != ".pdb":
            raise HTTPException(400, "Choose a PDB file.")
        if not 1.0 <= padding_nm <= 2.0:
            raise HTTPException(400, "Water padding must be between 1 and 2 nm.")
        if not can_prepare_protein:
            raise HTTPException(503, "Protein preparation requires the PQSetup protein extra.")
        if not protein_lock.acquire(blocking=False):
            raise HTTPException(409, "Protein preparation is already running.")
        try:
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = root / "source.pdb"
                source.write_bytes(await _read_structure(file))
                try:
                    return await run_in_threadpool(prepare_protein_import, source, root, padding_nm)
                except (UnicodeDecodeError, ValueError) as error:
                    raise HTTPException(400, detail=str(error)) from error
        finally:
            protein_lock.release()

    @app.post(
        "/api/structure/perturb",
        response_model=PerturbationResult,
    )
    async def perturb(
        file: UploadFile = File(...),
        sigma: float | None = Form(default=None),
        sigma_angstrom: float | None = Form(default=None),
        seed: int = Form(default=238917),
    ) -> PerturbationResult:
        width = sigma_angstrom if sigma_angstrom is not None else sigma
        if width is None:
            width = 0.01
        try:
            structure = parse_structure_bytes(
                file.filename or "structure", await _read_structure(file)
            )
            result = perturb_structure(structure, width, seed)
            event_log.info(
                "Structure perturbed · %d atoms · σ=%g Å · seed=%d",
                result.summary.atom_count,
                result.sigma_angstrom,
                result.seed,
            )
            return result
        except (UnicodeDecodeError, ValueError) as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @app.post("/api/input/render", response_model=RenderResult)
    def render(setup: SimulationSetup) -> RenderResult:
        return render_input(setup, external_qm=pq.external_qm)

    plan_structures: dict[str, Structure] = {}
    plan_structures_lock = Lock()

    @app.post("/api/plan/render", response_model=PlanRenderResult)
    def render_plan(request: RunPlanRequest) -> PlanRenderResult:
        key = request.structure_key
        structure = request.structure
        if structure is not None:
            key = sha256(structure.model_dump_json().encode()).hexdigest()
            with plan_structures_lock:
                plan_structures.pop(key, None)
                plan_structures[key] = structure
                while len(plan_structures) > PLAN_STRUCTURE_CACHE:
                    plan_structures.pop(next(iter(plan_structures)))
        elif key is not None:
            with plan_structures_lock:
                structure = plan_structures.get(key)
            if structure is None:
                raise HTTPException(
                    status_code=409,
                    detail="The structure is no longer on the server; send it again.",
                )
        result = render_run_plan(
            request.model_copy(update={"structure": structure, "structure_key": None}),
            pq=pq,
            runners=runners,
        )
        return result.model_copy(update={"structure_key": key})

    def export_archive(request: ExportRequest) -> Response:
        request = _with_seeded_companions(
            request,
            pq_executable=pq.executable if pq.found else None,
            external_qm=pq.external_qm,
        )
        if (
            plan_requested(request.sampling_run_count, request.equilibration)
            or request.setup.job_type == "mm-md"
            or bool(request.setup_files)
            or bool(required_qm_file_roles(request.setup, pq.external_qm))
        ):
            return _export_plan(
                request,
                pq=pq,
                runners=runners,
            )
        rendered = render_input(request.setup, external_qm=pq.external_qm)
        if not rendered.valid:
            raise HTTPException(
                status_code=422,
                detail=[item.model_dump() for item in rendered.diagnostics],
            )
        analysis = analyze_structure(request.structure)
        if not analysis.valid:
            raise HTTPException(
                status_code=422,
                detail=[item.model_dump() for item in analysis.diagnostics],
            )
        if request.structure.cell_generated and request.setup.ensemble == "NPT":
            raise HTTPException(
                status_code=422,
                detail=[
                    Diagnostic(
                        code="conditions.generated_cell_npt",
                        severity="error",
                        message=(
                            "NPT needs a physical periodic cell, "
                            "not a generated vacuum cell."
                        ),
                    ).model_dump()
                ],
            )
        archive = io.BytesIO()
        project_name = _safe_name(request.project_name)
        input_name = f"{project_name}.in"
        structure_name = Path(request.setup.start_file).name
        exported_structure = request.structure.model_copy(deep=True)
        if request.setup.initialize_velocities:
            for atom in exported_structure.atoms:
                atom.velocity = None
                atom.force = None
        structure_content = format_pq_restart(exported_structure)
        structure_hash = sha256(structure_content.encode("utf-8")).hexdigest()
        input_hash = sha256(rendered.input_text.encode("utf-8")).hexdigest()
        if (
            request.preparation
            and request.preparation.prepared_sha256 != structure_hash
        ):
            raise HTTPException(
                status_code=422,
                detail=(
                    "Prepared coordinates do not match the recorded "
                    "perturbation. Apply the preparation again."
                ),
            )
        validation_results = _validate_export_inputs(
            pq,
            input_names=[input_name],
            files=[
                (input_name, rendered.input_text),
                (structure_name, structure_content),
            ],
        )
        manifest = {
            "schema_version": 1,
            "project_name": project_name,
            "pqsetup_version": __version__,
            "target_pq_release": TARGET_PQ_RELEASE,
            "setup": request.setup.model_dump(mode="json"),
            "files": {
                "input": {
                    "name": input_name,
                    "sha256": input_hash,
                },
                "structure": {
                    "name": structure_name,
                    "sha256": structure_hash,
                },
            },
            "structure": {
                "source_name": request.structure.source_name,
                "source_format": request.structure.source_format,
                "atom_count": len(request.structure.atoms),
                "periodic": request.structure.periodic,
                "wrapped_centered": request.structure.wrapped_centered,
                "cell_generated": request.structure.cell_generated,
                "cell_padding_angstrom": request.structure.cell_padding_angstrom,
                "velocities": (
                    "initialized_by_pq"
                    if request.setup.initialize_velocities
                    else "preserved"
                ),
            },
            "preparation": (
                request.preparation.model_dump(mode="json")
                if request.preparation
                else None
            ),
        }
        _add_validation_manifest(manifest, pq, validation_results)
        with zipfile.ZipFile(
            archive, mode="w", compression=zipfile.ZIP_DEFLATED
        ) as bundle:
            bundle.writestr(input_name, rendered.input_text)
            bundle.writestr(structure_name, structure_content)
            bundle.writestr(
                "pqproject.json",
                json.dumps(manifest, indent=2) + "\n",
            )
        return Response(
            content=archive.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": (f'attachment; filename="{project_name}.zip"')
            },
        )

    @app.post("/api/project/export")
    def export_project(request: ExportRequest) -> Response:
        response = export_archive(request)
        event_log.info(
            "Project exported · %s.zip · %d bytes",
            _safe_name(request.project_name),
            len(response.body),
        )
        return response

    if managed is not None:
        def require_local_post(request: Request) -> None:
            origin = request.headers.get("origin")
            if origin is not None and origin != f"http://{request.headers['host']}":
                raise HTTPException(403, "Use the local PQSetup interface.")
            if request.headers.get("sec-fetch-site") not in {None, "same-origin"}:
                raise HTTPException(403, "Use the local PQSetup interface.")
            if request.headers.get("content-type", "").split(";")[0] != "application/json":
                raise HTTPException(415, "Expected JSON.")

        @app.post("/api/run/start", status_code=202)
        def start_run(request: Request, project: ExportRequest):
            require_local_post(request)
            if not pq.found or not pq.executable:
                raise HTTPException(503, "PQ is not available on the server.")
            project = _with_seeded_companions(
                project, pq_executable=pq.executable, external_qm=pq.external_qm,
            )
            bundle = _export_plan(project, pq=pq, runners=runners)
            try:
                managed.start(bundle.body, pq.executable)
            except OSError as error:
                raise HTTPException(503, f"Could not start PQ: {error}") from error
            return managed.progress

        @app.get("/api/run/managed")
        def managed_progress():
            return Response(
                json.dumps(managed.progress), media_type="application/json",
                headers={"Cache-Control": "no-store"},
            )

        @app.api_route("/run-app/{tool}/{stage}/{path:path}", methods=["GET", "POST"])
        async def run_app(request: Request, tool: Literal["viewer", "enalyzer"], stage: int, path: str):
            return await serve_run_app(managed, request, tool, stage, path, app.state.run_app_client)

    frontend_candidates = (
        Path(__file__).resolve().parents[1] / "frontend" / "dist",
        Path(__file__).resolve().parent / "static",
    )
    frontend = next(
        (candidate for candidate in frontend_candidates if candidate.is_dir()),
        None,
    )
    if frontend:
        app.mount("/", StaticFiles(directory=frontend, html=True), name="ui")
    else:
        event_log.warning("Web interface assets were not found")
    return app


async def _read_structure(file: UploadFile) -> bytes:
    content = await file.read(_MAX_STRUCTURE_BYTES + 1)
    if len(content) > _MAX_STRUCTURE_BYTES:
        raise HTTPException(
            status_code=413,
            detail="Structure files must be 100 MB or smaller.",
        )
    return content


def _safe_name(value: str) -> str:
    name = "".join(
        character
        for character in Path(value).name
        if character.isalnum() or character in {"-", "_"}
    ).strip("-_")
    return name or "pq-run"


def _with_seeded_companions(
    request: ExportRequest,
    *,
    pq_executable: str | None,
    external_qm,
) -> ExportRequest:
    required = list(required_qm_file_roles(request.setup, external_qm))
    files = [
        SetupFile(role=item.role, name=item.name, content=item.content or "")
        for item in request.setup_files
    ]
    roles_to_seed: list[SetupFileRole] = []
    for role in required:
        if role not in SEEDABLE_ROLES or not role_needs_seed(role, files):
            continue
        if not structure_fits_water_companions(request.structure):
            label = (
                "DFTB+ template"
                if role == "dftb_template"
                else "molecule descriptor"
            )
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Upload a {label} for this structure. "
                    "The bundled companion only covers H and O."
                ),
            )
        if role == "dftb_template" and discover_slakos_3ob(pq_executable) is None:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Upload a DFTB+ template, or install PQ's 3ob slakos set "
                    "so the bundled water template can be filled in."
                ),
            )
        roles_to_seed.append(role)

    refs = [
        SetupFileReference(role=item.role, name=item.name, content=item.content)
        for item in files
    ]
    setup, _refs = with_seeded_setup_references(
        request.setup,
        refs,
        roles_to_seed,
    )
    if not roles_to_seed:
        return request.model_copy(update={"setup": setup, "setup_files": files})

    seeded = seed_missing_setup_files(
        setup,
        files,
        roles_to_seed,
        pq_executable=pq_executable,
    )
    return request.model_copy(update={"setup": setup, "setup_files": seeded})


def _export_plan(
    request: ExportRequest,
    *,
    pq: PQStatus,
    runners: list[RunnerStatus],
) -> Response:
    _validate_setup_file_contents(request)
    setup_content_diagnostics = validate_mm_setup_contents(
        request.setup,
        request.structure,
        request.setup_files,
    )
    if setup_content_diagnostics:
        raise HTTPException(
            status_code=422,
            detail=[item.model_dump() for item in setup_content_diagnostics],
        )

    plan_request = RunPlanRequest(
        setup=request.setup,
        structure=request.structure,
        equilibration=request.equilibration,
        sampling_run_count=request.sampling_run_count or 1,
        setup_files=[
            SetupFileReference(role=item.role, name=item.name)
            for item in request.setup_files
        ],
    )
    rendered = render_run_plan(plan_request, pq=pq, runners=runners)
    if not rendered.valid:
        raise HTTPException(
            status_code=422,
            detail=[item.model_dump() for item in rendered.diagnostics],
        )

    analysis = analyze_structure(request.structure)
    if not analysis.valid:
        raise HTTPException(
            status_code=422,
            detail=[item.model_dump() for item in analysis.diagnostics],
        )
    mm_structure_diagnostics = validate_mm_structure(
        request.setup,
        request.structure,
    )
    if mm_structure_diagnostics:
        raise HTTPException(
            status_code=422,
            detail=[item.model_dump() for item in mm_structure_diagnostics],
        )
    project_name = _safe_name(request.project_name)
    structure_name = Path(request.setup.start_file).name
    initializes_velocities = bool(
        request.setup.initialize_velocities
        or (request.equilibration and request.equilibration.enabled)
    )
    exported_structure = request.structure.model_copy(deep=True)
    if initializes_velocities:
        for atom in exported_structure.atoms:
            atom.velocity = None
            atom.force = None
    prepared_content = format_pq_restart(exported_structure)
    prepared_hash = sha256(prepared_content.encode("utf-8")).hexdigest()
    if request.preparation and request.preparation.prepared_sha256 != prepared_hash:
        raise HTTPException(
            status_code=422,
            detail=(
                "Prepared coordinates do not match the recorded "
                "perturbation. Apply the preparation again."
            ),
        )
    if request.setup.job_type == "mm-md" and request.structure.cell_generated:
        exported_structure.cell = None
        exported_structure.periodic = (False, False, False)
        exported_structure.wrapped_centered = False
    structure_content = format_pq_restart(exported_structure)
    structure_hash = sha256(structure_content.encode("utf-8")).hexdigest()

    input_files = [
        {
            "name": item.name,
            "sha256": sha256(item.input_text.encode("utf-8")).hexdigest(),
            "stage": item.stage_id,
            "label": item.stage_label,
            "steps": item.steps,
            "stage_index": item.stage_index,
            "stage_count": item.stage_count,
            "segment_index": item.segment_index,
            "segment_count": item.segment_count,
            "calculator": item.calculator_id,
            "start_file": item.start_file,
            "restart_file": item.restart_file,
        }
        for item in rendered.files
    ]
    execution_order = [item.name for item in rendered.files]
    _validate_setup_file_collisions(
        request,
        {
            *execution_order,
            *(item.restart_file for item in rendered.files),
            structure_name,
            RUN_SCRIPT_NAME,
            "pqproject.json",
            "run-logs",
            ".pqsetup",
        },
    )
    setup_file_entries = [
        {
            "role": item.role,
            "name": item.name,
            "sha256": sha256(item.content.encode("utf-8")).hexdigest(),
        }
        for item in request.setup_files
    ]
    run_script = render_run_script(
        execution_order,
        output_prefixes=[
            item.restart_file.removesuffix(".rst") for item in rendered.files
        ],
        python_modules=python_requirements(
            item.calculator_id for item in rendered.files
        ),
    )
    run_script_hash = sha256(run_script.encode("utf-8")).hexdigest()
    validation_results = _validate_export_inputs(
        pq,
        input_names=[
            planned.name for planned in _representative_inputs(rendered.files)
        ],
        files=[
            *((planned.name, planned.input_text) for planned in rendered.files),
            (structure_name, structure_content),
            *(
                (setup_file.name, setup_file.content)
                for setup_file in request.setup_files
            ),
        ],
    )
    aliases = {"mace": "mace_mp"}
    runner_by_id = {item.id: item for item in runners}
    runner_id = request.setup.runner
    status = runner_by_id.get(aliases.get(runner_id, runner_id)) if runner_id else None
    environment_calculator = (
        None
        if request.setup.job_type == "mm-md"
        else {
            "id": runner_id,
            "detected": bool(status and status.installed),
            "calculator_ready": bool(status and status.ready),
            "available_in_pq": status.available_in_pq if status else None,
            "ready": bool(
                status
                and status.ready
                and status.available_in_pq is not False
            ),
            "version": status.version if status else None,
            "detail": (
                status.detail
                if status
                else "No environment status is available for this calculator."
            ),
        }
    )
    # Describe the setup the inputs were written from, not the raw request.
    plan_manifest = plan_request.model_copy(
        update={"setup": rendered.setup or plan_request.setup}
    ).model_dump(mode="json", exclude={"structure"})
    for setup_file in plan_manifest["setup_files"]:
        setup_file.pop("content", None)

    manifest = {
        "schema_version": 3,
        "project_name": project_name,
        "pqsetup_version": __version__,
        "target_pq_release": TARGET_PQ_RELEASE,
        "plan": plan_manifest,
        "files": {
            "inputs": input_files,
            "structure": {
                "name": structure_name,
                "sha256": structure_hash,
            },
            "run_script": {
                "name": RUN_SCRIPT_NAME,
                "sha256": run_script_hash,
                "shell": "bash",
            },
            "setup_files": setup_file_entries,
        },
        "execution_order": execution_order,
        "environment": {
            "pq_detected": pq.found,
            "pq_version": pq.version,
            "calculator": environment_calculator,
        },
        "method": {
            "id": (
                "molecular_mechanics"
                if request.setup.job_type == "mm-md"
                else runner_id
            ),
            "label": (
                mm_method_label(request.setup.mm_force_field)
                if request.setup.job_type == "mm-md"
                else rendered.files[0].calculator_label
            ),
        },
        "diagnostics": [
            item.model_dump(mode="json")
            for item in rendered.diagnostics
            if item.severity != "error"
        ],
        "structure": {
            "source_name": request.structure.source_name,
            "source_format": request.structure.source_format,
            "atom_count": len(request.structure.atoms),
            "periodic": request.structure.periodic,
            "wrapped_centered": request.structure.wrapped_centered,
            "cell_generated": request.structure.cell_generated,
            "cell_padding_angstrom": request.structure.cell_padding_angstrom,
            "velocities": (
                "initialized_by_pq" if initializes_velocities else "preserved"
            ),
        },
        "preparation": (
            request.preparation.model_dump(mode="json") if request.preparation else None
        ),
    }
    _add_validation_manifest(manifest, pq, validation_results)

    archive = io.BytesIO()
    with zipfile.ZipFile(
        archive,
        mode="w",
        compression=zipfile.ZIP_DEFLATED,
    ) as bundle:
        for planned in rendered.files:
            bundle.writestr(planned.name, planned.input_text)
        bundle.writestr(structure_name, structure_content)
        for setup_file in request.setup_files:
            bundle.writestr(setup_file.name, setup_file.content)
        _write_executable(bundle, RUN_SCRIPT_NAME, run_script)
        bundle.writestr(
            "pqproject.json",
            json.dumps(manifest, indent=2) + "\n",
        )
    return Response(
        content=archive.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{project_name}.zip"'},
    )


def _representative_inputs(files: list[PlannedInput]) -> list[PlannedInput]:
    equilibration = next(
        (item for item in files if item.stage_id == "equilibration"),
        None,
    )
    first_sampling = next(
        (
            item
            for item in files
            if item.stage_id == "sampling" and item.segment_index == 1
        ),
        None,
    )
    continuation = next(
        (
            item
            for item in files
            if item.stage_id == "sampling"
            and item.segment_index is not None
            and item.segment_index > 1
        ),
        None,
    )
    return [
        item
        for item in (equilibration, first_sampling, continuation)
        if item is not None
    ]


def _validate_export_inputs(
    pq: PQStatus,
    *,
    input_names: list[str],
    files: list[tuple[str, str]],
) -> list[PQValidationResult]:
    if not pq.found or not pq.executable or not pq.supports_validation("portable"):
        return []

    try:
        with tempfile.TemporaryDirectory(prefix="pqsetup-validation-") as directory:
            root = Path(directory)
            for name, content in files:
                (root / name).write_text(content, encoding="utf-8")
            results = [
                validate_pq_input(
                    pq.executable,
                    root / name,
                    scope="portable",
                )
                for name in input_names
            ]
    except (OSError, UnicodeError) as error:
        raise HTTPException(
            status_code=422,
            detail=f"Validation files could not be prepared: {error}",
        ) from error
    except PQValidationError as error:
        raise HTTPException(
            status_code=503,
            detail=f"PQ input validation could not be completed: {error}",
        ) from error

    invalid_diagnostics = [
        diagnostic.model_dump(mode="json")
        for result in results
        if not result.valid
        for diagnostic in result.diagnostics
    ]
    if invalid_diagnostics:
        raise HTTPException(status_code=422, detail=invalid_diagnostics)
    if any(not result.valid for result in results):
        raise HTTPException(
            status_code=422,
            detail="PQ rejected a generated input without a diagnostic.",
        )
    return results


def _add_validation_manifest(
    manifest: dict,
    pq: PQStatus,
    results: list[PQValidationResult],
) -> None:
    if not results:
        manifest["validation"] = {
            "status": "not_run",
            "scope": "portable",
            "detail": (
                pq.detail
                if not pq.found
                else "Installed PQ does not advertise portable validation."
            ),
            "results": [],
        }
        return
    manifest["validation"] = {
        "status": "passed",
        "scope": "portable",
        "pq_version": pq.version,
        "results": [
            result.model_dump(mode="json", by_alias=True) for result in results
        ],
    }


def _validate_setup_file_contents(request: ExportRequest) -> None:
    total_bytes = 0
    for item in request.setup_files:
        if item.name in {".", ".."} or Path(item.name).name != item.name:
            raise HTTPException(
                status_code=422,
                detail=f"Setup file '{item.name}' must be a filename.",
            )
        try:
            name_bytes = len(item.name.encode("utf-8"))
        except UnicodeEncodeError as error:
            raise HTTPException(
                status_code=422,
                detail="A setup filename is invalid.",
            ) from error
        if name_bytes > 255:
            raise HTTPException(
                status_code=422,
                detail=f"Setup file '{item.name}' has a filename that is too long.",
            )
        if not item.content.strip() and item.role != "topology":
            raise HTTPException(
                status_code=422,
                detail=f"Setup file '{item.name}' is empty.",
            )
        if "\x00" in item.content:
            raise HTTPException(
                status_code=422,
                detail=f"Setup file '{item.name}' contains binary data.",
            )
        try:
            total_bytes += len(item.content.encode("utf-8"))
        except UnicodeEncodeError as error:
            raise HTTPException(
                status_code=422,
                detail=f"Setup file '{item.name}' is not valid UTF-8 text.",
            ) from error
        if total_bytes > _MAX_SETUP_FILE_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Setup files must be 100 MB or smaller in total.",
            )


def _validate_setup_file_collisions(
    request: ExportRequest,
    reserved_names: set[str],
) -> None:
    reserved = {name.casefold() for name in reserved_names}
    for item in request.setup_files:
        if item.name.casefold() in reserved:
            raise HTTPException(
                status_code=422,
                detail=f"Setup file '{item.name}' conflicts with a generated file.",
            )


def _write_executable(
    bundle: zipfile.ZipFile,
    name: str,
    content: str,
) -> None:
    archive_entry = zipfile.ZipInfo(name)
    archive_entry.create_system = 3
    archive_entry.external_attr = 0o100755 << 16
    archive_entry.compress_type = zipfile.ZIP_DEFLATED
    bundle.writestr(archive_entry, content)
