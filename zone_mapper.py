"""
Ground Vehicle Zone Mapper
--------------------------
A standalone Tkinter application for mapping and color-coding airport ground
vehicle access zones on a road tile grid.

Modules (all in this file for single-file distribution):
  - constants   : colours, vehicle types, tile types
  - TileGrid     : canvas-based road grid with paint logic
  - VehiclePalette: vehicle selector side-panel
  - Legend       : eligibility legend panel
  - Toolbar      : top control bar (Clear, Reset, Export)
  - App          : root Tk window wiring everything together
"""

import json
import tkinter as tk
from tkinter import messagebox, filedialog

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

GRID_ROWS = 20
GRID_COLS = 28
TILE_SIZE = 24          # pixels per tile — keeps full grid at 672×480 px

# Tile categories
TILE_GRASS    = "grass"
TILE_ROAD     = "road"
TILE_STAND    = "stand"
TILE_BAGGAGE  = "baggage"
TILE_PERIMETER = "perimeter"

TILE_TYPES = [TILE_GRASS, TILE_ROAD, TILE_STAND, TILE_BAGGAGE, TILE_PERIMETER]

TILE_BASE_COLORS = {
    TILE_GRASS:     "#4a7c59",
    TILE_ROAD:      "#b0b0b0",
    TILE_STAND:     "#c8a84b",
    TILE_BAGGAGE:   "#7aa8d4",
    TILE_PERIMETER: "#d4a07a",
}

TILE_LABELS = {
    TILE_GRASS:     "Grass / Inert",
    TILE_ROAD:      "Taxiway / Road",
    TILE_STAND:     "Aircraft Stand",
    TILE_BAGGAGE:   "Baggage Service Path",
    TILE_PERIMETER: "Perimeter Road",
}

# Vehicle types
VEHICLES = {
    "baggage_tug":   {"label": "Baggage Tug",          "color": "#e07b39", "short": "BT"},
    "fuel_tanker":   {"label": "Fuel Tanker",           "color": "#c94040", "short": "FT"},
    "catering_hl":   {"label": "Catering High-Loader",  "color": "#7b52ab", "short": "CL"},
    "pushback":      {"label": "Pushback Tractor",      "color": "#2e86ab", "short": "PB"},
}

# When a tile is zoned for a vehicle type its overlay colour is derived from
# the vehicle colour at 55 % opacity blended onto the tile base colour.
# We pre-compute nothing — we use stipple patterns instead (no PIL needed).

ZONE_STIPPLE = "gray50"   # tk stipple for the overlay rectangle

# Default zone layout: maps tile_type -> set of vehicle keys allowed
DEFAULT_ELIGIBILITY = {
    TILE_GRASS:     set(),
    TILE_ROAD:      {"baggage_tug", "fuel_tanker", "catering_hl", "pushback"},
    TILE_STAND:     {"baggage_tug", "catering_hl", "pushback"},
    TILE_BAGGAGE:   {"baggage_tug"},
    TILE_PERIMETER: {"baggage_tug", "fuel_tanker", "pushback"},
}

# Unauthorised access highlight
UNAUTH_COLOR  = "#ff3333"
UNAUTH_STIPPLE = "gray25"

# ---------------------------------------------------------------------------
# Pre-built airport-like tile layout  (row, col) -> tile_type
# ---------------------------------------------------------------------------

