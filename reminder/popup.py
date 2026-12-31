import tkinter as tk
from datetime import datetime
from time import monotonic

from reminder.incidents import valid_input
from reminder.formatting import runs
from reminder.windows import high_contrast, work_area


class RichText(tk.Frame):
    """Use Tk's measured line heights so mixed-size runs wrap without clipping."""

    def __init__(self, parent, bg, fg):
        super().__init__(parent, bg=bg, height=1)
        self.text = tk.Text(self, wrap="word", relief="flat", bd=0, highlightthickness=0,
                            bg=bg, fg=fg, cursor="arrow", takefocus=False, padx=0, pady=0)
        self.text.place(relwidth=1, relheight=1)
        self.text.bind("<Configure>", self.resize)

    def resize(self, event=None):
        if self.text.winfo_width() > 1:
            pixels = self.text.count("1.0", "end", "update", "ypixels")
            if pixels and pixels != self.winfo_reqheight():
                self.configure(height=pixels)

    def render(self, value, family, size, scale, bold=False, fields=None):
        widget = self.text
        widget.configure(state="normal", font=(family, -max(1, round(size * scale))))
        widget.delete("1.0", "end")
        for index, (part, points, styles) in enumerate(runs(value, size, bold, fields)):
            tag = f"run{index}"
            font = (family, -max(1, round(points * scale)), " ".join(sorted(styles)))
            widget.tag_configure(tag, font=font, justify="center")
            widget.insert("end", part, tag)
        widget.configure(state="disabled")
        widget.yview_moveto(0)
        self.resize()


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
        if p.app and p.app.draggable:
            self.banner.bind("<Button-1>", self.start_drag)
            self.banner.bind("<B1-Motion>", self.move)
        self.stack = []
        self.checks = {}
        self.auto = False
        self.active = None
        self.deferred = False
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
        self.instruction = RichText(w, self.red, self.white)
        self.instruction.pack(side="bottom", fill="x")
        self.canvas = tk.Canvas(w, bg=self.red, highlightthickness=0)
        self.bar = tk.Scrollbar(w, command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scroll)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=self.red)
        self.content = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self.content, width=e.width))
        self.title = RichText(self.body, self.red, self.yellow)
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

    def start_drag(self, event):
        self.drag = (event.x_root - self.window.winfo_x(), event.y_root - self.window.winfo_y())

    def move(self, event):
        area = work_area()
        x = max(area.left - self.window.winfo_width() + 100, min(area.right - 100, event.x_root - self.drag[0]))
        y = max(area.top, min(area.bottom - 60, event.y_root - self.drag[1]))
        self.window.geometry(f"+{x}+{y}")
        self.geometry = (*self.geometry[:2], x, y)
        self.update_stack()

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
        for cx in (left - size, right + size):
            banner.create_polygon(cx-r, y+r, cx, y-r, cx+r, y+r, fill=color)
            banner.create_text(cx, y + r//4, text="!", fill=banner["bg"],
                               font=(self.profile.fontFamily, -max(8, int(r*1.4)), "bold"))

    def layout(self, width, height):
        p = self.profile
        scale = min(width / 768, height / 546)
        small = max(11, round(17 * scale))
        self.banner.configure(height=round(height * .17))
        step = self.queue.step
        font_scale = scale * 4 / 3
        self.title.render(step.title, p.fontFamily, p.titleFontSize, font_scale,
                          bold=True, fields=self.active.fields)
        self.title.pack_configure(padx=round(width * .045), pady=(0, round(height * .025)))
        self.shift_counts = self.active.fields.get("ShiftCounts", "")
        stamp = f"Time    : {self.active.when.astimezone():%Y-%m-%d %H:%M:%S}"
        self.timestamp.configure(font=("Consolas", -small, "bold"),
                                 text=stamp + ("    " + self.shift_counts if self.shift_counts else ""))
        self.timestamp.pack_configure(pady=(0, round(height * .023)))
        for (row, label), text in zip(self.rows, step.instructions):
            row.pack_configure(padx=round(width * .084))
            label.pack_configure(padx=round(width * .035), pady=round(height * .025))
            label.render(text, p.fontFamily, p.fontSize, font_scale, fields=self.active.fields)
        if step.requireWwid:
            self.instruction.pack_configure(padx=round(width * .07))
            self.instruction.render(step.wwidInstruction, p.fontFamily, 16, font_scale, bold=True)
        self.error.configure(wraplength=width * .9)
        self.bottom.pack_configure(pady=round(height * .02))
        for widget in (self.prompt, self.button, self.entry):
            widget.configure(font=(p.fontFamily, -small, "bold"))

    def add_row(self, key):
        row = tk.Frame(self.body, bg=self.panel, highlightthickness=1, highlightbackground=self.border)
        row.pack(fill="x", padx=12, pady=4)
        variable = tk.BooleanVar(row, len(self.queue.step.instructions) == 1)
        self.checks[key] = variable
        box = None
        if len(self.queue.step.instructions) > 1:
            box = tk.Checkbutton(row, variable=variable, bg=self.panel)
            box.pack(side="left")
        label = RichText(row, self.panel, self.white)
        self.rows.append((row, label))
        label.pack(fill="x", expand=True)
        if box:
            def update(*args):
                color = "#176237" if variable.get() and not self.contrast else self.panel
                for widget in (label, label.text, row, box):
                    widget.configure(bg=color)
                self.refresh()

            variable.trace_add("write", update)
            label.text.bind("<Button-1>", lambda e: box.invoke())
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
        if self.deferred:
            return
        self.window.deiconify()
        self.window.lift()
        (self.entry if self.queue.step.requireWwid else self.button).focus_force()

    def sync(self, defer=False):
        was_deferred = self.deferred
        self.deferred = defer
        if defer or (self.queue.current and self.queue.current.resolved):
            self.window.withdraw()
            for panel in self.stack:
                panel.withdraw()
            return False
        if self.auto and not self.queue.autofill and not self.active.saving:
            self.value.set("")
        if self.active is self.queue.current:
            if self.active and self.active.fields.get("ShiftCounts", "") != self.shift_counts:
                self.layout(*self.geometry[:2])
            self.update_stack()
            if was_deferred and self.active:
                self.raise_window()
            return False
        self.active = self.queue.current
        self.error.configure(text=self.active.warning if self.active else "")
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
        for index in range(len(step.instructions)):
            self.add_row(index)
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
