"""Zoom/pan texture preview canvas on a solid black background."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

import numpy as np
from PIL import Image, ImageTk

from streetnight.exporter import tile_label_coords


class PreviewPanel(ttk.Frame):
    """Interactive zoom/pan RGBA preview tab with pure black background and grid overlay."""

    def __init__(self, parent, **kwargs) -> None:
        super().__init__(parent, padding=6, **kwargs)

        self.full_pil: Image.Image | None = None
        self.proxy_pil: Image.Image | None = None
        self.preview_photo: ImageTk.PhotoImage | None = None

        self.grid_cols = 1
        self.grid_rows = 1
        self.tile_indexing = "top_left"

        self.zoom_level = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self._drag_start: tuple[int, int, float, float] | None = None

        toolbar = ttk.Frame(self)
        toolbar.pack(fill=tk.X, pady=(0, 6))

        self.show_grid_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            toolbar,
            text="Show Tile Grid Cut Lines & Labels",
            variable=self.show_grid_var,
            command=self.refresh,
        ).pack(side=tk.LEFT)

        self.mode_lbl = ttk.Label(toolbar, text="", style="Muted.TLabel")
        self.mode_lbl.pack(side=tk.LEFT, padx=(14, 0))

        ttk.Button(toolbar, text="Reset Zoom (Fit)", command=self.reset_view).pack(side=tk.RIGHT)
        ttk.Button(toolbar, text="Zoom +", width=8, command=lambda: self.zoom_by(1.35)).pack(
            side=tk.RIGHT, padx=4
        )
        ttk.Button(toolbar, text="Zoom -", width=8, command=lambda: self.zoom_by(1 / 1.35)).pack(
            side=tk.RIGHT
        )
        self.zoom_lbl = ttk.Label(
            toolbar, text="Zoom: 100%  (Scroll to zoom, Drag to pan)", style="Muted.TLabel"
        )
        self.zoom_lbl.pack(side=tk.RIGHT, padx=(0, 12))

        self.canvas = tk.Canvas(self, bg="#000000", highlightthickness=0, cursor="fleur")
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<Configure>", lambda _e: self.refresh())
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Button-4>", lambda e: self.zoom_by(1.25, e.x, e.y))
        self.canvas.bind("<Button-5>", lambda e: self.zoom_by(1 / 1.25, e.x, e.y))
        self.canvas.bind("<ButtonPress-1>", self._on_drag_start)
        self.canvas.bind("<B1-Motion>", self._on_drag_move)
        self.canvas.bind("<Double-Button-1>", lambda _e: self.reset_view())

    def set_image(
        self,
        pil_image: Image.Image,
        cols: int,
        rows: int,
        label: str = "",
        reset_view: bool = True,
        max_proxy_px: int = 2048,
        tile_indexing: str = "top_left",
    ) -> None:
        """Load a new RGBA image and build a downscaled proxy for smooth panning."""
        self.tile_indexing = tile_indexing
        self.full_pil = pil_image
        self.grid_cols = cols
        self.grid_rows = rows
        self.mode_lbl.config(text=label)

        w, h = pil_image.size
        if max(w, h) > max_proxy_px:
            scale = max_proxy_px / max(w, h)
            proxy_size = (max(1, int(w * scale)), max(1, int(h * scale)))
            self.proxy_pil = pil_image.resize(proxy_size, Image.Resampling.BILINEAR)
        else:
            self.proxy_pil = pil_image

        if reset_view:
            self.reset_view()
        else:
            self.refresh()

    def reset_view(self) -> None:
        self.zoom_level = 1.0
        self.pan_x = 0.0
        self.pan_y = 0.0
        self.refresh()

    def zoom_by(self, factor: float, anchor_x: float | None = None, anchor_y: float | None = None) -> None:
        if self.full_pil is None:
            return
        old_zoom = self.zoom_level
        new_zoom = float(np.clip(old_zoom * factor, 0.25, 16.0))
        if abs(new_zoom - old_zoom) < 1e-4:
            return

        cw = self.canvas.winfo_width()
        ch = self.canvas.winfo_height()
        if anchor_x is None or anchor_y is None:
            anchor_x, anchor_y = cw / 2.0, ch / 2.0

        rel_x = anchor_x - (cw / 2.0 + self.pan_x)
        rel_y = anchor_y - (ch / 2.0 + self.pan_y)
        ratio = new_zoom / old_zoom
        self.pan_x = anchor_x - (cw / 2.0 + rel_x * ratio)
        self.pan_y = anchor_y - (ch / 2.0 + rel_y * ratio)
        self.zoom_level = new_zoom
        self.refresh()

    def _on_wheel(self, event) -> None:
        factor = 1.25 if event.delta > 0 else (1 / 1.25)
        self.zoom_by(factor, event.x, event.y)

    def _on_drag_start(self, event) -> None:
        self._drag_start = (event.x, event.y, self.pan_x, self.pan_y)

    def _on_drag_move(self, event) -> None:
        if self._drag_start is None:
            return
        sx, sy, orig_px, orig_py = self._drag_start
        self.pan_x = orig_px + (event.x - sx)
        self.pan_y = orig_py + (event.y - sy)
        self.refresh()

    def refresh(self) -> None:
        if self.full_pil is None or self.proxy_pil is None:
            return

        cw = max(100, self.canvas.winfo_width())
        ch = max(100, self.canvas.winfo_height())
        full_w, full_h = self.full_pil.size
        aspect = full_w / max(1, full_h)

        if (cw - 24) / max(1, (ch - 24)) > aspect:
            base_h = max(50, ch - 24)
            base_w = base_h * aspect
        else:
            base_w = max(50, cw - 24)
            base_h = base_w / aspect

        disp_w = max(32, int(base_w * self.zoom_level))
        disp_h = max(32, int(base_h * self.zoom_level))

        self.zoom_lbl.config(text=f"Zoom: {int(self.zoom_level * 100)}%  (Scroll to zoom, Drag to pan)")

        cx = cw / 2.0 + self.pan_x
        cy = ch / 2.0 + self.pan_y
        left_on_canvas = cx - disp_w / 2.0
        top_on_canvas = cy - disp_h / 2.0

        vis_x0 = max(0, int(np.floor(left_on_canvas)))
        vis_y0 = max(0, int(np.floor(top_on_canvas)))
        vis_x1 = min(cw, int(np.ceil(left_on_canvas + disp_w)))
        vis_y1 = min(ch, int(np.ceil(top_on_canvas + disp_h)))

        self.canvas.delete("all")
        if vis_x1 <= vis_x0 or vis_y1 <= vis_y0:
            return

        use_full = disp_w > self.proxy_pil.size[0] or disp_h > self.proxy_pil.size[1]
        src_img = self.full_pil if use_full else self.proxy_pil
        src_w, src_h = src_img.size

        u0 = (vis_x0 - left_on_canvas) / disp_w
        v0 = (vis_y0 - top_on_canvas) / disp_h
        u1 = (vis_x1 - left_on_canvas) / disp_w
        v1 = (vis_y1 - top_on_canvas) / disp_h

        crop_box = (
            max(0, int(u0 * src_w)),
            max(0, int(v0 * src_h)),
            min(src_w, max(1, int(np.ceil(u1 * src_w)))),
            min(src_h, max(1, int(np.ceil(v1 * src_h)))),
        )
        out_w = max(1, vis_x1 - vis_x0)
        out_h = max(1, vis_y1 - vis_y0)

        resample_mode = Image.Resampling.NEAREST if self.zoom_level >= 2.5 else Image.Resampling.BILINEAR
        cropped = src_img.crop(crop_box).resize((out_w, out_h), resample_mode)
        black_bg = Image.new("RGBA", (out_w, out_h), (0, 0, 0, 255))
        composited = Image.alpha_composite(black_bg, cropped)

        self.preview_photo = ImageTk.PhotoImage(composited)
        self.canvas.create_image(vis_x0, vis_y0, image=self.preview_photo, anchor=tk.NW)

        cols, rows = self.grid_cols, self.grid_rows
        if (cols > 1 or rows > 1) and self.show_grid_var.get():
            step_x = disp_w / cols
            step_y = disp_h / rows
            for c in range(1, cols):
                gx = left_on_canvas + c * step_x
                self.canvas.create_line(gx, top_on_canvas, gx, top_on_canvas + disp_h, fill="#00E5FF", dash=(4, 4))
            for r in range(1, rows):
                gy = top_on_canvas + r * step_y
                self.canvas.create_line(left_on_canvas, gy, left_on_canvas + disp_w, gy, fill="#00E5FF", dash=(4, 4))

            if step_x >= 38 and step_y >= 22:
                for r in range(rows):
                    for c in range(cols):
                        lx = left_on_canvas + (c + 0.5) * step_x
                        ly = top_on_canvas + (r + 0.5) * step_y
                        if 0 <= lx <= cw and 0 <= ly <= ch:
                            a, b = tile_label_coords(r, c, cols, rows, self.tile_indexing)
                            self.canvas.create_text(
                                lx, ly, text=f"{a}_{b}", fill="#00E5FF", font=("Consolas", 9, "bold")
                            )