import argparse
import os
import sys
import zipfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
OUTPUT_ZIP = BASE_DIR / "cybershorts-vps-deploy.zip"

EXCLUDE_DIRS = {
    ".git",
    ".agents",
    "__pycache__",
    ".pytest_cache",
    ".idea",
    ".vscode",
    "venv",
    ".venv",
    "scratch",
    "logs",
    "node_modules",
}

EXCLUDE_EXTS = {
    ".pyc",
    ".pyo",
    ".pyd",
    ".log",
    ".zip",
    ".tar",
    ".gz",
    ".pem",
    ".key",
    ".cert",
    ".p12",
}

EXCLUDE_FILES = {
    ".env",
    "client_secrets.json",
    "token.json",
    "google_sheets_creds.json",
    "youtube_cookies.txt",
}

EXCLUDE_STORAGE_SUBDIRS = {
    "videos",
    "audio",
    "subtitles",
    "cache",
    "thumbnails",
}


def build_package(include_secrets: bool = False):
    """Builds clean deployment ZIP excluding runtime caches, scratch, media, and (by default) credentials."""
    print(f"[*] Building deployment archive: {OUTPUT_ZIP.name}...")

    file_count = 0
    total_uncompressed_bytes = 0

    with zipfile.ZipFile(OUTPUT_ZIP, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zipf:
        for root, dirs, files in os.walk(BASE_DIR):
            dirs[:] = sorted(d for d in dirs if d not in EXCLUDE_DIRS)

            rel_root = Path(root).relative_to(BASE_DIR)

            # Skip storage media folders
            if len(rel_root.parts) >= 2 and rel_root.parts[0] == "storage" and rel_root.parts[1] in EXCLUDE_STORAGE_SUBDIRS:
                continue

            for file in sorted(files):
                file_path = Path(root) / file
                rel_file = file_path.relative_to(BASE_DIR)

                if file_path == OUTPUT_ZIP:
                    continue

                if not include_secrets and (file in EXCLUDE_FILES or "cookies" in file.lower()):
                    continue

                if file_path.suffix.lower() in EXCLUDE_EXTS:
                    continue

                # Skip any large generated video/audio/db files
                if file_path.suffix.lower() in [".mp4", ".mp3", ".wav", ".db", ".sqlite", ".sqlite3", ".ass", ".srt"]:
                    continue

                # Ensure Linux shell scripts always ship with Unix LF line endings and +x mode
                if file_path.suffix.lower() == ".sh":
                    raw_bytes = file_path.read_bytes().replace(b"\r\n", b"\n")
                    zi = zipfile.ZipInfo(rel_file.as_posix())
                    zi.compress_type = zipfile.ZIP_DEFLATED
                    zi.external_attr = (0o100755 & 0xFFFF) << 16
                    zipf.writestr(zi, raw_bytes)
                else:
                    zipf.write(file_path, arcname=rel_file.as_posix())
                file_count += 1
                total_uncompressed_bytes += file_path.stat().st_size

    zip_size_mb = OUTPUT_ZIP.stat().st_size / (1024 * 1024)
    raw_size_mb = total_uncompressed_bytes / (1024 * 1024)

    print(f"[+] Archive created successfully!")
    print(f"    • Files included: {file_count}")
    print(f"    • Uncompressed size: {raw_size_mb:.2f} MB")
    print(f"    • Compressed zip size: {zip_size_mb:.2f} MB")
    print(f"    • Target: {OUTPUT_ZIP.resolve()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build CyberShorts VPS deployment archive.")
    parser.add_argument("--include-secrets", action="store_true", help="Include local .env and OAuth tokens in the archive.")
    args = parser.parse_args()
    build_package(include_secrets=args.include_secrets)