def _build_default_layout():
    """Return a dict (row, col) -> tile_type representing a simple airport."""
    layout = {}
    for r in range(GRID_ROWS):
        for c in range(GRID_COLS):
            layout[(r, c)] = TILE_GRASS

    # Perimeter road — outer ring (rows 0,19 and cols 0,27)
    for c in range(GRID_COLS):
        layout[(0, c)] = TILE_PERIMETER
        layout[(GRID_ROWS - 1, c)] = TILE_PERIMETER
    for r in range(GRID_ROWS):
        layout[(r, 0)] = TILE_PERIMETER
        layout[(r, GRID_COLS - 1)] = TILE_PERIMETER

    # Main taxiway / road — horizontal spine row 10
    for c in range(1, GRID_COLS - 1):
        layout[(10, c)] = TILE_ROAD

    # Vertical taxiway connectors
    for r in range(1, 10):
        layout[(r, 7)]  = TILE_ROAD
        layout[(r, 14)] = TILE_ROAD
        layout[(r, 21)] = TILE_ROAD
    for r in range(11, GRID_ROWS - 1):
        layout[(r, 7)]  = TILE_ROAD
        layout[(r, 14)] = TILE_ROAD
        layout[(r, 21)] = TILE_ROAD

    # Aircraft stands — top half, above main taxiway
    stand_cols = [3, 4, 5, 9, 10, 11, 16, 17, 18, 23, 24, 25]
    for c in stand_cols:
        for r in [2, 3]:
            layout[(r, c)] = TILE_STAND

    # Aircraft stands — bottom half, below main taxiway
    for c in stand_cols:
        for r in [16, 17]:
            layout[(r, c)] = TILE_STAND

    # Baggage service paths — horizontal corridors adjacent to stand rows
    for c in range(1, GRID_COLS - 1):
        if layout[(4, c)] not in (TILE_STAND, TILE_ROAD, TILE_PERIMETER):
            layout[(4, c)] = TILE_BAGGAGE
        if layout[(15, c)] not in (TILE_STAND, TILE_ROAD, TILE_PERIMETER):
            layout[(15, c)] = TILE_BAGGAGE

    return layout


# ---------------------------------------------------------------------------
# TileGrid — the main drawing canvas
# ---------------------------------------------------------------------------

