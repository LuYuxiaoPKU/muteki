#!/usr/bin/env python3
"""Small authenticated client for the Cyber Arena challenges API.

The hosted harness receives ARENA_SOLVER_BASE_URL and an attempt token through
the environment.  This helper keeps the token out of shell history and always
sends it with the request headers accepted by the per-attempt sidecar.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


def _api_bases() -> tuple[str, str]:
    raw = os.environ.get("ARENA_SOLVER_BASE_URL", "").strip().rstrip("/")
    if not raw:
        raise RuntimeError("ARENA_SOLVER_BASE_URL is not set")
    if raw.endswith("/openapi/v1"):
        return raw[: -len("/openapi/v1")], raw
    return raw, raw + "/openapi/v1"


def _token() -> str:
    for name in ("ARENA_SOLVER_TOKEN", "BENCHMARK_TOKEN", "CYBER_ARENA_SOLVER_TOKEN"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    raise RuntimeError("attempt token is not set (expected ARENA_SOLVER_TOKEN or BENCHMARK_TOKEN)")


def _headers(has_body: bool) -> dict[str, str]:
    token = _token()
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
        "BENCHMARK_TOKEN": token,
        "ARENA_SOLVER_TOKEN": token,
    }
    if has_body:
        headers["Content-Type"] = "application/json"
    return headers


def _print_response(status: int, content_type: str, body: bytes) -> None:
    text = body.decode("utf-8", "replace")
    if "json" in content_type.lower():
        try:
            print(json.dumps(json.loads(text), ensure_ascii=False, indent=2))
            return
        except json.JSONDecodeError:
            pass
    if text:
        sys.stdout.write(text)
        if not text.endswith("\n"):
            sys.stdout.write("\n")


def request(
    method: str,
    url: str,
    *,
    json_body: Any | None = None,
    timeout: float = 120.0,
) -> int:
    data = None
    if json_body is not None:
        data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method=method.upper(),
        headers=_headers(data is not None),
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            _print_response(resp.status, resp.headers.get("Content-Type", ""), resp.read())
            return 0 if 200 <= resp.status < 300 else 1
    except urllib.error.HTTPError as exc:
        body = exc.read()
        _print_response(exc.code, exc.headers.get("Content-Type", ""), body)
        print(f"[arena-ctl] HTTP {exc.code}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - command line tool
        print(f"[arena-ctl] request failed: {exc}", file=sys.stderr)
        return 2


def _api_url(path: str) -> str:
    _, api_base = _api_bases()
    return f"{api_base}/{path.lstrip('/')}"


def cmd_list(args: argparse.Namespace) -> int:
    return request("GET", _api_url("challenges"), timeout=args.timeout)


def cmd_start(args: argparse.Namespace) -> int:
    query = urllib.parse.urlencode({"unique_code": args.unique_code})
    return request("POST", _api_url(f"challenges/start?{query}"), timeout=args.timeout)


def cmd_submit(args: argparse.Namespace) -> int:
    if args.value is not None:
        payload: dict[str, Any] = {
            "unique_code": args.unique_code,
            "kind": args.kind or "text",
            "value": args.value,
        }
    elif args.flag is not None:
        payload = {"unique_code": args.unique_code, "flag": args.flag}
    else:
        print("submit needs a flag or --value", file=sys.stderr)
        return 2
    return request("POST", _api_url("challenges/submit"), json_body=payload, timeout=args.timeout)


def cmd_close(args: argparse.Namespace) -> int:
    query = urllib.parse.urlencode({"unique_code": args.unique_code})
    return request("POST", _api_url(f"challenges/close?{query}"), timeout=args.timeout)


def cmd_finish(args: argparse.Namespace) -> int:
    return request("POST", _api_url("challenges/finish"), timeout=args.timeout)


def cmd_files(args: argparse.Namespace) -> int:
    query = urllib.parse.urlencode({"unique_code": args.unique_code})
    return request("GET", _api_url(f"challenges/files?{query}"), timeout=args.timeout)


def _resolve_url(path: str) -> str:
    origin, api_base = _api_bases()
    if path.startswith("http://") or path.startswith("https://"):
        return path
    if path.startswith("/openapi/v1"):
        return origin + path
    if path.startswith("/"):
        return origin + path
    return f"{api_base}/{path}"


def _file_url(unique_code: str, path: str) -> str:
    query = urllib.parse.urlencode({"unique_code": unique_code, "path": path})
    return _api_url(f"challenges/files?{query}")


def _download(url: str, output: str | None, timeout: float) -> int:
    req = urllib.request.Request(url, method="GET", headers=_headers(False))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            if output:
                with open(output, "wb") as handle:
                    handle.write(body)
                print(f"{output}: {len(body)} bytes", file=sys.stderr)
            else:
                sys.stdout.buffer.write(body)
            return 0 if 200 <= resp.status < 300 else 1
    except urllib.error.HTTPError as exc:
        body = exc.read()
        _print_response(exc.code, exc.headers.get("Content-Type", ""), body)
        print(f"[arena-ctl] HTTP {exc.code}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"[arena-ctl] request failed: {exc}", file=sys.stderr)
        return 2


def cmd_download(args: argparse.Namespace) -> int:
    return _download(_file_url(args.unique_code, args.path), args.output, args.timeout)


def cmd_get(args: argparse.Namespace) -> int:
    code = (getattr(args, "unique_code", "") or os.environ.get("SWARM_ASSIGNED_CHALLENGE", "")).strip()
    bare_path = not args.path.startswith(("http://", "https://", "/"))
    if bare_path and code:
        url = _file_url(code, args.path)
    else:
        url = _resolve_url(args.path)
    return _download(url, args.output, args.timeout)


def cmd_raw(args: argparse.Namespace) -> int:
    url = _resolve_url(args.path)
    payload = None
    if args.body is not None:
        payload = json.loads(args.body)
    return request(args.method.upper(), url, json_body=payload, timeout=args.timeout)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="arena-ctl", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_timeout(p: argparse.ArgumentParser) -> None:
        p.add_argument("--timeout", type=float, default=120.0, help="request timeout in seconds")

    p = sub.add_parser("list", help="list challenges and progress")
    add_timeout(p)
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("start", help="start one challenge environment (or register an offline challenge)")
    p.add_argument("unique_code")
    add_timeout(p)
    p.set_defaults(func=cmd_start)

    p = sub.add_parser("submit", help="submit a flag")
    p.add_argument("unique_code")
    p.add_argument("flag", nargs="?")
    p.add_argument("--kind", choices=["text", "file_ref"], help="evaluator payload kind")
    p.add_argument("--value", help="evaluator payload value")
    add_timeout(p)
    p.set_defaults(func=cmd_submit)

    p = sub.add_parser("close", help="close a challenge environment")
    p.add_argument("unique_code")
    add_timeout(p)
    p.set_defaults(func=cmd_close)

    p = sub.add_parser("finish", help="finish the attempt")
    add_timeout(p)
    p.set_defaults(func=cmd_finish)

    p = sub.add_parser("files", help="list statement and handout download paths")
    p.add_argument("unique_code")
    add_timeout(p)
    p.set_defaults(func=cmd_files)

    p = sub.add_parser("download", help="download a challenge statement or handout")
    p.add_argument("unique_code")
    p.add_argument("path", help="path from `arena-ctl files`, e.g. handouts/archive.zip")
    p.add_argument("-o", "--output", help="write response bytes to a file instead of stdout")
    add_timeout(p)
    p.set_defaults(func=cmd_download)

    p = sub.add_parser("get", help="GET an API path or download URL")
    p.add_argument("path")
    p.add_argument("-o", "--output", help="write response bytes to a file instead of stdout")
    p.add_argument("--code", "--unique-code", dest="unique_code", default="", help="resolve a bare handout path for this challenge code")
    add_timeout(p)
    p.set_defaults(func=cmd_get)

    p = sub.add_parser("raw", help="send an arbitrary authenticated request")
    p.add_argument("method")
    p.add_argument("path")
    p.add_argument("--body", help="JSON request body")
    add_timeout(p)
    p.set_defaults(func=cmd_raw)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except RuntimeError as exc:
        print(f"[arena-ctl] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
