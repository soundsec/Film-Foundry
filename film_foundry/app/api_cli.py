"""Versioned JSON-over-stdio adapter for the headless workflows."""

from __future__ import annotations

from contextlib import redirect_stdout
from dataclasses import asdict
import base64
import json
from pathlib import Path
import sys

from film_foundry import __version__
from film_foundry.app.api import WORKFLOW_COMMANDS, WorkflowError, WorkflowRequest, run_request
from film_foundry.app.control import WorkflowCancelled, WorkflowControl
from film_foundry.app.characteristic_curve import measure_curve
from film_foundry.app.source_seed import validate_offset
from film_foundry.app.workflow import config_from_share_code
from film_foundry.app.workflow_session import MAX_HANDLES, MAX_RESIDENT_BYTES, WorkflowSession
from film_foundry.core.atomic_io import strict_json_loads
from film_foundry.core.computation_control import cancellation_scope
from film_foundry.core.frame_identity import FRAME_IDENTITY_KEY, frame_identity_from_mapping, normalize_frame_identity
from film_foundry.core.io_utils import png_compression_level, quantize_output_rgb, save_image_bundle
from film_foundry.core.sidecar import final_positive_sidecar
from film_foundry.model.config import DarkroomConfig


API_VERSION = 1
MAX_REQUEST_BYTES = 8 * 1024 * 1024
_CONFIG_FIELDS = ("config", "config_path", "config_share")
_REQUEST_FIELDS = {
    "api_version", "command", "input_path", "output_path", *_CONFIG_FIELDS,
    "scaled_override", FRAME_IDENTITY_KEY, "optical_relay", "source_body_id", "path_seed_offset",
}
_STAGE_FIELDS = (*_CONFIG_FIELDS, "input_handle", "scaled_override", FRAME_IDENTITY_KEY, "path_seed_offset")
_SESSION_FIELDS = {
    "info": (),
    "validate_config": _CONFIG_FIELDS,
    "measure_curve": _CONFIG_FIELDS,
    "load_photo": ("input_path", "scaled_override", *_CONFIG_FIELDS),
    "load_latent": ("input_path",),
    "load_medium": ("input_path",),
    "expose": _STAGE_FIELDS,
    "develop_latent": _STAGE_FIELDS,
    "scan": ("input_handle", *_CONFIG_FIELDS),
    "release": ("input_handle",),
}


def add_parser(subparsers) -> None:
    api = subparsers.add_parser("api", help="Discover or call the versioned JSON workflow API.")
    actions = api.add_subparsers(dest="api_action", required=True)
    actions.add_parser("info", help="Print the API version and available commands as JSON.")
    run = actions.add_parser("run", help="Read one UTF-8 JSON request and write one JSON response.")
    run.add_argument("--request", type=Path, metavar="FILE", help="Read the request from a file instead of stdin.")
    run.add_argument("--progress", action="store_true", help="Write workflow progress to stderr.")
    serve = actions.add_parser("serve", help="Process UTF-8 JSON lines and retain stages for the caller.")
    serve.add_argument("--progress", action="store_true", help="Write workflow progress to stderr.")


def _info() -> dict:
    return {
        "app_version": __version__, "commands": WORKFLOW_COMMANDS,
        "session": {
            "protocol": "jsonl", "commands": list(_SESSION_FIELDS), "max_request_bytes": MAX_REQUEST_BYTES,
            "max_handles": MAX_HANDLES, "max_resident_bytes": MAX_RESIDENT_BYTES,
        },
    }


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string.")
    return value


def _read_request(path: Path | None) -> object:
    if path is not None:
        return strict_json_loads(path.read_text(encoding="utf-8-sig"))
    stream = getattr(sys.stdin, "buffer", None)
    text = stream.read().decode("utf-8-sig") if stream is not None else sys.stdin.read().removeprefix("\ufeff")
    return strict_json_loads(text)


def _config(payload: dict) -> DarkroomConfig:
    fields = [field for field in _CONFIG_FIELDS if field in payload]
    if len(fields) > 1:
        raise ValueError("Choose one of config, config_path, or config_share.")
    if "config" in payload:
        return DarkroomConfig.from_dict(payload["config"])
    if "config_path" in payload:
        return DarkroomConfig.from_json(Path(_text(payload["config_path"], "config_path")).resolve())
    if "config_share" in payload:
        return config_from_share_code(_text(payload["config_share"], "config_share"))
    return DarkroomConfig()