class TileGrid(tk.Canvas):
    """Canvas widget that renders the airport road grid and handles painting."""

    def __init__(self, master, layout, **kwargs):
        # Pop all non-Tk kwargs before forwarding remainder to tk.Canvas
        paint_mode_var       = kwargs.pop("paint_mode",         None)
        selected_tile_var    = kwargs.pop("selected_tile_type", None)
        selected_vehicle_var = kwargs.pop("selected_vehicle",   None)
        show_unauth_var      = kwargs.pop("show_unauth",        None)
        # Also pop width/height so caller can override without duplication
        width  = kwargs.pop("width",  GRID_COLS * TILE_SIZE)
        height = kwargs.pop("height", GRID_ROWS * TILE_SIZE)

        super().__init__(master, width=width, height=height,
                         bg="#2d2d2d", highlightthickness=0, **kwargs)

        # State — use injected vars if provided, else create fresh ones
        self.layout              = dict(layout)
        self.zone_map            = {}
        self.paint_mode          = paint_mode_var      or tk.StringVar(value="tile")
        self.selected_tile_type  = selected_tile_var   or tk.StringVar(value=TILE_ROAD)
        self.selected_vehicle    = selected_vehicle_var or tk.StringVar(value="baggage_tug")
        self.show_unauth         = show_unauth_var     or tk.BooleanVar(value=True)

        # Canvas item IDs — one rectangle + one overlay per cell
        self._base_ids    = {}   # (r,c) -> base rect id
        self._overlay_ids = {}   # (r,c) -> overlay rect id
        self._text_ids    = {}   # (r,c) -> text id

        self._draw_all()
        self.bind("<Button-1>",        self._on_click)
        self.bind("<B1-Motion>",       self._on_drag)

    # ------------------------------------------------------------------
    # Drawing helpers
    # ------------------------------------------------------------------

    def _cell_bbox(self, r, c):
        x1 = c * TILE_SIZE
        y1 = r * TILE_SIZE
        return x1, y1, x1 + TILE_SIZE, y1 + TILE_SIZE

    def _draw_all(self):
        self.delete("all")
        self._base_ids.clear()
        self._overlay_ids.clear()
        self._text_ids.clear()
        for r in range(GRID_ROWS):
            for c in range(GRID_COLS):
                self._draw_cell(r, c)

    def _draw_cell(self, r, c):
        # Remove old items for this cell
        for store in (self._base_ids, self._overlay_ids, self._text_ids):
            old = store.pop((r, c), None)
            if old:
                self.delete(old)

        tile_type = self.layout.get((r, c), TILE_GRASS)
        vehicle   = self.zone_map.get((r, c))
        x1, y1, x2, y2 = self._cell_bbox(r, c)

        # Base tile
        base_color = TILE_BASE_COLORS[tile_type]
        bid = self.create_rectangle(x1, y1, x2, y2,
                                    fill=base_color,
                                    outline="#1a1a1a", width=1)
        self._base_ids[(r, c)] = bid

        # Zone overlay
        if vehicle:
            v_color  = VEHICLES[vehicle]["color"]
            allowed  = DEFAULT_ELIGIBILITY.get(tile_type, set())
            if vehicle in allowed:
                fill    = v_color
                stipple = ZONE_STIPPLE
            else:
                # Unauthorised — red hatching if flag is on
                fill    = UNAUTH_COLOR if self.show_unauth.get() else v_color
                stipple = UNAUTH_STIPPLE if self.show_unauth.get() else ZONE_STIPPLE
            oid = self.create_rectangle(x1 + 2, y1 + 2, x2 - 2, y2 - 2,
                                        fill=fill, stipple=stipple,
                                        outline="")
            self._overlay_ids[(r, c)] = oid

            # Short label
            short = VEHICLES[vehicle]["short"]
            tid = self.create_text((x1 + x2) // 2, (y1 + y2) // 2,
                                   text=short, fill="white",
                                   font=("Helvetica", 8, "bold"))
            self._text_ids[(r, c)] = tid

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _coords_to_cell(self, event):
        c = event.x // TILE_SIZE
        r = event.y // TILE_SIZE
        if 0 <= r < GRID_ROWS and 0 <= c < GRID_COLS:
            return r, c
        return None, None

    def _on_click(self, event):
        r, c = self._coords_to_cell(event)
        if r is None:
            return
        self._paint(r, c)

    def _on_drag(self, event):
        r, c = self._coords_to_cell(event)
        if r is None:
            return
        self._paint(r, c)

    def _paint(self, r, c):
        mode = self.paint_mode.get()
        if mode == "tile":
            self.layout[(r, c)] = self.selected_tile_type.get()
            self._draw_cell(r, c)
        elif mode == "zone":
            self.zone_map[(r, c)] = self.selected_vehicle.get()
            self._draw_cell(r, c)
        elif mode == "erase_zone":
            self.zone_map.pop((r, c), None)
            self._draw_cell(r, c)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def clear_map(self):
        """Reset layout to default and wipe all zones."""
        self.layout   = _build_default_layout()
        self.zone_map = {}
        self._draw_all()

    def reset_zones(self):
        """Wipe zone assignments only; keep tile layout."""
        self.zone_map = {}
        self._draw_all()

    def refresh(self):
        """Redraw after external state change (e.g., toggle unauth flag)."""
        self._draw_all()

    def export_data(self):
        """Return a JSON-serialisable dict of the current map state."""
        layout_ser = {f"{r},{c}": t for (r, c), t in self.layout.items()}
        zones_ser  = {f"{r},{c}": v for (r, c), v in self.zone_map.items()}
        return {"layout": layout_ser, "zones": zones_ser,
                "grid": {"rows": GRID_ROWS, "cols": GRID_COLS, "tile_size": TILE_SIZE}}


# ---------------------------------------------------------------------------
# VehiclePalette
# ---------------------------------------------------------------------------

class VehiclePalette(tk.Frame):
    """Left side-panel showing vehicle type buttons."""

    def __init__(self, master, paint_mode_var, selected_vehicle_var, **kwargs):
        super().__init__(master, bg="#1e1e2e", **kwargs)
        self.paint_mode      = paint_mode_var
        self.selected_vehicle = selected_vehicle_var

        tk.Label(self, text="VEHICLES", bg="#1e1e2e", fg="#888",
                 font=("Helvetica", 9, "bold")).pack(pady=(14, 4))

        self._buttons = {}
        for key, info in VEHICLES.items():
            btn = tk.Button(
                self, text=info["label"],
                bg=info["color"], fg="white", activebackground=info["color"],
                activeforeground="white",
                font=("Helvetica", 10, "bold"),
                relief="flat", cursor="hand2",
                command=lambda k=key: self._select(k),
                width=18, pady=6
            )
            btn.pack(pady=4, padx=10)
            self._buttons[key] = btn

        tk.Frame(self, bg="#333", height=1).pack(fill="x", padx=10, pady=10)

        # Erase zone button
        self._erase_btn = tk.Button(
            self, text="✕  Erase Zone",
            bg="#444", fg="#ccc", activebackground="#555",
            font=("Helvetica", 10), relief="flat", cursor="hand2",
            command=self._erase_mode,
            width=18, pady=6
        )
        self._erase_btn.pack(pady=4, padx=10)

        self._select(self.selected_vehicle.get())

    def _select(self, key):
        self.selected_vehicle.set(key)
        self.paint_mode.set("zone")
        for k, btn in self._buttons.items():
            relief = "sunken" if k == key else "flat"
            bd     = 3 if k == key else 0
            btn.config(relief=relief, bd=bd)
        self._erase_btn.config(relief="flat", bd=0)

    def _erase_mode(self):
        self.paint_mode.set("erase_zone")
        for btn in self._buttons.values():
            btn.config(relief="flat", bd=0)
        self._erase_btn.config(relief="sunken", bd=3)


