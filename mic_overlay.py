"""Tiny always-on-top floating mic badge while Freefall Voice is running."""

import os
import sys
import tkinter as tk


def main() -> None:
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-alpha", 0.90)
    root.configure(bg="#151922")

    label = tk.Label(
        root,
        text="  🎤  Freefall Listening  ",
        bg="#151922",
        fg="#ff8e5a",
        font=("Segoe UI", 10, "bold"),
        padx=8,
        pady=5,
    )
    label.pack()

    root.update_idletasks()
    w = root.winfo_reqwidth()
    sw = root.winfo_screenwidth()
    root.geometry(f"+{sw - w - 18}+14")

    # Auto-exit when .mic_active is removed by Freefall-Voice.bat, or on right-click.
    lock_path = sys.argv[1] if len(sys.argv) > 1 else ""

    def check_lock() -> None:
        if lock_path and not os.path.exists(lock_path):
            root.destroy()
            return
        root.after(1000, check_lock)

    label.bind("<Button-3>", lambda _e: root.destroy())
    if lock_path:
        root.after(1000, check_lock)
    root.mainloop()


if __name__ == "__main__":
    main()