def _check_version(payload: object) -> None:
    if not isinstance(payload, dict):
        raise ValueError("The request must be a JSON object.")
    version = payload.get("api_version")
    if type(version) is not int or version != API_VERSION:
        raise WorkflowError("unsupported_api_version", f"api_version must be {API_VERSION}.")


def _check_fields(payload: dict, allowed) -> None:
    unknown = payload.keys() - set(allowed)
    if unknown:
        raise ValueError(f"Unknown request fields: {', '.join(sorted(unknown))}.")


def _scaled_override(payload: dict) -> bool:
    value = payload.get("scaled_override", False)
    if type(value) is not bool:
        raise ValueError("scaled_override must be a boolean.")
    return value


def _input_path(payload: dict) -> Path:
    path = Path(_text(payload.get("input_path"), "input_path")).resolve()
    if not path.is_file():
        raise WorkflowError("input_not_found", "Input must be an existing file.", path=path)
    return path


def _make_request(payload: object, control: WorkflowControl) -> WorkflowRequest:
    _check_version(payload)
    _check_fields(payload, _REQUEST_FIELDS)
    command = _text(payload.get("command"), "command")
    if command not in WORKFLOW_COMMANDS:
        raise WorkflowError("unsupported_command", f"Unknown workflow command: {command!r}.")
    scaled_override = _scaled_override(payload)
    if command != "reexpose" and {"optical_relay", "source_body_id"} & payload.keys():
        raise ValueError("optical_relay and source_body_id apply only to reexpose.")
    relay = payload.get("optical_relay")
    if relay is not None and not isinstance(relay, dict):
        raise ValueError("optical_relay must be an object.")
    body_id = _text(payload["source_body_id"], "source_body_id") if "source_body_id" in payload else None
    input_path = _input_path(payload)
    output_path = Path(_text(payload.get("output_path"), "output_path")).resolve()
    return WorkflowRequest(
        command=command,
        input_path=input_path,
        output_path=output_path,
        config=_config(payload),
        scaled_override=scaled_override,
        frame_identity=normalize_frame_identity(payload.get(FRAME_IDENTITY_KEY)),
        optical_relay=relay,
        source_body_id=body_id,
        path_seed_offset=payload.get("path_seed_offset"),
        include_scan_preview=False,
        control=control.before_export() if command == "scan" else control,
    )


def _run(payload: object, control: WorkflowControl) -> dict:
    request = _make_request(payload, control)
    result = run_request(request)
    output_path = result.output_path
    artifacts = {key: str(path) for key, path in result.extra.get("paths", {}).items() if path is not None}
    if result.command == "scan":
        scanned = result.extra["scanned"]
        output_path = request.output_path
        sidecar = None
        if request.config.save_sidecar:
            sidecar = final_positive_sidecar(
                negative_path=request.input_path, scan_source=result.source_kind,
                scan_source_path=result.source_path, output_path=output_path,
                config=request.config, scanned=scanned,
            )
        control.report("scan", "saving")
        save_image_bundle(
            scanned.output_srgb, output_path, request.config.output, sidecar,
            protected_paths=(request.input_path, result.source_path or request.input_path),
        )
        artifacts["scan"] = str(output_path)
        if sidecar is not None:
            artifacts["scan_metadata"] = str(output_path.with_suffix(output_path.suffix + ".json"))
        control.output_saved("scan")
    return {
        "command": result.command,
        "input_path": str(request.input_path),
        "output_path": str(output_path),
        "medium_path": str(result.medium_path) if result.medium_path is not None else None,
        "source_kind": result.source_kind,
        "source_path": str(result.source_path) if result.source_path is not None else None,
        "polarity": result.polarity,
        FRAME_IDENTITY_KEY: result.extra.get(FRAME_IDENTITY_KEY),
        "artifacts": artifacts,
    }


def _scan_snapshot(session, handle, config, control):
    import cv2
    from film_foundry.core.image_orientation import rotate_output

    scan = session.scan(handle, config, control=control)
    pixels = rotate_output(scan.output_srgb, config.output.rotation_quarters)
    bit_depth = int(config.output.bit_depth)
    bgr = quantize_output_rgb(pixels, config.output, bgr=True)
    ok, png = cv2.imencode(".png", bgr, [cv2.IMWRITE_PNG_COMPRESSION, png_compression_level()])
    if not ok:
        raise RuntimeError("Failed to encode scan as PNG.")
    control.check_cancel()
    result = {
        "image_png_base64": base64.b64encode(png).decode("ascii"),
        "width": pixels.shape[1], "height": pixels.shape[0], "bit_depth": bit_depth,
        "polarity": scan.input_polarity, "interpreter": scan.interpreter_key,
        FRAME_IDENTITY_KEY: frame_identity_from_mapping(scan.metadata),
    }
    control.output_saved("scan")
    return result