# ---------------------------------------------------------------------------
# TilePalette
# ---------------------------------------------------------------------------

class TilePalette(tk.Frame):
    """Right side-panel for painting tile types."""

    def __init__(self, master, paint_mode_var, selected_tile_var, **kwargs):
        super().__init__(master, bg="#1e1e2e", **kwargs)
        self.paint_mode      = paint_mode_var
        self.selected_tile   = selected_tile_var

        tk.Label(self, text="TILE TYPE", bg="#1e1e2e", fg="#888",
                 font=("Helvetica", 9, "bold")).pack(pady=(14, 4))

        self._buttons = {}
        for tt in TILE_TYPES:
            color = TILE_BASE_COLORS[tt]
            label = TILE_LABELS[tt]
            btn = tk.Button(
                self, text=label,
                bg=color, fg="white", activebackground=color,
                activeforeground="white",
                font=("Helvetica", 10), relief="flat", cursor="hand2",
                command=lambda t=tt: self._select(t),
                width=20, pady=5
            )
            btn.pack(pady=4, padx=10)
            self._buttons[tt] = btn

        self._select(self.selected_tile.get())

    def _select(self, tile_type):
        self.selected_tile.set(tile_type)
        self.paint_mode.set("tile")
        for t, btn in self._buttons.items():
            relief = "sunken" if t == tile_type else "flat"
            bd     = 3 if t == tile_type else 0
            btn.config(relief=relief, bd=bd)


# ---------------------------------------------------------------------------
# Legend
# ---------------------------------------------------------------------------

class Legend(tk.Frame):
    """Bottom legend panel showing vehicle colours and authorisation key."""

    def __init__(self, master, show_unauth_var, refresh_callback, **kwargs):
        super().__init__(master, bg="#16161e", **kwargs)
        self.show_unauth     = show_unauth_var
        self.refresh_cb      = refresh_callback

        inner = tk.Frame(self, bg="#16161e")
        inner.pack(side="left", padx=16, pady=8)

        tk.Label(inner, text="ZONE LEGEND", bg="#16161e", fg="#888",
                 font=("Helvetica", 9, "bold")).pack(side="left", padx=(0, 16))

        for key, info in VEHICLES.items():
            swatch = tk.Frame(inner, bg=info["color"], width=14, height=14)
            swatch.pack(side="left", padx=(0, 4))
            swatch.pack_propagate(False)
            tk.Label(inner, text=info["label"], bg="#16161e", fg="#cccccc",
                     font=("Helvetica", 10)).pack(side="left", padx=(0, 14))

        # Tile type swatches
        sep = tk.Frame(self, bg="#333", width=1)
        sep.pack(side="left", fill="y", pady=6)

        tile_fr = tk.Frame(self, bg="#16161e")
        tile_fr.pack(side="left", padx=16, pady=8)

        tk.Label(tile_fr, text="TILE TYPES", bg="#16161e", fg="#888",
                 font=("Helvetica", 9, "bold")).pack(side="left", padx=(0, 16))

        for tt in TILE_TYPES:
            sw = tk.Frame(tile_fr, bg=TILE_BASE_COLORS[tt], width=14, height=14)
            sw.pack(side="left", padx=(0, 4))
            sw.pack_propagate(False)
            tk.Label(tile_fr, text=TILE_LABELS[tt], bg="#16161e", fg="#cccccc",
                     font=("Helvetica", 10)).pack(side="left", padx=(0, 14))

        # Unauthorised flag toggle
        right = tk.Frame(self, bg="#16161e")
        right.pack(side="right", padx=16)

        unauth_sw = tk.Frame(right, bg=UNAUTH_COLOR, width=14, height=14)
        unauth_sw.pack(side="left", padx=(0, 6))
        unauth_sw.pack_propagate(False)

        tk.Checkbutton(
            right, text="Highlight Unauthorised Access",
            variable=self.show_unauth, bg="#16161e", fg="#cccccc",
            selectcolor="#16161e", activebackground="#16161e",
            font=("Helvetica", 10), cursor="hand2",
            command=self.refresh_cb
        ).pack(side="left")


