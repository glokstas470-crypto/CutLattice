"""Native front end to the same local planner as the CLI."""

from pathlib import Path
from queue import Queue, Empty
import threading
import webbrowser
from .core import Invalid
from .app import analyze, deliver


def gui():
    try:
        import tkinter as tk
        from tkinter import ttk, filedialog, messagebox

        root = tk.Tk()
    except Exception as e:
        raise Invalid(
            "GTK/Tk display unavailable; use the CLI or a graphical desktop with Tk"
        ) from e
    root.title("CutLattice")
    root.geometry("640x325")
    panel = ttk.Frame(root, padding=16)
    panel.pack(fill="both", expand=True)
    path = tk.StringVar()
    out = tk.StringVar()
    render = tk.BooleanVar()
    timeline = tk.BooleanVar()
    status = tk.StringVar(value="Choose a project.json; results stay on this computer.")
    q = Queue()

    def select():
        p = filedialog.askopenfilename(filetypes=[("CutLattice project", "*.json")])
        if p:
            path.set(p)
            out.set(str(Path(p).parent / "review-1"))

    def go():
        m = Path(path.get())
        dest = Path(out.get())
        flag = render.get()
        export = timeline.get()
        go_btn.configure(state="disabled")
        status.set("Inspecting local files…")

        def worker():
            try:
                a = analyze(m)
                deliver(
                    a, dest, flag, otio_project=m.resolve().parent if export else None
                )
                q.put((a[0], dest))
            except Exception as e:
                q.put((None, str(e)))

        threading.Thread(target=worker, daemon=True).start()
        root.after(150, poll)

    def poll():
        try:
            r, v = q.get_nowait()
        except Empty:
            root.after(150, poll)
            return
        go_btn.configure(state="normal")
        if r is None:
            status.set("Not completed")
            messagebox.showerror("CutLattice", v)
            return
        status.set(
            f"{r['frames']}/{r['target_frames']} frames, "
            + ("exact" if r["exact"] else "nearest fit")
        )
        webbrowser.open((v / "review.html").resolve().as_uri())

    ttk.Label(
        panel,
        text="CutLattice  /  Frame-budgeted planner",
        font=("TkDefaultFont", 16, "bold"),
    ).pack(anchor="w")
    ttk.Button(panel, text="Choose project…", command=select).pack(anchor="w", pady=5)
    ttk.Entry(panel, textvariable=path).pack(fill="x")
    ttk.Label(panel, text="New output folder:").pack(anchor="w")
    ttk.Entry(panel, textvariable=out).pack(fill="x")
    ttk.Checkbutton(
        panel, text="Render silent proxy (exact fits only)", variable=render
    ).pack(anchor="w")
    ttk.Checkbutton(
        panel,
        text="Export editable OTIO (exact picture edit; requires timeline extra)",
        variable=timeline,
    ).pack(anchor="w")
    go_btn = ttk.Button(panel, text="Plan and review", command=go)
    go_btn.pack(anchor="w")
    ttk.Label(panel, textvariable=status).pack(anchor="w", pady=5)
    root.mainloop()
