"""Live G2: ask one question through the running API and report what comes back.

Requires the API to be running (`uvicorn src.main:app --port 8001`) plus
Postgres, Qdrant, and Ollama.

    python scripts/g2_query.py --query "What was Reliance's revenue growth?"

Prints the answer, the structured `sources`, the wall-clock latency, and
whether the answer text mentions a page at all. Exit code is 0 when the API
answered, 1 on an HTTP/transport error — this is a diagnostic, not a gate.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _looks_like_uuid(value):
    try:
        uuid.UUID(value)
        return True
    except ValueError:
        return False


def _resolve_user(value):
    """Accept a UUID or a username and return the UUID string."""
    if _looks_like_uuid(value):
        return value

    from src.db.database import SessionLocal
    from src.db.models import User

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == value).first()
        if user is None:
            user = db.query(User).filter(User.email == value).first()
        if user is None:
            raise SystemExit(f"No user with username/email {value!r}")
        return str(user.id)
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--query",
        default="What was Reliance Industries' revenue growth in the latest annual report?",
    )
    parser.add_argument("--user", default="testuser", help="username, email, or UUID")
    parser.add_argument("--expertise", default="intermediate")
    parser.add_argument("--url", default="http://localhost:8001/chat/query")
    parser.add_argument("--timeout", type=float, default=900.0)
    args = parser.parse_args()

    user_id = _resolve_user(args.user)
    payload = json.dumps({
        "user_id": user_id,
        "query": args.query,
        "expertise_level": args.expertise,
    }).encode()

    request = urllib.request.Request(
        args.url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    print(f"user  : {user_id}")
    print(f"query : {args.query}")

    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=args.timeout) as response:
            body = json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode()[:2000]}")
        return 1
    except Exception as exc:
        # urllib wraps a socket timeout in URLError on connect but lets it
        # through as TimeoutError on read; accept either shape.
        if isinstance(exc, TimeoutError) or isinstance(
            getattr(exc, "reason", None), TimeoutError
        ):
            print(f"TIMEOUT: no response within {args.timeout:.0f}s.")
            print("This only closes the client connection — the server is")
            print("probably still generating. Watch the uvicorn log for the")
            print("request to finish, then run:")
            print("  python scripts/g2_diagnose.py")
            print("to time each stage and see whether the model or the agent")
            print("is the slow part.")
            return 1
        print(f"REQUEST FAILED: {type(exc).__name__}: {exc}")
        return 1

    elapsed = time.monotonic() - started
    text = body.get("response", "")
    sources = body.get("sources") or []

    print(f"latency: {elapsed:.1f}s")
    print(f"tokens : {body.get('tokens_used', 0)}")
    print(f"session: {body.get('session_id')}")
    print("-" * 60)
    print(text)
    print("-" * 60)
    print(f"sources: {len(sources)}")
    for source in sources:
        print("  ", json.dumps(source, default=str)[:300])

    mentions_page = any(
        marker in text.lower() for marker in ("page ", "p.", "pp.")
    )
    print(f"answer mentions a page: {mentions_page}")

    if not sources:
        print("NOTE: sources is empty. Either no retrieval tool ran this turn")
        print("      (the model answered from structured data), or the tool")
        print("      returned an error. Run scripts/g2_trace.py to see which.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