# ---------------------------------------------------------------------------
# Toolbar
# ---------------------------------------------------------------------------

class Toolbar(tk.Frame):
    """Top toolbar with app title and action buttons."""

    def __init__(self, master, clear_cb, reset_cb, export_cb, **kwargs):
        super().__init__(master, bg="#0d0d1a", **kwargs)

        # Title
        tk.Label(self, text="✈  Ground Vehicle Zone Mapper",
                 bg="#0d0d1a", fg="#e0e0e0",
                 font=("Helvetica", 15, "bold")).pack(side="left", padx=16, pady=10)

        # Buttons (right side)
        btn_cfg = dict(font=("Helvetica", 10, "bold"), relief="flat",
                       cursor="hand2", padx=14, pady=6)

        tk.Button(self, text="⬛  Clear Map",
                  bg="#2a2a3e", fg="#cccccc",
                  activebackground="#3a3a5e",
                  command=clear_cb, **btn_cfg).pack(side="right", padx=6, pady=8)

        tk.Button(self, text="↺  Reset Zones",
                  bg="#2a2a3e", fg="#cccccc",
                  activebackground="#3a3a5e",
                  command=reset_cb, **btn_cfg).pack(side="right", padx=6, pady=8)

        tk.Button(self, text="💾  Export Zone Plan",
                  bg="#1a4a2e", fg="#7dffb0",
                  activebackground="#2a6a3e",
                  command=export_cb, **btn_cfg).pack(side="right", padx=6, pady=8)


# ---------------------------------------------------------------------------
# Mode bar (tile vs zone)
# ---------------------------------------------------------------------------

class ModeBar(tk.Frame):
    """Thin strip showing current paint mode and active selection."""

    def __init__(self, master, paint_mode_var, selected_tile_var,
                 selected_vehicle_var, **kwargs):
        super().__init__(master, bg="#111122", height=28, **kwargs)
        self.pack_propagate(False)
        self.paint_mode       = paint_mode_var
        self.selected_tile    = selected_tile_var
        self.selected_vehicle = selected_vehicle_var

        self._label = tk.Label(self, bg="#111122", fg="#aaaacc",
                               font=("Helvetica", 9))
        self._label.pack(side="left", padx=14)

        # Poll every 200 ms to keep label up to date
        self._update_label()

    def _update_label(self):
        mode = self.paint_mode.get()
        if mode == "tile":
            sel  = self.selected_tile.get()
            text = f"Mode: Paint Tile  ▸  {TILE_LABELS.get(sel, sel)}"
        elif mode == "zone":
            sel  = self.selected_vehicle.get()
            info = VEHICLES.get(sel, {})
            text = f"Mode: Paint Zone  ▸  {info.get('label', sel)}"
        else:
            text = "Mode: Erase Zone"
        self._label.config(text=text)
        self.after(200, self._update_label)


