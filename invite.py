"""Issue a private invitation or revoke a gate's community access."""
import argparse
import os
from pathlib import Path
from urllib.error import HTTPError

from bridge import request_json
from install_bridge import COMMUNITY


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=COMMUNITY)
    parser.add_argument("--key-file", type=Path, help="read the community administrator key from a file")
    actions = parser.add_subparsers(dest="action", required=True)
    issue = actions.add_parser("issue")
    issue.add_argument("--address", type=int, nargs=6, required=True)
    revoke = actions.add_parser("revoke")
    revoke.add_argument("--gate", required=True)
    args = parser.parse_args()
    from urllib.parse import urlsplit
    parts = urlsplit(args.url)
    if parts.scheme != "https" or not parts.hostname or parts.username is not None or parts.query or parts.fragment:
        parser.error("Provide the direct HTTPS community API URL.")
    key = args.key_file.read_text().strip() if args.key_file else os.getenv("STARGATE_PAIRING_ADMIN_KEY")
    if not key:
        parser.error("Set the community administrator key via --key-file or STARGATE_PAIRING_ADMIN_KEY.")
    action = "invite" if args.action == "issue" else "revoke"
    data = {"address": args.address} if args.action == "issue" else {"gate": args.gate}
    try:
        result = request_json(f"{args.url}?pairing={action}", data, {"X-Stargate-Pairing-Admin": key})
    except HTTPError as error:
        parser.exit(1, f"Community rejected the request (HTTP {error.code}).\n")
    except (OSError, ValueError):
        parser.exit(1, "Could not contact the community portal.\n")
    if args.action == "issue":
        print(f"{args.url}#invite={result['invite']}")
    else:
        print("Community access revoked.")


if __name__ == "__main__":
    main()
