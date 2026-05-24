import json
from pathlib import Path

import click

from auditlog_verify.verify import verify_chain


@click.command()
@click.argument("export_file", type=click.Path(exists=True, path_type=Path))
@click.option("--pubkey", required=True, type=click.Path(exists=True, path_type=Path))
def main(export_file: Path, pubkey: Path) -> None:
    """Verify an audit log export against a public key."""
    data = json.loads(export_file.read_text(encoding="utf-8"))
    events = data.get("events", [])
    seals = data.get("seals", [])
    public_key_pem = pubkey.read_bytes()

    result = verify_chain(events, seals, public_key_pem)
    if result.ok:
        click.echo(
            f"OK: {result.events_checked} events, {result.seals_checked} seals verified"
        )
    else:
        click.echo("FAILED:")
        for err in result.errors:
            click.echo(f"  - {err}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