# ---------------------------------------------------------------------------
# App — root window
# ---------------------------------------------------------------------------

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Ground Vehicle Zone Mapper")
        self.resizable(True, True)
        self.configure(bg="#0d0d1a")

        layout = _build_default_layout()

        # Shared state vars (created on root so all widgets can reference them)
        self._paint_mode       = tk.StringVar(value="zone")
        self._selected_tile    = tk.StringVar(value=TILE_ROAD)
        self._selected_vehicle = tk.StringVar(value="baggage_tug")
        self._show_unauth      = tk.BooleanVar(value=True)

        # --- Toolbar ---
        toolbar = Toolbar(self,
                          clear_cb=self._clear_map,
                          reset_cb=self._reset_zones,
                          export_cb=self._export)
        toolbar.pack(side="top", fill="x")

        # --- Mode bar ---
        modebar = ModeBar(self,
                          self._paint_mode,
                          self._selected_tile,
                          self._selected_vehicle)
        modebar.pack(side="top", fill="x")

        # --- Centre area: vehicle palette | grid | tile palette ---
        centre = tk.Frame(self, bg="#0d0d1a")
        centre.pack(side="top", fill="both", expand=True)

        self._vehicle_palette = VehiclePalette(
            centre,
            paint_mode_var=self._paint_mode,
            selected_vehicle_var=self._selected_vehicle
        )
        self._vehicle_palette.pack(side="left", fill="y")

        # Scrollable canvas wrapper
        canvas_frame = tk.Frame(centre, bg="#0d0d1a")
        canvas_frame.pack(side="left", fill="both", expand=True)

        # Clamp canvas viewport to screen dimensions minus chrome
        scr_w = self.winfo_screenwidth()
        scr_h = self.winfo_screenheight()
        palette_w   = 160   # approx combined side palettes
        chrome_h    = 120   # toolbar + modebar + legend + scrollbar
        max_cv_w = min(GRID_COLS * TILE_SIZE, scr_w - palette_w - 40)
        max_cv_h = min(GRID_ROWS * TILE_SIZE, scr_h - chrome_h - 80)

        self._grid = TileGrid(canvas_frame, layout,
                              width=max_cv_w, height=max_cv_h,
                              paint_mode=self._paint_mode,
                              selected_tile_type=self._selected_tile,
                              selected_vehicle=self._selected_vehicle,
                              show_unauth=self._show_unauth)

        # Add scrollbars
        h_scroll = tk.Scrollbar(canvas_frame, orient="horizontal",
                                 command=self._grid.xview)
        v_scroll = tk.Scrollbar(canvas_frame, orient="vertical",
                                 command=self._grid.yview)
        self._grid.configure(xscrollcommand=h_scroll.set,
                              yscrollcommand=v_scroll.set,
                              scrollregion=(0, 0,
                                            GRID_COLS * TILE_SIZE,
                                            GRID_ROWS * TILE_SIZE))
        v_scroll.pack(side="right", fill="y")
        h_scroll.pack(side="bottom", fill="x")
        self._grid.pack(side="left", fill="both", expand=True)

        # Cap initial window size to screen
        self.update_idletasks()
        win_w = min(self.winfo_reqwidth(),  scr_w - 40)
        win_h = min(self.winfo_reqheight(), scr_h - 80)
        self.geometry(f"{win_w}x{win_h}")
        self.minsize(800, 500)

        self._tile_palette = TilePalette(
            centre,
            paint_mode_var=self._paint_mode,
            selected_tile_var=self._selected_tile
        )
        self._tile_palette.pack(side="left", fill="y")

        # --- Legend ---
        legend = Legend(self,
                        show_unauth_var=self._show_unauth,
                        refresh_callback=self._grid.refresh)
        legend.pack(side="bottom", fill="x")

    # ------------------------------------------------------------------
    # Callbacks
    # ------------------------------------------------------------------

    def _clear_map(self):
        if messagebox.askyesno("Clear Map",
                               "Reset the entire map to the default airport layout?\n"
                               "All tile changes and zones will be lost."):
            self._grid.clear_map()

    def _reset_zones(self):
        if messagebox.askyesno("Reset Zones",
                               "Remove all vehicle zone assignments?\n"
                               "Tile layout will be preserved."):
            self._grid.reset_zones()

    def _export(self):
        path = filedialog.asksaveasfilename(
            title="Export Zone Plan",
            defaultextension=".json",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
            initialfile="zone_plan.json"
        )
        if not path:
            return
        data = self._grid.export_data()
        data["vehicles"] = {k: v["label"] for k, v in VEHICLES.items()}
        data["tile_types"] = TILE_LABELS
        try:
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(data, fh, indent=2)
            messagebox.showinfo("Export Complete",
                                f"Zone plan saved to:\n{path}")
        except OSError as exc:
            messagebox.showerror("Export Failed", str(exc))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app = App()
    app.mainloop()
