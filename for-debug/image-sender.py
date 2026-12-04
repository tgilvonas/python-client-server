
#!/usr/bin/env python3

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import urllib.request
import urllib.error
import urllib.parse
import threading
import queue
import json
import os


# ============================================================
# CONFIGURATION
# ============================================================

PORT = 5001

MAX_FILE_SIZE = 25 * 1024 * 1024

ALLOWED_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif",
    ".bmp", ".tif", ".tiff", ".webp",
)


# ============================================================
# CLIENT APPLICATION
# ============================================================

class ImageClient:

    def __init__(self, root):

        self.root = root

        self.root.title("Pine A64 Image Transfer Client")
        self.root.geometry("650x520")
        self.root.minsize(550, 420)

        self.selected_files = []
        self.messages = queue.Queue()

        self.uploading = False

        self.build_gui()

        self.root.after(100, self.process_messages)

    # ========================================================
    # GUI
    # ========================================================

    def build_gui(self):

        main = ttk.Frame(self.root, padding=15)
        main.pack(fill=tk.BOTH, expand=True)

        # ----------------------------------------------------
        # Server IP
        # ----------------------------------------------------

        ttk.Label(
            main,
            text="Pine A64 server IP address:"
        ).pack(anchor=tk.W)

        self.ip_text = tk.Text(
            main,
            height=2,
            width=35,
            wrap=tk.WORD
        )

        self.ip_text.pack(fill=tk.X, pady=(5, 12))

        self.ip_text.insert("1.0", "192.168.1.100")

        ttk.Label(
            main,
            text=f"Server port: {PORT}"
        ).pack(anchor=tk.W)

        ttk.Separator(
            main,
            orient=tk.HORIZONTAL
        ).pack(fill=tk.X, pady=12)

        # ----------------------------------------------------
        # File selection
        # ----------------------------------------------------

        ttk.Label(
            main,
            text="Selected images:"
        ).pack(anchor=tk.W)

        list_frame = ttk.Frame(main)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=5)

        self.file_list = tk.Listbox(
            list_frame,
            selectmode=tk.EXTENDED,
            height=10
        )

        scrollbar = ttk.Scrollbar(
            list_frame,
            orient=tk.VERTICAL,
            command=self.file_list.yview
        )

        self.file_list.configure(
            yscrollcommand=scrollbar.set
        )

        self.file_list.pack(
            side=tk.LEFT,
            fill=tk.BOTH,
            expand=True
        )

        scrollbar.pack(
            side=tk.RIGHT,
            fill=tk.Y
        )

        # ----------------------------------------------------
        # Buttons
        # ----------------------------------------------------

        button_frame = ttk.Frame(main)
        button_frame.pack(fill=tk.X, pady=10)

        self.select_button = ttk.Button(
            button_frame,
            text="Select images",
            command=self.select_images
        )

        self.select_button.pack(
            side=tk.LEFT,
            padx=(0, 5)
        )

        self.remove_button = ttk.Button(
            button_frame,
            text="Remove selected",
            command=self.remove_selected
        )

        self.remove_button.pack(
            side=tk.LEFT,
            padx=5
        )

        self.clear_button = ttk.Button(
            button_frame,
            text="Clear all",
            command=self.clear_files
        )

        self.clear_button.pack(
            side=tk.LEFT,
            padx=5
        )

        # ----------------------------------------------------
        # Upload button
        # ----------------------------------------------------

        self.upload_button = ttk.Button(
            main,
            text="UPLOAD IMAGES",
            command=self.start_upload
        )

        self.upload_button.pack(
            fill=tk.X,
            pady=(5, 10)
        )

        # ----------------------------------------------------
        # Status
        # ----------------------------------------------------

        ttk.Label(
            main,
            text="Transfer status:"
        ).pack(anchor=tk.W)

        self.status = tk.StringVar(
            value="Ready."
        )

        ttk.Label(
            main,
            textvariable=self.status,
            wraplength=600
        ).pack(anchor=tk.W, pady=5)

        self.progress = ttk.Progressbar(
            main,
            mode="indeterminate"
        )

        self.progress.pack(fill=tk.X, pady=5)

    # ========================================================
    # FILE SELECTION
    # ========================================================

    def select_images(self):

        filenames = filedialog.askopenfilenames(
            title="Select images to upload",
            filetypes=[
                (
                    "Supported images",
                    "*.jpg *.jpeg *.png *.gif "
                    "*.bmp *.tif *.tiff *.webp"
                ),
                ("All files", "*.*"),
            ]
        )

        if not filenames:
            return

        for filename in filenames:

            if filename not in self.selected_files:

                extension = os.path.splitext(filename)[1].lower()

                if extension not in ALLOWED_EXTENSIONS:
                    continue

                self.selected_files.append(filename)

        self.refresh_file_list()

    def refresh_file_list(self):

        self.file_list.delete(0, tk.END)

        for filename in self.selected_files:

            size = os.path.getsize(filename)

            size_mb = size / (1024 * 1024)

            self.file_list.insert(
                tk.END,
                f"{os.path.basename(filename)} "
                f"({size_mb:.2f} MB)"
            )

        self.status.set(
            f"{len(self.selected_files)} image(s) selected."
        )

    def remove_selected(self):

        indices = list(
            self.file_list.curselection()
        )

        for index in reversed(indices):
            del self.selected_files[index]

        self.refresh_file_list()

    def clear_files(self):

        self.selected_files.clear()
        self.refresh_file_list()

    # ========================================================
    # SERVER ADDRESS
    # ========================================================

    def get_server_url(self):

        ip = self.ip_text.get(
            "1.0",
            tk.END
        ).strip()

        if not ip:
            raise ValueError("Please enter the server IP address.")

        if any(char in ip for char in "/?#@\r\n"):
            raise ValueError("Invalid server address.")

        return f"http://{ip}:{PORT}"

    # ========================================================
    # START UPLOAD
    # ========================================================

    def start_upload(self):

        if self.uploading:
            return

        if not self.selected_files:
            messagebox.showwarning(
                "No images",
                "Please select at least one image."
            )
            return

        try:
            self.server_url = self.get_server_url()

        except ValueError as error:
            messagebox.showerror(
                "Invalid address",
                str(error)
            )
            return

        # Check file sizes before starting.
        for filename in self.selected_files:

            if os.path.getsize(filename) > MAX_FILE_SIZE:

                messagebox.showerror(
                    "File too large",
                    f"{os.path.basename(filename)} "
                    "exceeds the 25 MB limit."
                )
                return

        self.uploading = True

        self.upload_button.config(state=tk.DISABLED)
        self.select_button.config(state=tk.DISABLED)

        self.progress.start(10)

        files_to_upload = list(self.selected_files)

        thread = threading.Thread(
            target=self.upload_worker,
            args=(files_to_upload, self.server_url),
            daemon=True
        )

        thread.start()

    # ========================================================
    # BACKGROUND UPLOAD
    # ========================================================

    def upload_worker(self, files, server_url):

        successful = 0
        failed = 0

        total = len(files)

        for index, filename in enumerate(files, start=1):

            basename = os.path.basename(filename)

            self.messages.put((
                "status",
                f"Uploading {index}/{total}: {basename}"
            ))

            try:

                with open(filename, "rb") as file:
                    data = file.read()

                encoded_filename = urllib.parse.quote(
                    basename,
                    safe=""
                )

                url = (
                    f"{server_url}/upload/"
                    f"{encoded_filename}"
                )

                request = urllib.request.Request(
                    url,
                    data=data,
                    headers={
                        "Content-Type": "application/octet-stream",
                        "Content-Length": str(len(data)),
                    },
                    method="POST"
                )

                with urllib.request.urlopen(
                    request,
                    timeout=60
                ) as response:

                    result = json.loads(
                        response.read().decode("utf-8")
                    )

                if result.get("status") != "success":
                    raise RuntimeError("Server rejected the upload.")

                successful += 1

                self.messages.put((
                    "log",
                    f"Uploaded: {basename} -> "
                    f"{result.get('saved_filename')}"
                ))

            except urllib.error.HTTPError as error:

                try:
                    details = error.read().decode("utf-8")
                except Exception:
                    details = str(error)

                failed += 1

                self.messages.put((
                    "log",
                    f"FAILED: {basename}: {details}"
                ))

            except Exception as error:

                failed += 1

                self.messages.put((
                    "log",
                    f"FAILED: {basename}: {error}"
                ))

        self.messages.put((
            "finished",
            (successful, failed)
        ))

    # ========================================================
    # PROCESS THREAD MESSAGES
    # ========================================================

    def process_messages(self):

        try:

            while True:

                message_type, data = self.messages.get_nowait()

                if message_type == "status":

                    self.status.set(data)

                elif message_type == "log":

                    print(data)

                elif message_type == "finished":

                    successful, failed = data

                    self.uploading = False

                    self.progress.stop()

                    self.upload_button.config(
                        state=tk.NORMAL
                    )

                    self.select_button.config(
                        state=tk.NORMAL
                    )

                    self.status.set(
                        f"Finished. Successful: {successful}. "
                        f"Failed: {failed}."
                    )

                    if failed == 0:

                        messagebox.showinfo(
                            "Upload complete",
                            f"Successfully uploaded {successful} image(s)."
                        )

                    else:

                        messagebox.showwarning(
                            "Upload finished",
                            f"Successful: {successful}\n"
                            f"Failed: {failed}\n\n"
                            "See the terminal for error details."
                        )

        except queue.Empty:
            pass

        self.root.after(
            100,
            self.process_messages
        )


# ============================================================
# MAIN
# ============================================================

def main():

    root = tk.Tk()

    app = ImageClient(root)

    root.mainloop()


if __name__ == "__main__":
    main()
