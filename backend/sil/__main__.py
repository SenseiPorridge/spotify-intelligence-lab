"""Command line: python -m sil serve | import <files...> | ask "<question>"."""

from __future__ import annotations

import argparse
import json
import sys

from fastapi.encoders import jsonable_encoder


def main() -> None:
    p = argparse.ArgumentParser(prog="sil", description="Spotify Intelligence Lab")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the app on http://127.0.0.1:8765")
    s.add_argument("--port", type=int, default=8765)
    i = sub.add_parser("import", help="import a Spotify export (zip, folder or JSON files)")
    i.add_argument("paths", nargs="+")
    a = sub.add_parser("ask", help="ask a question and print the answer table")
    a.add_argument("question")
    args = p.parse_args()

    if args.cmd == "serve":
        import uvicorn
        uvicorn.run("sil.api:app", host="127.0.0.1", port=args.port)
        return

    from . import engine, grammar, importer
    from .db import Database
    db = Database()
    if args.cmd == "import":
        report = importer.import_paths(db, args.paths)
        print(json.dumps(jsonable_encoder(report.to_dict()), indent=1))
    elif args.cmd == "ask":
        parse = grammar.parse(args.question, grammar.EntityIndex.build(db), engine.data_bounds(db))
        if parse.error:
            print("Note:", parse.error, file=sys.stderr)
        if parse.spec is None:
            sys.exit(1)
        print("Understood:", parse.interpretation)
        res = engine.run(db, parse.spec)
        print("\t".join(map(str, res.columns)))
        for r in res.rows:
            print("\t".join(f"{v:.2f}" if isinstance(v, float) else str(v) for v in r))


if __name__ == "__main__":
    main()