def _session_request(payload, session, control):
    _check_version(payload)
    command = _text(payload.get("command"), "command")
    control.check_cancel()
    if command in WORKFLOW_COMMANDS and "input_handle" not in payload:
        return _run(payload, control)
    if command not in _SESSION_FIELDS:
        raise WorkflowError("unsupported_command", f"Unknown session command: {command!r}.")
    _check_fields(payload, ("api_version", "command", *_SESSION_FIELDS[command]))
    if command == "info":
        return _info()
    if command == "release":
        return session.release(_text(payload.get("input_handle"), "input_handle"))
    config = _config(payload)
    if command == "validate_config":
        return {"config": asdict(config)}
    if command == "measure_curve":
        curve = measure_curve(config)
        return {
            "log_h": curve.log_h.tolist(), "densities_rgb": curve.densities.tolist(),
            "unexposed_rgb": curve.unexposed.tolist(), "positive": curve.positive,
            "thresholds": dict(zip(("toe", "shoulder", "slope"), curve.thresholds)) if curve.thresholds else None,
        }
    if command.startswith("load_"):
        return session.load(command.removeprefix("load_"), _input_path(payload), config,
                            control=control, scaled_override=_scaled_override(payload))
    handle = _text(payload.get("input_handle"), "input_handle")
    if command == "scan":
        return _scan_snapshot(session, handle, config, control)
    stage = session.expose if command == "expose" else session.develop
    return stage(handle, config, control=control, scaled_override=_scaled_override(payload),
                 frame_identity=normalize_frame_identity(payload.get(FRAME_IDENTITY_KEY)),
                 path_seed_offset=validate_offset(payload.get("path_seed_offset")))


def _json_response(ok, **fields):
    # ASCII escapes preserve Unicode paths with any Windows console encoding.
    return json.dumps({"api_version": API_VERSION, "ok": ok, **fields}, allow_nan=False)


def _reply(operation, control, response_fields):
    error_path = None
    try:
        with redirect_stdout(sys.stderr), cancellation_scope(control.check_cancel):
            result = operation()
            return _json_response(True, **response_fields, result=result), 0
    except WorkflowError as exc:
        code, message, error_path = exc.code, str(exc), exc.path
    except (ValueError, TypeError) as exc:
        code, message = "invalid_request", str(exc)
    except (KeyboardInterrupt, WorkflowCancelled):
        code, message = "cancelled", "Workflow cancelled."
    except FileNotFoundError as exc:
        code, message, error_path = "input_not_found", str(exc), exc.filename
    except PermissionError as exc:
        code, message, error_path = "io_permission", str(exc), exc.filename
    except OSError as exc:
        code, message, error_path = "io_error", str(exc), exc.filename
    except Exception as exc:
        code, message = "runtime_failure", str(exc) or type(exc).__name__
    error = {"code": code, "message": message, "path": str(error_path) if error_path else None}
    status = 1
    if code in {"unsupported_api_version", "unsupported_command", "invalid_request"}:
        status = 2
    elif code == "cancelled":
        status = 130
    return _json_response(False, **response_fields, error=error), status


def _serve(control):
    session = WorkflowSession()
    stream = sys.stdin.buffer
    try:
        while line := stream.readline(MAX_REQUEST_BYTES + 1):
            response_fields = {"request_id": None}
            oversized = len(line) > MAX_REQUEST_BYTES
            if oversized:
                while line and not line.endswith(b"\n"):
                    line = stream.readline(MAX_REQUEST_BYTES + 1)

            def operation():
                if oversized:
                    raise ValueError("Request line exceeds the advertised limit.")
                payload = strict_json_loads(line.decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("The request must be a JSON object.")
                response_fields["request_id"] = _text(payload.pop("request_id", None), "request_id")
                return _session_request(payload, session, control)

            response, status = _reply(operation, control, response_fields)
            print(response, flush=True)
            if status == 130:
                return status
            control.check_cancel()
    except (KeyboardInterrupt, WorkflowCancelled):
        return 130
    return 0


def execute(args, control: WorkflowControl) -> int:
    if args.api_action == "info":
        print(_json_response(True, **_info()), flush=True)
        return 0
    if args.api_action == "serve":
        return _serve(control)
    response, status = _reply(lambda: _run(_read_request(args.request), control), control, {})
    print(response, flush=True)
    return status
