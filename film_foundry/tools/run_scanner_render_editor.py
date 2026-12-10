"""Standalone scanner/render preset editor for Film Foundry.

The default entry edits negative scans. ``PositiveScannerEditor`` reuses the
same widgets for the distinct positive-transparency parameter package.
"""

from __future__ import annotations

from film_foundry.app.user_locations import profile_root
from dataclasses import asdict
import copy
from pathlib import Path
import sys

SOURCE_ROOT = Path(__file__).resolve().parents[2]
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import numpy as np
from PIL import Image, ImageDraw

from film_foundry.core.atomic_io import atomic_write_json
from film_foundry.core.scanner import (
    normalize_scan_rgb,
    reconstruct_negative_channels,
    render_positive_scan,
    render_positive_transparency_scan,
)
from film_foundry.model.config import SCAN_LOOK_FIELDS, DarkroomConfig
from film_foundry.ui.components import add_choice_control, add_numeric_control
from film_foundry.ui.qt import PhotoImage, message_box, text_dialog, ui
from film_foundry.ui.widgets import VerticalScrolledFrame
from film_foundry.ui.config_fields import ProfileField, RGBCurveField, GraphCurveField, add_apply_button
from film_foundry.tools.editor_ui import local_text, localize_widget_tree, localized_preset_name, unique_choice_map
from film_foundry.tools.paths import app_root, resource_root


PROJECT_ROOT = app_root()
RESOURCE_ROOT = resource_root()
PRESET_DIR = RESOURCE_ROOT / "film_foundry" / "presets"
SCANNER_PRESET_DIR = PRESET_DIR / "scanner"
USER_SCANNER_PRESET_DIR = profile_root() / "scanner"
APP_TITLE = "Film Foundry - Negative Scanner Render Editor"
SUPPORTED_INTERPRETER_KEY = "negative_scan"
SUPPORTED_TARGET_MEDIUM_PROCESS = "negative"
SUPPORTED_INPUT_POLARITY = "negative"
SUPPORTED_OUTPUT_POLARITY = "positive"

SCANNER_EDITOR_EN = {
    "透射扫描 / 解释预设": "Transmission Scan / Interpretation Presets",
    "解释模式": "Interpretation Mode",
    "共享透射采样；这里只切换去罩/反相或正片观看解释。": "Shared transmission sampling; this switches only between mask removal/inversion and positive-transparency viewing.",
    "基准解释预设": "Base interpretation preset",
    "加载": "Load",
    "介质解释": "Medium interpretation",
    "共享透射采样": "Shared Transmission Sampling",
    "扫描光源 RGB": "Scanner Light RGB",
    "扫描器 RGB 响应矩阵": "Scanner RGB Response Matrix",
    "透射光源亮度 EV": "Transmission Light EV",
    "透射光源色温 K": "Transmission Light Temperature K",
    "正片观看解释": "Positive Viewing Interpretation",
    "负片去罩 / 反相 / 通道重建": "Negative Mask Removal / Inversion / Channel Reconstruction",
    "解释方法": "Interpretation Method",
    "启用负片蓝绿 / 染料通道补偿": "Enable Negative Blue-Green / Dye-Channel Compensation",
    "正片滤色控制强度": "Positive Color-Control Strength",
    "负片通道补偿强度": "Negative Channel Compensation Strength",
    "外部 raw 片基估计 percentile（兜底）": "External Raw Base Estimate Percentile (fallback)",
    "负片通道重建矩阵": "Negative Channel Reconstruction Matrix",
    "负片通道曲线 RGB": "Negative Channel Gamma RGB",
    "输出影调 / 滤色": "Output Tone / Filtration",
    "参考密度 RGB": "Reference Density RGB",
    "打印反差倍率": "Print Contrast",
    "打印曝光 EV": "Print Exposure EV",
    "映射曲线": "Mapping Curve",
    "log 域滤色 shift RGB": "Log-Domain Color Shift RGB",
    "RGB 增益 bias": "RGB Gain Bias",
    "高光 / 饱和 / 黑白点": "Highlights / Saturation / Black and White Points",
    "高光偏色 RGB": "Highlight Color Bias RGB",
    "高光偏色阈值": "Highlight Bias Threshold",
    "高光偏色软化": "Highlight Bias Softness",
    "白点软滚降": "White-Point Soft Rolloff",
    "黑位观看适应": "Black-Level Viewing Adaptation",
    "扫描饱和度": "Scan Saturation",
    "扫描黑白点归一化": "Normalize Scan Black / White Points",
    "归一化强度": "Normalization Strength",
    "黑点 percentile": "Black Percentile",
    "白点 percentile": "White Percentile",
    "正片透射扫描预览": "Positive Transmission Scan Preview",
    "scan/render 曲线预览": "Scan / Render Curve Preview",
    "刷新曲线": "Refresh Curve",
}


