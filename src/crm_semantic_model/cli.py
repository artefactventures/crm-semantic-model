"""Command line: fetch a snapshot, convert it, or both.

    HUBSPOT_ACCESS_TOKEN=... crm-semantic-model fetch --out snapshot.json
    crm-semantic-model convert snapshot.json --out model.json
    HUBSPOT_ACCESS_TOKEN=... crm-semantic-model run --out model.json

The token is read from the environment only, never from an argument. A model is written
only after it passes the pinned Ossie schema; nothing is written on any failure. Every file
is written readable by its owner only: a snapshot keeps HubSpot's answers as sent, option
lists included, so it stays with whoever fetched it; the model is what gets shared. A file is
never written through a symbolic link, nor into a directory that others can write to.
"""
from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

from . import convert as conv
from . import reader as rd
from .validate import SchemaIntegrityError, validate

TOKEN_ENV = "HUBSPOT_ACCESS_TOKEN"
EXIT_READ, EXIT_CONVERT, EXIT_INVALID, EXIT_WRITE, EXIT_DAMAGED = 3, 4, 5, 6, 7


def _unsafe_target(path: Path) -> str | None:
    """Why `path` cannot be written privately, or None.

    The package runs on its own, outside the repository it was built in, so it carries this
    check itself. It refuses a symbolic link anywhere in the path (the absolute path must be the
    resolved one: `resolve` follows links, `abspath` does not), and a directory that others can
    write to without the sticky bit, where another user could swap the file. It never changes
    the permissions of a directory the user chose: the file itself is 0600.
    """
    resolved = path.resolve(strict=False)
    if Path(os.path.abspath(path)) != resolved:
        return f"its path goes through a symbolic link; write to {resolved} instead"
    directory = resolved.parent
    try:
        mode = directory.stat().st_mode
    except OSError:
        return None  # a missing directory fails at mkstemp, with its own message
    if mode & stat.S_IWOTH and not mode & stat.S_ISVTX:
        return "its directory is writable by others"
    return None


def _write(path: Path, data: dict) -> int:
    """Write `data` to `path` whole or not at all, readable by its owner only (mkstemp: 0600)."""
    unsafe = _unsafe_target(path)
    if unsafe:
        print(f"crm-semantic-model: will not write {path}: {unsafe}", file=sys.stderr)
        return EXIT_WRITE
    temporary = None
    try:
        handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        temporary = Path(name)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        temporary.replace(path)
    except OSError as error:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        print(f"crm-semantic-model: cannot write {path}: {error}", file=sys.stderr)
        return EXIT_WRITE
    return 0


def _pairs(values: list[str]) -> set[tuple[str, str]]:
    pairs = set()
    for value in values:
        dataset, _, prop = value.partition(".")
        if not dataset or not prop:
            raise argparse.ArgumentTypeError(f"--export-options takes DATASET.PROPERTY, got {value!r}")
        pairs.add((dataset, prop))
    return pairs


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="crm-semantic-model", description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="read the portal's structure into a snapshot")
    run = commands.add_parser("run", help="fetch, then convert")
    convert = commands.add_parser("convert", help="turn a snapshot into an Ossie model")
    convert.add_argument("snapshot", type=Path)
    for command in (fetch, run):
        command.add_argument("--objects", default=",".join(rd.STANDARD_OBJECTS),
                             help="standard objects to read, comma separated; custom objects are read too")
        command.add_argument("--no-custom-objects", action="store_true",
                             help="leave custom objects out, for a token that cannot read them; the model says so")
    for command in (fetch, run, convert):
        command.add_argument("--out", type=Path, required=True)
    for command in (run, convert):
        command.add_argument("--name", default="hubspot", help="the model's name")
        command.add_argument("--source-schema", default="hubspot", help="first part of each dataset's table name")
        command.add_argument("--export-options", nargs="*", default=[], metavar="DATASET.PROPERTY",
                             help="properties whose option list to export; options that are records "
                                  "(owners, users, teams, companies) never are")
    return parser


def main(argv: list[str] | None = None, send: rd.Send | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        export = _pairs(getattr(args, "export_options", []))
    except argparse.ArgumentTypeError as error:
        parser.error(str(error))
    try:
        if args.command == "convert":
            snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
        else:
            token = os.environ.get(TOKEN_ENV, "")
            if not token:
                print(f"crm-semantic-model: set {TOKEN_ENV} to a HubSpot access token", file=sys.stderr)
                return EXIT_READ
            objects = [o.strip() for o in args.objects.split(",") if o.strip()]
            snapshot = rd.fetch_snapshot(rd.Reader(token, send=send), objects=objects,
                                         custom_objects=not args.no_custom_objects)
            if args.command == "fetch":
                return _write(args.out, snapshot)
    except (OSError, ValueError, rd.ReadError) as error:
        print(f"crm-semantic-model: cannot read: {error}", file=sys.stderr)
        return EXIT_READ
    try:
        model = conv.convert(snapshot, model_name=args.name, source_schema=args.source_schema, export_options=export)
    except conv.SnapshotError as error:
        print(f"crm-semantic-model: cannot convert: {error}", file=sys.stderr)
        return EXIT_CONVERT
    try:
        errors = validate(model)
    except SchemaIntegrityError as error:
        print(f"crm-semantic-model: cannot check the model, this package's copy of the Ossie schema is damaged: {error}",
              file=sys.stderr)
        return EXIT_DAMAGED
    if errors:
        print("crm-semantic-model: the model breaks the Ossie schema:\n  " + "\n  ".join(errors), file=sys.stderr)
        return EXIT_INVALID
    return _write(args.out, model)


if __name__ == "__main__":
    sys.exit(main())
