"""Upload policy wording files to Azure Blob Storage for policy-service's WORDING_SOURCE=azure_blob (POL-BR-25).

Every file is parsed and validated with policy-service's own parser first, so an invalid wording never reaches the
container. policy-service picks the new files up on its next refresh (WORDING_REFRESH_SECONDS, default 300).

    pip install azure-storage-blob azure-identity
    # auth: AZURE_STORAGE_CONNECTION_STRING, or AZURE_STORAGE_ACCOUNT_URL + `az login` / managed identity
    #       (the identity needs "Storage Blob Data Contributor" on the container to upload)
    python scripts/upload_wordings.py                       # packaged wordings -> container "policy-wordings"
    python scripts/upload_wordings.py --dir my/wordings --container policy-wordings --prefix v2026/
    python scripts/upload_wordings.py --dry-run             # validate only
"""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "shared"), str(ROOT / "services" / "policy-service")]

from policy_service.infrastructure.wordings import WORDINGS_DIR, load_wordings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dir", type=Path, default=WORDINGS_DIR, help="folder with <TYPE>.md wording files")
    parser.add_argument("--container", default=os.environ.get("WORDING_BLOB_CONTAINER", "policy-wordings"))
    parser.add_argument("--prefix", default=os.environ.get("WORDING_BLOB_PREFIX", ""))
    parser.add_argument("--dry-run", action="store_true", help="validate the files, upload nothing")
    args = parser.parse_args()

    wordings = load_wordings(args.dir)  # raises on any invalid file or duplicate policy type
    files = sorted(args.dir.glob("*.md"))
    for policy_type, wording in sorted(wordings.items()):
        print(f"valid  {policy_type:<14} {wording.version:<16} {len(wording.clauses)} clauses")
    if args.dry_run:
        return 0

    from azure.core.exceptions import ResourceExistsError
    from azure.storage.blob import ContainerClient, ContentSettings

    conn = os.environ.get("AZURE_STORAGE_CONNECTION_STRING")
    url = os.environ.get("AZURE_STORAGE_ACCOUNT_URL")
    if conn:
        container = ContainerClient.from_connection_string(conn, args.container)
    elif url:
        from azure.identity import DefaultAzureCredential

        container = ContainerClient(url, args.container, credential=DefaultAzureCredential())
    else:
        print("Set AZURE_STORAGE_CONNECTION_STRING or AZURE_STORAGE_ACCOUNT_URL.", file=sys.stderr)
        return 2
    try:
        container.create_container()  # private by default (no public access)
        print(f"created container {args.container}")
    except ResourceExistsError:
        pass
    for path in files:
        name = f"{args.prefix}{path.name}"
        container.upload_blob(
            name,
            path.read_bytes(),
            overwrite=True,
            content_settings=ContentSettings(content_type="text/markdown; charset=utf-8"),
        )
        print(f"uploaded {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