def safe_preset_stem(name: str) -> str:
    stem = []
    for char in name.strip().lower():
        if char.isalnum() or char in {"_", "-"}:
            stem.append(char)
        elif char.isspace():
            stem.append("_")
    return "".join(stem).strip("_-")


def is_supported_negative_scanner(config: DarkroomConfig) -> bool:
    scanner = config.scanner
    return (
        str(scanner.interpreter_key).lower() in {"", SUPPORTED_INTERPRETER_KEY}
        and str(scanner.target_medium_process).lower() in {"", SUPPORTED_TARGET_MEDIUM_PROCESS}
        and str(scanner.input_polarity).lower() in {"", SUPPORTED_INPUT_POLARITY}
        and str(scanner.output_polarity).lower() in {"", SUPPORTED_OUTPUT_POLARITY}
    )


def is_supported_positive_scanner(config: DarkroomConfig) -> bool:
    scanner = config.scanner
    return (
        str(scanner.interpreter_key).lower() == "positive_transparency_scan"
        and str(scanner.input_polarity).lower() == "positive"
        and str(scanner.output_polarity).lower() == "positive"
    )


def scanner_preset_names(interpretation: str = "negative") -> list[str]:
    from film_foundry.app.preset_catalog import public_builtin_preset_names
    from film_foundry.app.seasonal_collection import visible_builtin_names
    names = visible_builtin_names(public_builtin_preset_names(SCANNER_PRESET_DIR, "scanner"), "scanner")
    names.update(path.stem for path in USER_SCANNER_PRESET_DIR.glob("*.json"))
    supported: list[str] = []
    for name in sorted(names):
        path = scanner_preset_path(name)
        try:
            DarkroomConfig.from_json(path)
            supported.append(name)
        except Exception:
            continue
    return supported


def scanner_preset_path(name: str) -> Path:
    user_path = USER_SCANNER_PRESET_DIR / f"{name}.json"
    if user_path.exists():
        return user_path
    from film_foundry.app.seasonal_collection import preset_path
    optional=preset_path("scanner",name)
    if optional is not None:
        return optional
    return SCANNER_PRESET_DIR / f"{name}.json"


def scanner_preset_choices(interpretation: str = "negative") -> tuple[list[str], dict[str, str]]:
    items: list[tuple[str, str]] = []
    for key in scanner_preset_names(interpretation):
        path = scanner_preset_path(key)
        fallback = key.replace("_", " ").title()
        items.append((key, localized_preset_name("scanner", key, fallback, selected_path=path, builtin_dir=SCANNER_PRESET_DIR)))
    return unique_choice_map(items)


def save_json(path: Path, payload: dict) -> None:
    atomic_write_json(path, payload)


