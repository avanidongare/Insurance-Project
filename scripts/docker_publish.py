"""Build, tag and (optionally) push every insurance-platform image to Docker Hub.

    python scripts/docker_publish.py                                   # build only (namespace from .env / default)
    python scripts/docker_publish.py --namespace <dockerhub-user> --push
    python scripts/docker_publish.py --namespace <dockerhub-user> --tag 1.0.0 --push

Images: ``<namespace>/insurance-<service>:<tag>`` for the six services and the web UI (names come from
docker-compose.yml). Each image is also tagged with the short git commit so a deployment can be pinned exactly.
Log in first: ``docker login -u <dockerhub-user>`` (use a personal access token as the password).
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_NAMESPACE = "sureclaim"


def _run(cmd: list[str], env: dict[str, str] | None = None, capture: bool = False) -> str:
    print("$ " + " ".join(cmd), flush=True)
    result = subprocess.run(cmd, cwd=ROOT, env=env, check=True, text=True, capture_output=capture)
    return result.stdout if capture else ""


def _dotenv(name: str) -> str | None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return None
    for line in env_file.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == name and value.strip():
            return value.strip()
    return None


def _git_sha() -> str | None:
    try:
        return _run(["git", "rev-parse", "--short", "HEAD"], capture=True).strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--namespace", default=os.environ.get("DOCKERHUB_NAMESPACE") or _dotenv("DOCKERHUB_NAMESPACE"))
    parser.add_argument("--tag", default=os.environ.get("IMAGE_TAG") or _dotenv("IMAGE_TAG") or "latest")
    parser.add_argument("--push", action="store_true", help="push the images to Docker Hub after building")
    parser.add_argument("--no-build", action="store_true", help="tag and push images that are already built")
    args = parser.parse_args()

    namespace = args.namespace or DEFAULT_NAMESPACE
    if args.push and namespace == DEFAULT_NAMESPACE and not args.namespace:
        print("Pass --namespace <your Docker Hub username> (or set DOCKERHUB_NAMESPACE in .env) before pushing.")
        return 2
    env = os.environ | {"DOCKERHUB_NAMESPACE": namespace, "IMAGE_TAG": args.tag}

    if not args.no_build:
        _run(["docker", "compose", "build"], env)
    images = [
        line.strip()
        for line in _run(["docker", "compose", "config", "--images"], env, capture=True).splitlines()
        if line.strip().startswith(f"{namespace}/insurance-")
    ]
    sha = _git_sha()
    if sha and _run(["git", "status", "--porcelain"], capture=True).strip():
        sha += "-dirty"  # the image holds uncommitted changes: never pretend it is exactly HEAD
    for image in sorted(images):
        extra = [f"{image.rsplit(':', 1)[0]}:{sha}"] if sha else []
        for alias in extra:
            _run(["docker", "tag", image, alias])
        if args.push:
            for ref in [image, *extra]:
                _run(["docker", "push", ref])
    print(
        ("Pushed" if args.push else "Built")
        + f" {len(images)} images under {namespace}/ (tag {args.tag}"
        + (f", commit {sha}" if sha else "")
        + ")."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
