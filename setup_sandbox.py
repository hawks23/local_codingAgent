"""Install the official Codex Linux sandbox and Bubblewrap for x86-64 Ubuntu."""

import hashlib
import shutil
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

BIN = Path(__file__).resolve().parent / ".sandbox-bin"
RELEASE = "https://github.com/openai/codex/releases/download/rust-v0.180.0"

# SHA-256 digests published for the two release archives.
ARCHIVES = {
    "codex": "5e71d014a798f154f0bf569f7b3b580b6506ddc3981fadbe8c7947c9bb8ea008",
    "bwrap": "505798bc98cc19272b7b6cac10d298d16ca21f642514cb6fbfbdfd0f18b9e5a8",
}


def install(name: str, expected_digest: str) -> None:
    """Verify the archive before installing just its named executable."""
    binary = f"{name}-x86_64-unknown-linux-musl"
    # Codex selects its Linux sandbox entry point by executable name.
    target = "codex-linux-sandbox" if name == "codex" else "bwrap"
    with TemporaryDirectory(dir=BIN) as directory:
        archive = Path(directory) / "download.tar.gz"
        with urlopen(f"{RELEASE}/{binary}.tar.gz") as response, archive.open("wb") as file:
            shutil.copyfileobj(response, file)

        with archive.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != expected_digest:
                raise ValueError(f"Checksum mismatch for {binary}")

        executable = Path(directory) / target
        with tarfile.open(archive) as package, executable.open("wb") as file:
            shutil.copyfileobj(package.extractfile(binary), file)
        executable.chmod(0o755)
        executable.replace(BIN / target)
        print(f"Installed {target}")


if __name__ == "__main__":
    BIN.mkdir(exist_ok=True)
    for name, digest in ARCHIVES.items():
        install(name, digest)
