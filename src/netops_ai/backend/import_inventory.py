"""Import a validated JSON inventory into the local backend."""

import argparse
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from netops_ai.backend.database import database_engine
from netops_ai.backend.repository import Repository
from netops_ai.config import ConfigurationError
from netops_ai.network import InventoryError, load_inventory


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inventory", type=Path)
    args = parser.parse_args()
    try:
        targets = load_inventory(args.inventory)
        engine = database_engine()
        try:
            added = Repository(engine).import_devices(targets)
        finally:
            engine.dispose()
    except (InventoryError, OSError, UnicodeError):
        parser.error("Check inventory format, file access and conflicting device IDs.")
    except (SQLAlchemyError, ConfigurationError):
        parser.error("Database unavailable. Check configuration and migrations.")
    print(f"Imported {added} new devices, {len(targets) - added} unchanged.")


if __name__ == "__main__":
    main()
