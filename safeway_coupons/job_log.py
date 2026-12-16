import os
from datetime import datetime, timezone
from uuid import UUID, uuid4


def _run_id() -> str:
    try:
        return str(UUID(os.environ.get("SAFEWAY_RUN_ID", "")))
    except ValueError:
        return str(uuid4())


RUN_ID = _run_id()


def job_event(event: str, **fields: object) -> None:
    """Log fixed event names and caller-supplied nonsecret scalars only."""
    stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    extra = " ".join(f"{key}={value}" for key, value in fields.items())
    print(
        f"{stamp} run_id={RUN_ID} event={event} {extra}".rstrip(), flush=True
    )