class ScannerRenderEditor:
    def __init__(self, interpretation: str = "negative", *, parent=None, config=None, on_apply=None, embedded=False) -> None:
        USER_SCANNER_PRESET_DIR.mkdir(parents=True, exist_ok=True)

        self._set_interpretation_state(interpretation)

        self._base_config = None
        self._preview_context = copy.deepcopy(config)
        self._on_apply = on_apply
        self.root = ui.Application() if parent is None else ui.Window(parent,embedded=embedded)
        self.root.title(local_text("Film Foundry · 扫描编辑组件", "Film Foundry · Scanner editor component"))
        self.root.geometry("1040x760")
        self.root.minsize(840, 620)

        self.interpretation_display = ui.TextValue(value=self._interpretation_label())
        self.preset_name = ui.TextValue(value="positive_transparency_scan" if self.is_positive else "neutral_scan")
        self.preset_display = ui.TextValue(value="")
        self.preset_display_to_key: dict[str, str] = {}
        self.target_medium_process = ui.TextValue(value=self.target_process)
        self.input_polarity = ui.TextValue(value=self.input_polarity_value)
        self.output_polarity = ui.TextValue(value="positive")
        self.scan_method = ui.TextValue(value="positive_transparency" if self.is_positive else "negative_inversion")
        self.print_mapping_mode = ui.TextValue(value="printlike")
        self.scan_normalize = ui.BoolValue(value=True)
        self.remove_base_mask = ui.BoolValue(value=not self.is_positive)
        self.invert_transmission = ui.BoolValue(value=not self.is_positive)
        self.include_clear_base_border = ui.BoolValue(value=False)
        self.negative_channel_compensation = ui.BoolValue(value=False)
        self.scan_normalize_mode = ui.TextValue(value="luma")
        self.status = ui.TextValue(value="")
        self.curve_photo = None

        self.vars: dict[str, ui.FloatValue] = {
            "scan_base_percentile": ui.FloatValue(value=99.5),
            "print_gamma": ui.FloatValue(value=0.95),
            "print_contrast": ui.FloatValue(value=1.10),
            "print_exposure_ev": ui.FloatValue(value=0.0),
            "scan_saturation": ui.FloatValue(value=1.0),
            "scan_normalize_strength": ui.FloatValue(value=0.45),
            "scan_black_percentile": ui.FloatValue(value=0.3),
            "scan_white_percentile": ui.FloatValue(value=99.7),
            "highlight_bias_threshold": ui.FloatValue(value=0.72),
            "highlight_bias_softness": ui.FloatValue(value=0.18),
            "transmission_light_ev": ui.FloatValue(value=0.0),
            "transmission_light_temperature_k": ui.FloatValue(value=5500.0),
            "negative_channel_compensation_strength": ui.FloatValue(value=0.35),
            "positive_scan_color_control_strength": ui.FloatValue(value=0.25),
            "projection_white_softness": ui.FloatValue(value=0.22),
            "projection_black_adaptation": ui.FloatValue(value=0.10),
        }
        self.vector_vars: dict[str, tuple[ui.FloatValue, ui.FloatValue, ui.FloatValue]] = {
            "scanner_light_color": (ui.FloatValue(value=1.0), ui.FloatValue(value=1.0), ui.FloatValue(value=1.0)),
            "negative_channel_gamma": (ui.FloatValue(value=1.0), ui.FloatValue(value=1.0), ui.FloatValue(value=1.0)),
            "print_reference_density": (ui.FloatValue(value=1.58), ui.FloatValue(value=1.61), ui.FloatValue(value=1.53)),
            "print_color_shift": (ui.FloatValue(value=0.0), ui.FloatValue(value=0.0), ui.FloatValue(value=0.0)),
            "print_color_bias": (ui.FloatValue(value=1.0), ui.FloatValue(value=1.0), ui.FloatValue(value=1.0)),
            "highlight_color_bias": (ui.FloatValue(value=1.0), ui.FloatValue(value=1.0), ui.FloatValue(value=1.0)),
        }
        self.matrix_vars: dict[str, list[list[ui.FloatValue]]] = {
            "scanner_response_matrix": [[ui.FloatValue(value=1.0 if x == y else 0.0) for x in range(3)] for y in range(3)],
            "negative_channel_matrix": [[ui.FloatValue(value=1.0 if x == y else 0.0) for x in range(3)] for y in range(3)],
        }

        self._build()
        self._refresh_preset_choices()
        if config is None:
            self._load_selected_preset()
        else:
            self._set_controls_from_config(config)
            self._refresh_curve()

    def _set_interpretation_state(self, interpretation: str) -> None:
        self.is_positive = str(interpretation).lower() == "positive"
        self.interpretation = "positive" if self.is_positive else "negative"
        self.interpreter_key = "positive_transparency_scan" if self.is_positive else SUPPORTED_INTERPRETER_KEY
        self.target_process = "positive" if self.is_positive else SUPPORTED_TARGET_MEDIUM_PROCESS
        self.input_polarity_value = "positive" if self.is_positive else SUPPORTED_INPUT_POLARITY

    def _interpretation_label(self) -> str:
        return local_text("正片解释", "Positive Interpretation") if self.is_positive else local_text("负片解释", "Negative Interpretation")

    def _on_interpretation_selected(self, _event=None) -> None:
        selected = "positive" if self.interpretation_display.get() == local_text("正片解释", "Positive Interpretation") else "negative"
        if selected == self.interpretation:
            return
        self._set_interpretation_state(selected)
        self.preset_name.set("positive_transparency_scan" if self.is_positive else "neutral_scan")
        self.target_medium_process.set(self.target_process)
        self.input_polarity.set(self.input_polarity_value)
        self.output_polarity.set("positive")
        self.scan_method.set("positive_transparency" if self.is_positive else "negative_inversion")
        for child in self.root.winfo_children():
            child.destroy()
        self._build()
        self._refresh_preset_choices()
        self._load_selected_preset()

    def _build(self) -> None:
        shell = ui.Frame(self.root, padding=12)
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=0)
        shell.columnconfigure(1, weight=1)
        shell.rowconfigure(1, weight=1)

        header = ui.Group(shell, text=local_text("Film Foundry 组件 · 扫描与解释配置", "Film Foundry component · Scan and interpretation settings"), padding=10)
        header.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        ui.Label(header, text="解释控制").grid(row=0, column=0, sticky="w", pady=3)
        interpretation_controls = ui.Frame(
            header,
        )
        interpretation_controls.grid(row=0, column=1, sticky="w", padx=(8, 8), pady=3)
        ui.Toggle(
            interpretation_controls,
            text=local_text("片基透射校正", "Film-base transmission correction"),
            variable=self.remove_base_mask,
            command=self._refresh_curve,
        ).pack(side="left")
        ui.Toggle(
            interpretation_controls,
            text=local_text("反相输出", "Invert output"),
            variable=self.invert_transmission,
            command=self._refresh_curve,
        ).pack(side="left", padx=(12, 0))
        ui.Toggle(
            interpretation_controls,
            text=local_text("片基边框", "Clear-base border"),
            variable=self.include_clear_base_border,
            command=self._refresh_curve,
        ).pack(side="left", padx=(12, 0))
        ui.Label(
            header,
            text=local_text(
                "片基透射校正按参考片基校正亮度与颜色，适用于负片和正片。",
                "Film-base transmission correction adjusts brightness and color against a base reference, for negatives and positives.",
            ),
            wraplength=760,
        ).grid(row=1, column=0, columnspan=4, sticky="ew", pady=(2, 4))

        ui.Label(header, text="基准解释预设").grid(row=2, column=0, sticky="w", pady=3)
        self.preset_combo = ui.Choice(header, textvariable=self.preset_display, state="readonly")
        self.preset_combo.grid(row=2, column=1, sticky="ew", padx=(8, 8), pady=3)
        self.preset_combo.bind("<<ComboboxSelected>>", self._on_preset_selected)
        ui.Button(header, text="加载", command=self._load_selected_preset).grid(row=2, column=2, padx=(0, 8))
        ui.Button(header, text=local_text("保存为用户扫描预设", "Save User Scan Preset"), command=self._save_user_preset).grid(row=2, column=3)
        header.set_tooltip(local_text("负片通常去片基并反相；正片通常保留片基且不反相。保留片基且不反相也可输出灯台上的负片。", "Negatives usually remove base and invert; positives preserve base without inversion. Preserve base without inversion to view a negative on the light table."))
        header.columnconfigure(1, weight=1)
        add_apply_button(header, self, row=4)

        controls_shell = ui.Frame(shell)
        controls_shell.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        controls_shell.rowconfigure(0, weight=1)
        controls_shell.columnconfigure(0, weight=1)
        self.controls_scroller = VerticalScrolledFrame(controls_shell, canvas_width=560)
        self.controls_scroller.grid(row=0, column=0, sticky="nsew")
        controls = self.controls_scroller.content

        row = 0
        row = self._section(controls, local_text("观察谱与可编辑 RGB 曲线", "Observation spectrum and editable RGB curves"), row)
        self.observer_profile_field = ProfileField(controls, "spectral_observation_profile", row=row)
        row += 1
        self.curve_fields = {}
        for key in ("tone_curve", "color_curve_rgb", "device_response_rgb"):
            field_type = GraphCurveField if key == "tone_curve" else RGBCurveField
            self.curve_fields[key] = field_type(controls, key, row=row)
            row += 1 if key == "tone_curve" else 5
        row = self._section(controls, "共享透射采样", row)
        row = self._vector(controls, "scanner_light_color", "扫描光源 RGB", 0.50, 1.50, row)
        row = self._matrix(controls, "scanner_response_matrix", "扫描器 RGB 响应矩阵", -0.25, 1.50, row)
        row = self._slider(controls, "透射光源亮度 EV", "transmission_light_ev", -3.0, 3.0, row)
        row = self._slider(controls, "透射光源色温 K", "transmission_light_temperature_k", 2800.0, 9000.0, row)

        row = self._section(controls, "透射解释 / 通道重建", row)
        compensation_check = ui.Toggle(
            controls,
            text="启用反相后的蓝绿 / 扫描通道补偿",
            variable=self.negative_channel_compensation,
            command=self._refresh_curve,
        )
        compensation_check.grid(row=row, column=0, columnspan=4, sticky="w", pady=4)
        row += 1
        row = self._slider(
            controls,
            "反相通道补偿强度",
            "negative_channel_compensation_strength",
            0.0,
            1.0,
            row,
        )
        row = self._slider(controls, "外部 raw 片基估计 percentile（兜底）", "scan_base_percentile", 90.0, 100.0, row)
        row = self._matrix(controls, "negative_channel_matrix", "反相通道重建矩阵", -0.35, 1.50, row)
        row = self._vector(controls, "negative_channel_gamma", "反相通道曲线 RGB", 0.65, 1.45, row)
        row = self._slider(controls, "直接透射色彩控制强度", "positive_scan_color_control_strength", 0.0, 1.0, row)

        row = self._section(controls, "输出影调 / 滤色", row)
        row = self._vector(controls, "print_reference_density", "反相参考密度 RGB", 0.60, 2.40, row)
        row = self._slider(controls, "print gamma", "print_gamma", 0.45, 1.60, row)
        row = self._slider(controls, "打印反差倍率", "print_contrast", 0.60, 1.80, row)
        row = self._slider(controls, "打印曝光 EV", "print_exposure_ev", -2.0, 2.0, row)
        row = self._combo(controls, "映射曲线", self.print_mapping_mode, ("printlike", "sigmoid"), row)
        row = self._vector(controls, "print_color_shift", "log 域滤色 shift RGB", -0.18, 0.18, row)
        row = self._vector(controls, "print_color_bias", "RGB 增益 bias", 0.75, 1.25, row)

        row = self._section(controls, "高光 / 饱和 / 黑白点", row)
        row = self._vector(controls, "highlight_color_bias", "高光偏色 RGB", 0.75, 1.25, row)
        row = self._slider(controls, "高光偏色阈值", "highlight_bias_threshold", 0.30, 0.95, row)
        row = self._slider(controls, "高光偏色软化", "highlight_bias_softness", 0.02, 0.45, row)
        row = self._slider(controls, "直接透射白点软滚降", "projection_white_softness", 0.0, 0.75, row)
        row = self._slider(controls, "直接透射黑位观看适应", "projection_black_adaptation", 0.0, 0.75, row)
        row = self._slider(controls, "扫描饱和度", "scan_saturation", 0.40, 1.80, row)
        ui.Toggle(controls, text="扫描黑白点归一化", variable=self.scan_normalize, command=self._refresh_curve).grid(
            row=row, column=0, sticky="w", pady=4
        )
        ui.Choice(controls, textvariable=self.scan_normalize_mode, values=("luma", "rgb"), state="readonly", width=8).grid(
            row=row, column=1, sticky="w", pady=4
        )
        row += 1
        row = self._slider(controls, "归一化强度", "scan_normalize_strength", 0.0, 1.0, row)
        row = self._slider(controls, "黑点 percentile", "scan_black_percentile", 0.0, 5.0, row)
        row = self._slider(controls, "白点 percentile", "scan_white_percentile", 95.0, 100.0, row)

        preview = ui.Group(shell, text=local_text("扫描预览", "Scan preview"), padding=10)
        preview.grid(row=1, column=1, sticky="nsew")
        preview.columnconfigure(0, weight=1)
        preview.rowconfigure(0, weight=1)
        from film_foundry.ui.qt import QtWidgets
        from film_foundry.ui.material_preview import MaterialPreview
        curve_page = ui.Frame(preview)
        curve_page.columnconfigure(0, weight=1);curve_page.rowconfigure(0, weight=1)
        self.curve_label = ui.Label(curve_page)
        self.curve_label.grid(row=0, column=0, sticky="nsew")
        ui.Button(curve_page, text="刷新曲线", command=self._refresh_curve).grid(row=1, column=0, sticky="ew", pady=(8, 0))
        self.preview_tabs = QtWidgets.QTabWidget()
        self.preview_tabs.addTab(curve_page.qt,local_text("曲线","Curves"))
        self.quick_preview = MaterialPreview(self._preview_config)
        self.preview_tabs.addTab(self.quick_preview,local_text("效果预览","Image preview"))
        preview_layout = QtWidgets.QVBoxLayout(preview.qt)
        preview_layout.setContentsMargins(0,0,0,0);preview_layout.addWidget(self.preview_tabs)

        ui.Label(self.root, textvariable=self.status, padding=(12, 0, 12, 8), wraplength=960).pack(fill="x", side="bottom")
        self.controls_scroller.bind_mousewheel()
        localize_widget_tree(self.root, SCANNER_EDITOR_EN)

    def set_execution_context(self, config):
        self._preview_context = copy.deepcopy(config)
        if hasattr(self, 'quick_preview'):self.quick_preview.invalidate()

    def _preview_config(self):
        from film_foundry.app.config_assets import apply_recipe_bank
        draft = self._config_from_controls()
        return apply_recipe_bank(self._preview_context or draft, draft, 'scanner')

    def _refresh_preset_choices(self) -> None:
        labels, mapping = scanner_preset_choices(self.interpretation)
        self.preset_display_to_key = mapping
        self.preset_combo.configure(values=labels)
        key = self.preset_name.get()
        self.preset_display.set(next((label for label, value in mapping.items() if value == key), key))

    def _on_preset_selected(self, _event=None) -> None:
        self.preset_name.set(self.preset_display_to_key.get(self.preset_display.get(), self.preset_display.get()))

    def _section(self, parent: ui.Frame, text: str, row: int) -> int:
        ui.Label(parent, text=text, font="label").grid(row=row, column=0, columnspan=5, sticky="w", pady=(12, 4))
        return row + 1

    def _combo(self, parent: ui.Frame, label: str, var: ui.TextValue, values: tuple[str, ...], row: int) -> int:
        add_choice_control(
            parent,
            label=label,
            value=var,
            choices=values,
            row=row,
            on_change=self._refresh_curve,
        )
        return row + 1

    def _slider(self, parent: ui.Frame, label: str, key: str, min_value: float, max_value: float, row: int) -> int:
        var = self.vars[key]
        add_numeric_control(
            parent,
            label=label,
            value=var,
            minimum=min_value,
            maximum=max_value,
            row=row,
            increment=max((max_value - min_value) / 200.0, 0.001),
            on_change=self._refresh_curve,
        )
        return row + 1

    def _vector(self, parent: ui.Frame, key: str, label: str, min_value: float, max_value: float, row: int) -> int:
        vars_ = self.vector_vars[key]
        ui.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=3)

        vector_frame = ui.Frame(parent)
        vector_frame.grid(row=row, column=1, columnspan=3, sticky="ew", pady=3)
        for index, (channel, var) in enumerate(zip(("R", "G", "B"), vars_)):
            cell = ui.Frame(vector_frame)
            cell.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 8, 0))
            cell.columnconfigure(1, weight=1)
            ui.Label(cell, text=channel, width=2, anchor="center").grid(row=0, column=0, sticky="w", padx=(0, 3))
            spin = ui.NumberInput(
                cell,
                from_=min_value,
                to=max_value,
                increment=(max_value - min_value) / 200.0,
                textvariable=var,
                width=9,
                justify="center",
            )
            spin.grid(row=0, column=1, sticky="ew")
            vector_frame.columnconfigure(index, weight=1, uniform="rgb_vector")
            var.trace_add("write", lambda *_: self._refresh_curve())
        parent.columnconfigure(1, weight=1)
        parent.columnconfigure(2, weight=1)
        parent.columnconfigure(3, weight=1)
        return row + 1

    def _matrix(self, parent: ui.Frame, key: str, label: str, min_value: float, max_value: float, row: int) -> int:
        ui.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=3)
        matrix = self.matrix_vars[key]
        matrix_frame = ui.Frame(parent)
        matrix_frame.grid(row=row, column=1, columnspan=3, sticky="ew", pady=3)
        for x, channel in enumerate(("R", "G", "B"), start=1):
            ui.Label(matrix_frame, text=channel, anchor="center").grid(row=0, column=x, sticky="ew", padx=2)
            matrix_frame.columnconfigure(x, weight=1, uniform="rgb_matrix")
        for y in range(3):
            ui.Label(matrix_frame, text=("R", "G", "B")[y], width=2, anchor="center").grid(row=y + 1, column=0, sticky="ew", padx=(0, 3))
            for x in range(3):
                var = matrix[y][x]
                spin = ui.NumberInput(
                    matrix_frame,
                    from_=min_value,
                    to=max_value,
                    increment=(max_value - min_value) / 200.0,
                    textvariable=var,
                    width=9,
                    justify="center",
                )
                spin.grid(row=y + 1, column=x + 1, sticky="ew", padx=2, pady=2)
                var.trace_add("write", lambda *_: self._refresh_curve())
        parent.columnconfigure(1, weight=1)
        parent.columnconfigure(2, weight=1)
        parent.columnconfigure(3, weight=1)
        return row + 1

    def _load_selected_preset(self) -> None:
        path = scanner_preset_path(self.preset_name.get())
        if not path.exists():
            self.status.set(local_text(f"找不到扫描预设：{path}", f"Scan preset not found: {path}"))
            return
        config = DarkroomConfig.from_json(path)
        self._set_controls_from_config(config)
        from film_foundry.app.seasonal_collection import localized_description
        from film_foundry.ui.i18n import current_language
        self.preset_combo.set_tooltip(localized_description('scanner',self.preset_name.get(),current_language()) if path.parent != USER_SCANNER_PRESET_DIR else '')
        source = "用户" if path.parent == USER_SCANNER_PRESET_DIR else "内置"
        self.status.set(local_text(
            f"已加载{source}扫描预设：{path.name}",
            f"Loaded {'user' if path.parent == USER_SCANNER_PRESET_DIR else 'built-in'} scan preset: {path.name}",
        ))
        self._refresh_curve()

    def _set_controls_from_config(self, config: DarkroomConfig) -> None:
        self._base_config = copy.deepcopy(config)
        self.observer_profile_field.load(config.scanner.spectral_observation_profile)
        for key, field in self.curve_fields.items():
            field.load(getattr(config.scanner, key))
        scanner = config.scanner
        self.target_medium_process.set(str(scanner.target_medium_process))
        self.input_polarity.set(str(scanner.input_polarity))
        self.output_polarity.set(str(scanner.output_polarity))
        self.scan_method.set(str(scanner.scan_method))
        self.print_mapping_mode.set(str(scanner.print_mapping_mode))
        self.scan_normalize.set(bool(scanner.scan_normalize))
        self.remove_base_mask.set(bool(scanner.remove_base_mask))
        self.invert_transmission.set(bool(scanner.invert_transmission))
        self.include_clear_base_border.set(
            bool(scanner.include_clear_base_border)
        )
        self.negative_channel_compensation.set(
            bool(scanner.negative_channel_compensation_enabled)
        )
        self.scan_normalize_mode.set(str(scanner.scan_normalize_mode))
        for key in self.vars:
            if key in SCAN_LOOK_FIELDS:
                self.vars[key].set(float(getattr(config.look, key)))
            elif key == "transmission_light_ev":
                value = scanner.transmission_light_ev
                if value is None:
                    value = (
                        scanner.negative_backlight_ev
                        if scanner.invert_transmission
                        else scanner.light_table_ev
                    )
                self.vars[key].set(float(value))
            elif key == "transmission_light_temperature_k":
                value = scanner.transmission_light_temperature_k
                if value is None:
                    value = (
                        scanner.negative_backlight_temperature_k
                        if scanner.invert_transmission
                        else scanner.light_table_temperature_k
                    )
                self.vars[key].set(float(value))
            else:
                self.vars[key].set(float(getattr(scanner, key)))
        for key, vars_ in self.vector_vars.items():
            values = getattr(scanner, key)
            for var, value in zip(vars_, values):
                var.set(float(value))
        for key, vars_ in self.matrix_vars.items():
            matrix = getattr(scanner, key)
            for y in range(3):
                for x in range(3):
                    vars_[y][x].set(float(matrix[y][x]))

    def _config_from_controls(self) -> DarkroomConfig:
        base_path = scanner_preset_path(self.preset_name.get())
        config = (copy.deepcopy(self._base_config) if self._base_config is not None
                  else DarkroomConfig.from_json(base_path) if base_path.exists() else DarkroomConfig())
        config.scanner.spectral_observation_profile = self.observer_profile_field.profile
        for key, field in self.curve_fields.items():
            setattr(config.scanner, key, field.read())
        scanner = config.scanner
        scanner.interpretation_mode = "manual"
        scanner.remove_base_mask = bool(self.remove_base_mask.get())
        scanner.invert_transmission = bool(self.invert_transmission.get())
        scanner.include_clear_base_border = bool(
            self.include_clear_base_border.get()
        )
        scanner.interpreter_key = (
            SUPPORTED_INTERPRETER_KEY
            if scanner.invert_transmission
            else "transmission_scan"
        )
        scanner.target_medium_process = "transmissive"
        scanner.input_polarity = "user_selected"
        scanner.output_polarity = (
            SUPPORTED_OUTPUT_POLARITY
            if scanner.invert_transmission
            else "same_as_input"
        )
        scanner.scan_method = (
            "negative_inversion"
            if scanner.invert_transmission
            else "direct_transmission"
        )
        scanner.print_mapping_mode = str(self.print_mapping_mode.get())
        scanner.scan_normalize = bool(self.scan_normalize.get())
        scanner.negative_channel_compensation_enabled = bool(
            self.negative_channel_compensation.get()
        )
        scanner.scan_normalize_mode = str(self.scan_normalize_mode.get())
        for key, var in self.vars.items():
            if key in SCAN_LOOK_FIELDS:
                setattr(config.look, key, float(var.get()))
            else:
                setattr(scanner, key, float(var.get()))
        scanner.negative_backlight_ev = float(scanner.transmission_light_ev)
        scanner.negative_backlight_temperature_k = float(
            scanner.transmission_light_temperature_k
        )
        scanner.light_table_ev = float(scanner.transmission_light_ev)
        scanner.light_table_temperature_k = float(
            scanner.transmission_light_temperature_k
        )
        for key, vars_ in self.vector_vars.items():
            setattr(scanner, key, tuple(float(var.get()) for var in vars_))
        for key, vars_ in self.matrix_vars.items():
            setattr(scanner, key, tuple(tuple(float(vars_[y][x].get()) for x in range(3)) for y in range(3)))
        return config

    def _preset_payload(self, config: DarkroomConfig) -> dict:
        look = {field_name: getattr(config.look, field_name) for field_name in SCAN_LOOK_FIELDS}
        return {
            "scanner": asdict(config.scanner),
            "look": look,
            "enable_subtractive": bool(config.enable_subtractive),
        }

    def _refresh_curve(self) -> None:
        if hasattr(self, 'quick_preview'):self.quick_preview.invalidate()
        if not hasattr(self, "curve_label"):
            return
        try:
            config = self._config_from_controls()
            image = self._draw_scan_curve(config)
            self.curve_photo = PhotoImage(image)
            self.curve_label.configure(image=self.curve_photo)
        except Exception:
            return

    def _draw_scan_curve(self, config: DarkroomConfig) -> Image.Image:
        width, height = 470, 360
        pad_l, pad_t, pad_r, pad_b = 54, 34, 20, 44
        x0, y0, x1, y1 = pad_l, pad_t, width - pad_r, height - pad_b
        image = Image.new("RGB", (width, height), (252, 250, 246))
        draw = ImageDraw.Draw(image)
        draw.rectangle((0, 0, width - 1, height - 1), fill=(252, 250, 246), outline=(222, 218, 208))
        draw.rectangle((x0, y0, x1, y1), outline=(90, 86, 78))
        for i in range(1, 5):
            x = x0 + (x1 - x0) * i / 5
            y = y0 + (y1 - y0) * i / 5
            draw.line((x, y0, x, y1), fill=(226, 222, 212))
            draw.line((x0, y, x1, y), fill=(226, 222, 212))

        if not bool(config.scanner.invert_transmission):
            raw_d = np.linspace(0.0, 1.0, 420, dtype=np.float32)
            positive_raw = np.repeat(raw_d[:, None, None], 3, axis=2)
            mapped = render_positive_transparency_scan(
                positive_raw,
                config.scanner,
                print_contrast=config.look.print_contrast,
                print_exposure_ev=config.look.print_exposure_ev,
            )[:, 0, :]
            input_max = 1.0
        else:
            raw_d = np.linspace(0.0, 2.6, 420, dtype=np.float32)
            positive_raw = np.repeat(raw_d[:, None, None], 3, axis=2)
            positive_raw = reconstruct_negative_channels(positive_raw, config.scanner)
            mapped = render_positive_scan(
                positive_raw,
                config.scanner,
                print_contrast=config.look.print_contrast,
                print_exposure_ev=config.look.print_exposure_ev,
            )[:, 0, :]
            input_max = 2.6
        if config.scanner.scan_normalize:
            curve_image = np.repeat(mapped[None, :, :], 12, axis=0)
            mapped = normalize_scan_rgb(
                curve_image,
                black_percentile=config.scanner.scan_black_percentile,
                white_percentile=config.scanner.scan_white_percentile,
                strength=config.scanner.scan_normalize_strength,
                mode=config.scanner.scan_normalize_mode,
            )[0]

        colors = ((220, 70, 70), (70, 170, 85), (70, 110, 220))
        for channel, color in enumerate(colors):
            xs = x0 + raw_d / input_max * (x1 - x0)
            ys = y1 - np.clip(mapped[:, channel], 0.0, 1.0) * (y1 - y0)
            points = [(int(round(x)), int(round(y))) for x, y in zip(xs, ys)]
            draw.line(points, fill=color, width=3)

        title = (
            "direct transmission"
            if not config.scanner.invert_transmission
            else f"inverted, mapping={config.scanner.print_mapping_mode}"
        )
        draw.text((x0, 12), f"{title}, norm={config.scanner.scan_normalize_mode}", fill=(42, 38, 34))
        draw.text(
            (x0, height - 29),
            (
                "transmission"
                if not config.scanner.invert_transmission
                else "raw positive density"
            ),
            fill=(70, 66, 58),
        )
        draw.text((12, y0 - 4), "positive", fill=(70, 66, 58))
        return image

    def _save_user_preset(self) -> None:
        config = self._config_from_controls()
        initial = safe_preset_stem(self.preset_name.get()) or "custom_scan"
        name = text_dialog.askstring(
            local_text("保存扫描预设", "Save Scan Preset"),
            local_text("请输入扫描预设文件名（建议英文、数字、下划线）：", "Enter a scan preset filename (letters, numbers, and underscores recommended):"),
            parent=self.root,
            initialvalue=initial,
        )
        if not name:
            return
        stem = safe_preset_stem(name)
        if not stem:
            message_box.showerror(local_text("无法保存", "Cannot Save"), local_text("预设文件名不能为空，也不能只包含特殊字符。", "The preset filename cannot be empty or contain only special characters."), parent=self.root)
            return
        path = USER_SCANNER_PRESET_DIR / f"{stem}.json"
        existing = scanner_preset_path(stem)
        if existing.exists():
            if existing.parent == SCANNER_PRESET_DIR and not path.exists():
                detail = local_text(
                    f"{stem}.json 是内置扫描预设。保存后会创建同名用户扫描预设，并在 GUI/CLI 中优先使用。",
                    f"{stem}.json is built in. Saving creates a same-name user scan preset that takes precedence in the GUI and CLI.",
                )
            else:
                detail = local_text(f"{path.name} 已存在。", f"{path.name} already exists.")
            if not message_box.askyesno(local_text("覆盖扫描预设", "Overwrite Scan Preset"), f"{detail}\n{local_text('是否继续？', 'Continue?')}", parent=self.root):
                return
        save_json(path, self._preset_payload(config))
        self.preset_name.set(stem)
        self._refresh_preset_choices()
        self.status.set(local_text(f"已保存用户扫描预设：{path}", f"Saved user scan preset: {path}"))

    def run(self) -> None:
        self.root.mainloop()


class PositiveScannerEditor(ScannerRenderEditor):
    """Positive-transparency scanner preset editor."""

    def __init__(self) -> None:
        super().__init__(interpretation="positive")


if __name__ == "__main__":
    ScannerRenderEditor().run()
