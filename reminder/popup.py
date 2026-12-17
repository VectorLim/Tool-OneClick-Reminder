import tkinter as tk
from tkinter.font import Font
from datetime import datetime
from time import monotonic

from reminder.incidents import runs, valid_input
from reminder.windows import high_contrast, work_area


class Popup:
    def __init__(self, root, incidents, submit):
        self.root, self.queue, self.submit = root, incidents, submit
        self.profile = p = incidents.profile
        self.font = (p.fontFamily, round(p.fontSize))
        self.contrast = high_contrast()
        self.red, self.white = (("SystemWindow", "SystemWindowText") if self.contrast
                                else ("#861728", "white"))
        self.panel = self.red if self.contrast else "#751422"
        self.border = self.white if self.contrast else "#d7828c"
        self.yellow = self.white if self.contrast else "#ffeb3b"
        self.window = w = tk.Toplevel(root, bg=self.red)
        w.withdraw()
        w.title("OneClick Reminder")
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.protocol("WM_DELETE_WINDOW", self.raise_window)
        w.bind("<Alt-F4>", lambda e: "break")
        self.banner = tk.Canvas(w, bg=self.red, height=80, highlightthickness=0)
        self.banner.pack(fill="x")
        self.banner.bind("<Configure>", self.draw_banner)
        self.stack = []
        self.checks = {}
        self.auto = False
        self.active = None
        self.error = tk.Label(w, bg=self.red, fg=self.white, wraplength=600)
        self.error.pack(side="bottom", fill="x")
        bottom = self.bottom = tk.Frame(w, bg=self.red)
        bottom.pack(side="bottom", pady=6)
        self.prompt = tk.Label(bottom, text="Enter your WWID:", font=(*self.font, "bold"),
                               bg=self.red, fg=self.white)
        self.prompt.pack(side="left", padx=10)
        self.value = tk.StringVar(w)
        self.entry = tk.Entry(bottom, textvariable=self.value, width=15, font=self.font, justify="center",
                              validate="key", validatecommand=(w.register(valid_input), "%P"))
        self.entry.pack(side="left")
        self.entry.bind("<Return>", lambda e: self.confirm())
        self.button = tk.Button(bottom, text="Confirm", font=self.font, command=self.confirm,
                                width=11, relief="solid", bd=1, pady=6)
        self.button.pack(side="left", padx=14)
        self.value.trace_add("write", self.edited)
        self.instruction = tk.Label(w, bg=self.red, fg=self.white, text=p.wwidInstruction,
                                    font=self.font)
        self.instruction.pack(side="bottom", fill="x")
        self.canvas = tk.Canvas(w, bg=self.red, highlightthickness=0)
        self.bar = tk.Scrollbar(w, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=self.red)
        self.content = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.content, width=e.width))
        self.title = tk.Label(self.body, bg=self.red, fg=self.yellow, text=incidents.title,
                              font=(p.fontFamily, round(p.titleFontSize), "bold"))
        self.title.pack(fill="x")
        self.timestamp = tk.Label(self.body, bg=self.red, fg=self.white)
        self.timestamp.pack(fill="x")
        self.rows = []
        self.flash()

    def scroll(self, first, last):
        self.bar.set(first, last)
        if float(first) > 0 or float(last) < 1:
            if not self.bar.winfo_manager():
                self.bar.pack(side="right", fill="y", before=self.canvas)
        else:
            self.bar.pack_forget()

    def draw_banner(self, event=None):
        banner = self.banner
        banner.delete("all")
        x, y = banner.winfo_width() // 2, banner.winfo_height() // 2
        size = max(12, min(y * 3 // 4, x // 9))
        normal = banner["bg"] == self.red
        color = self.white if normal else self.red
        text = banner.create_text(x, y, text="ATTENTION", fill=color,
                                  font=(self.profile.fontFamily, -size, "bold"))
        left, _, right, _ = banner.bbox(text)
        r = int(size * .44)
        for cx, fill in ((left-size, color), (right+size, self.yellow if normal else color)):
            banner.create_polygon(cx-r, y+r, cx, y-r, cx+r, y+r, fill=fill)
            banner.create_text(cx, y + r//4, text="!", fill=banner["bg"],
                               font=(self.profile.fontFamily, -max(8, int(r*1.4)), "bold"))

    def layout(self, width, height):
        p = self.profile
        scale = min(width / 768, height / 546)
        body = max(12, round(min(30, p.fontSize * 1.98) * scale))
        small = max(11, round(17 * scale))
        self.banner.configure(height=round(height * .17))
        title = Font(family=p.fontFamily, size=-max(16, round(min(58, p.titleFontSize * 1.34) * scale)),
                     weight="bold")
        if title.measure(self.active.title) > width * .90:
            title.configure(size=-max(16, int(abs(title["size"]) * width * .90 / title.measure(self.active.title))))
        self.title_font = title
        self.title.configure(font=title, wraplength=width * .91)
        self.title.pack_configure(pady=(0, round(height * .025)))
        self.timestamp.configure(font=("Consolas", -small, "bold"),
                                 text=f"Time    : {self.active.when.astimezone():%Y-%m-%d %H:%M:%S}")
        self.timestamp.pack_configure(pady=(0, round(height * .023)))
        for row, label in self.rows:
            row.pack_configure(padx=round(width * .084))
            label.configure(font=(p.fontFamily, -body), padx=round(width * .035), pady=round(height * .025))
            for tag in label.tag_names():
                if tag != "sel":
                    label.tag_configure(tag, font=(p.fontFamily, -body, "" if tag == "plain" else tag),
                                        justify="center")
            label.event_generate("<Configure>", when="tail")
        self.instruction.configure(font=(p.fontFamily, -round(small * 1.23), "bold"), wraplength=width * .86)
        self.error.configure(wraplength=width * .9)
        self.bottom.pack_configure(pady=round(height * .02))
        for widget in (self.prompt, self.button, self.entry):
            widget.configure(font=(p.fontFamily, -small, "bold"))

    def add_row(self, task):
        key = task["id"]
        row = tk.Frame(self.body, bg=self.panel, highlightthickness=1, highlightbackground=self.border)
        row.pack(fill="x", padx=12, pady=4)
        variable = tk.BooleanVar(row, len(self.queue.step.tasks) == 1)
        self.checks[key] = variable
        box = None
        if len(self.queue.step.tasks) > 1:
            box = tk.Checkbutton(row, variable=variable, bg=self.panel)
            box.pack(side="left")
        label = tk.Text(row, font=self.font, wrap="word", height=1, width=1, relief="flat",
                        padx=10, pady=8, bg=self.panel, fg=self.white, cursor="arrow", takefocus=False)
        self.rows.append((row, label))
        label.pack(fill="x", expand=True)
        for text, styles in runs(task["instruction"]):
            style = " ".join(name for name, tags in
                             (("bold", {"b", "strong"}), ("italic", {"i", "em"}), ("underline", {"u"}))
                             if styles & tags)
            label.tag_configure(style or "plain", font=(*self.font, style))
            label.insert("end", text, style or "plain")
        label.configure(state="disabled")

        def resize(event):
            lines = label.count("1.0", "end", "displaylines")
            height = max(1, lines[0] if lines else 1)
            if height != int(label["height"]):
                label.configure(height=height)

        label.bind("<Configure>", resize)
        if box:
            def update(*args):
                color = "#176237" if variable.get() and not self.contrast else self.panel
                for widget in (label, row, box):
                    widget.configure(bg=color)
                self.refresh()

            variable.trace_add("write", update)
            label.bind("<Button-1>", lambda e: box.invoke())
            row.bind("<Button-1>", lambda e: box.invoke())

    def edited(self, *args):
        self.auto = False
        self.refresh()

    def checked(self):
        return {key for key, var in self.checks.items() if var.get()}

    def refresh(self):
        valid = self.queue.can_confirm(self.value.get(), self.checked())
        self.button.configure(state="normal" if valid else "disabled")
        if not self.contrast:
            self.button.configure(bg="#346cb0" if valid else "#76303a",
                                  fg="white", disabledforeground="#e7c9cf")
        self.entry.configure(state="disabled" if self.active and self.active.saving else "normal")

    def confirm(self):
        if self.queue.can_confirm(self.value.get(), self.checked()):
            self.submit(self.value.get(), self.checked())
            self.refresh()

    def flash(self):
        if self.active and not self.contrast:
            self.banner.configure(bg=self.white if self.banner["bg"] == self.red else self.red)
            self.draw_banner()
        self.root.after(800, self.flash)

    def raise_window(self):
        self.window.deiconify()
        self.window.lift()
        (self.entry if self.queue.step.requireWwid else self.button).focus_force()

    def sync(self):
        if self.queue.current and self.queue.current.resolved:
            self.window.withdraw()
            for panel in self.stack:
                panel.withdraw()
            return False
        if self.auto and not self.queue.autofill and not self.active.saving:
            self.value.set("")
        if self.active is self.queue.current:
            self.update_stack()
            return False
        self.active = self.queue.current
        self.error.configure(text="")
        if not self.active:
            self.auto = False
            self.window.withdraw()
            self.update_stack()
            return False
        step = self.queue.step
        for row, _ in self.rows:
            row.destroy()
        self.rows.clear()
        self.checks.clear()
        for task in step.tasks:
            self.add_row(task)
        self.title.configure(text=self.active.title)
        self.button.configure(text=step.confirmText, width=max(11, len(step.confirmText)))
        self.instruction.configure(text=step.wwidInstruction)
        if step.requireWwid:
            self.prompt.pack(side="left", padx=10, before=self.button)
            self.entry.pack(side="left", before=self.button)
            self.instruction.pack(side="bottom", fill="x", before=self.canvas)
        else:
            self.prompt.pack_forget()
            self.entry.pack_forget()
            self.instruction.pack_forget()
        self.value.set(self.queue.autofill if step.requireWwid else "")
        self.auto = bool(self.value.get())
        self.refresh()
        area = work_area()
        width, height = area.right - area.left, area.bottom - area.top
        self.geometry = (width * 3 // 4, height * 3 // 4, area.left + width // 8, area.top + height // 8)
        self.window.geometry("{}x{}+{}+{}".format(*self.geometry))
        self.layout(*self.geometry[:2])
        self.canvas.yview_moveto(0)
        self.update_stack()
        self.raise_window()
        self.active.started = monotonic()
        self.active.shown = datetime.now().astimezone()
        return True

    def update_stack(self):
        # Only the front checklist is interactive. Limit overlapping decorations.
        count = min(4, max(0, len(self.queue.pending) - 1))
        while len(self.stack) > count:
            self.stack.pop().destroy()
        while len(self.stack) < count:
            panel = tk.Toplevel(self.root, bg=self.red, relief="raised", borderwidth=3)
            panel.overrideredirect(True)
            panel.attributes("-topmost", True)
            self.stack.append(panel)
            panel.lower(self.window)
        if self.stack:
            width, height, x, y = self.geometry
            for i, panel in enumerate(self.stack, 1):
                panel.deiconify()
                panel.geometry(f"{width}x{height}+{x + 10*i}+{y + 10*i}")
