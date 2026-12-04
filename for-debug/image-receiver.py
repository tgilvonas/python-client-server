
#!/usr/bin/env python3

import json
import re
import uuid
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse


# ============================================================
# CONFIGURATION
# ============================================================

HOST = "0.0.0.0"
PORT = 5001

MAX_FILE_SIZE = 25 * 1024 * 1024  # 25 MB

UPLOAD_DIR = Path.home() / "received_images"

ALLOWED_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif",
    ".bmp", ".tif", ".tiff", ".webp",
}

# ============================================================
# IMAGE VALIDATION
# ============================================================

def detect_image_format(data):

    if data.startswith(b"\xff\xd8\xff"):
        return "jpeg"

    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"

    if data.startswith((b"GIF87a", b"GIF89a")):
        return "gif"

    if data.startswith(b"BM"):
        return "bmp"

    if data.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"

    if (
        len(data) >= 12
        and data[:4] == b"RIFF"
        and data[8:12] == b"WEBP"
    ):
        return "webp"

    return None


# ============================================================
# HTTP SERVER
# ============================================================

class ImageUploadHandler(BaseHTTPRequestHandler):

    def send_json(self, status_code, response):

        body = json.dumps(response).encode("utf-8")

        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()

        self.wfile.write(body)

    def do_GET(self):

        if self.path == "/":
            self.send_json(200, {
                "status": "online",
                "server": "Pine A64 Image Server",
                "upload_directory": str(UPLOAD_DIR),
                "max_file_size_mb": MAX_FILE_SIZE // (1024 * 1024),
            })
        else:
            self.send_json(404, {
                "error": "Not found"
            })

    def do_POST(self):

        parsed = urlparse(self.path)

        if not parsed.path.startswith("/upload/"):
            self.send_json(404, {
                "error": "Unknown endpoint"
            })
            return

        # Extract original filename.
        encoded_filename = parsed.path[len("/upload/"):]
        original_filename = unquote(encoded_filename)

        # Remove directory components.
        original_filename = Path(original_filename).name

        # Remove potentially problematic characters.
        original_filename = re.sub(
            r"[^a-zA-Z0-9._ -]",
            "_",
            original_filename
        )

        if not original_filename:
            self.send_json(400, {
                "error": "Invalid filename"
            })
            return

        extension = Path(original_filename).suffix.lower()

        if extension not in ALLOWED_EXTENSIONS:
            self.send_json(400, {
                "error": "Unsupported image extension"
            })
            return

        # Check Content-Length.
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            content_length = 0

        if content_length <= 0:
            self.send_json(400, {
                "error": "Empty upload"
            })
            return

        if content_length > MAX_FILE_SIZE:
            self.send_json(413, {
                "error": "File exceeds 25 MB limit"
            })
            return

        # Receive file.
        try:
            data = self.rfile.read(content_length)
        except OSError:
            self.send_json(400, {
                "error": "Could not receive file"
            })
            return

        if len(data) != content_length:
            self.send_json(400, {
                "error": "Incomplete upload"
            })
            return

        # Verify that the uploaded content is really an image.
        image_format = detect_image_format(data)

        if image_format is None:
            self.send_json(400, {
                "error": "Uploaded data is not a supported image"
            })
            return

        expected_formats = {
            ".jpg": "jpeg",
            ".jpeg": "jpeg",
            ".png": "png",
            ".gif": "gif",
            ".bmp": "bmp",
            ".tif": "tiff",
            ".tiff": "tiff",
            ".webp": "webp",
        }

        if expected_formats[extension] != image_format:
            self.send_json(400, {
                "error": "Image contents do not match filename extension"
            })
            return

        # Ensure destination directory exists.
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

        # Generate unique filename.
        stem = Path(original_filename).stem
        unique_name = f"{stem}_{uuid.uuid4().hex[:8]}{extension}"

        destination = UPLOAD_DIR / unique_name

        try:
            with destination.open("xb") as file:
                file.write(data)

        except OSError as error:
            self.send_json(500, {
                "error": f"Could not save image: {error}"
            })
            return

        print(
            f"Received: {original_filename} "
            f"-> {destination} "
            f"({len(data)} bytes)",
            flush=True
        )

        self.send_json(200, {
            "status": "success",
            "original_filename": original_filename,
            "saved_filename": unique_name,
            "saved_path": str(destination),
            "size": len(data),
        })

    def log_message(self, format_string, *args):
        print(
            f"[HTTP] {self.address_string()} - "
            + format_string % args,
            flush=True
        )


# ============================================================
# MAIN
# ============================================================

def main():

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    server = ThreadingHTTPServer(
        (HOST, PORT),
        ImageUploadHandler
    )

    print("========================================")
    print(" Pine A64 Image Upload Server")
    print("========================================")
    print(f"Listening on: {HOST}:{PORT}")
    print(f"Storage directory: {UPLOAD_DIR}")
    print(f"Maximum file size: {MAX_FILE_SIZE // (1024 * 1024)} MB")
    print("Waiting for uploads...")
    print("Press CTRL+C to stop.")
    print("========================================")

    try:
        server.serve_forever()

    except KeyboardInterrupt:
        print("\nStopping image server...")

    finally:
        server.server_close()
        print("Server stopped.")


if __name__ == "__main__":
    main()
