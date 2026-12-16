import argparse
from importlib import import_module

from tracker import service, store


def main():
    parser = argparse.ArgumentParser(description="Clinical-trial evidence tracker")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed", help="Load the local pilot")
    refresh = commands.add_parser("refresh", help="Fetch and classify live records for an NCT ID")
    refresh.add_argument("nct_id", nargs="?", default=service.PILOT)
    refresh.add_argument("--abstract-only", action="store_true")
    refresh.add_argument("--assistant", metavar="MODULE:FUNCTION",
                         help="Optional ambiguity-resolution adapter")
    commands.add_parser("tables", help="Show the local database path and table row counts")
    args = parser.parse_args()
    if args.command == "refresh":
        assistant = None
        if args.assistant:
            module, separator, function = args.assistant.partition(":")
            if not separator:
                parser.error("--assistant expects MODULE:FUNCTION")
            assistant = getattr(import_module(module), function)
        try:
            runs = service.refresh_trial(args.nct_id, not args.abstract_only, assistant)
        except (ValueError, service.TrialFetchError) as error:
            parser.error(str(error))
        for provider, status, details in runs:
            print(f"{provider} · {status} · {details}")
    else:
        with store.database() as conn:
            store.initialize(conn)
            if args.command == "seed":
                service.seed_pilot(conn)
            for table in store.TABLES:
                print(f"{table:20} {conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]}")
    print(store.DB_PATH.resolve())


if __name__ == "__main__":
    main()
