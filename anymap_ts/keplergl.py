"""KeplerGL map widget implementation.

KeplerGL is loaded via CDN since it's React-based and requires complex setup.
This implementation provides a Python wrapper with data management capabilities.
"""

from __future__ import annotations

import html as html_lib
import json
import math
import sys
import uuid
from pathlib import Path
from typing import Any

import traitlets

from .base import (
    MapWidget,
    _redact_calls,
    _redact_sensitive_mapping,
    _redact_url_secrets,
)
from .handles import LayerHandle
from .utils import gdf_to_geojson

# Path to bundled static assets
STATIC_DIR = Path(__file__).parent / "static"


class KeplerGLMap(MapWidget):
    """Interactive map widget using KeplerGL.

    KeplerGL is a powerful data visualization tool built on top of deck.gl.
    This class provides a Python interface for adding data and configuring
    the KeplerGL visualization.

    Note: KeplerGL is loaded from CDN due to its React-based architecture.

    Example:
        >>> from anymap_ts import KeplerGLMap
        >>> import pandas as pd
        >>> m = KeplerGLMap()
        >>> df = pd.DataFrame({
        ...     'lat': [37.7749, 37.8044],
        ...     'lng': [-122.4194, -122.2712],
        ...     'value': [100, 200]
        ... })
        >>> m.add_data(df, name='points')
        >>> m
    """

    # ESM module for frontend
    _esm = STATIC_DIR / "keplergl.js"

    _serialized_traits = ("config", "datasets", "read_only", "show_data_table")
    _secret_traits = ("mapbox_token",)

    # KeplerGL-specific traits
    config = traitlets.Dict({}).tag(sync=True)
    datasets = traitlets.Dict({}).tag(sync=True)
    read_only = traitlets.Bool(False).tag(sync=True)
    show_data_table = traitlets.Bool(True).tag(sync=True)
    active_filters: traitlets.List[Any] = traitlets.List([]).tag(sync=True)
    asset_base_url = traitlets.Unicode("").tag(sync=True)
    allow_custom_assets = traitlets.Bool(False).tag(sync=True)

    # Mapbox token for basemaps
    mapbox_token = traitlets.Unicode("").tag(sync=True)

    def __init__(
        self,
        center: tuple[float, float] = (-122.4, 37.8),
        zoom: float = 10.0,
        width: str = "100%",
        height: str = "600px",
        config: dict | None = None,
        read_only: bool = False,
        show_data_table: bool = True,
        mapbox_token: str | None = None,
        asset_base_url: str = "",
        allow_custom_assets: bool = False,
        **kwargs,
    ):
        """Initialize a KeplerGL map.

        Args:
            center: Map center as (longitude, latitude).
            zoom: Initial zoom level.
            width: Widget width as CSS string.
            height: Widget height as CSS string.
            config: KeplerGL configuration dict. Values in its mapState take
                precedence over the corresponding center and zoom arguments.
            read_only: Whether the UI is read-only.
            show_data_table: Whether to show the data table panel.
            mapbox_token: Mapbox access token for basemaps.
            **kwargs: Additional widget arguments.
        """
        import os

        if mapbox_token is None:
            mapbox_token = os.environ.get("MAPBOX_TOKEN", "")

        if asset_base_url:
            if not allow_custom_assets:
                raise ValueError(
                    "Passing a custom asset_base_url requires explicit opt-in "
                    "with allow_custom_assets=True. Custom mirrors must serve "
                    "the exact pinned files matching KeplerGL's SHA-384 SRI hashes."
                )
            from urllib.parse import urlsplit

            parsed_asset = urlsplit(asset_base_url)
            is_allowed_url = (
                parsed_asset.scheme == "https" and bool(parsed_asset.netloc)
            ) or (
                parsed_asset.scheme == "http"
                and parsed_asset.hostname in ("localhost", "127.0.0.1", "::1")
            )
            if not is_allowed_url:
                raise ValueError(
                    "asset_base_url must use https:// (or http://localhost / 127.0.0.1)."
                )

        super().__init__(
            center=list(center),
            zoom=zoom,
            width=width,
            height=height,
            config=config or {},
            read_only=read_only,
            show_data_table=show_data_table,
            mapbox_token=mapbox_token,
            asset_base_url=asset_base_url,
            allow_custom_assets=allow_custom_assets,
            **kwargs,
        )
        self.datasets = {}
        self._syncing_camera = False
        self._load_camera()
        self.observe(self._sync_camera, names=["config", "center", "zoom"])

    def _load_camera(self) -> None:
        """Initialize camera traits from a full or partial Kepler configuration."""
        state = self.config.get("config", self.config).get("mapState", {})
        self.center = [
            state.get("longitude", self.center[0]),
            state.get("latitude", self.center[1]),
        ]
        self.zoom = state.get("zoom", self.zoom)

    def _discard_commands(self, method: str) -> None:
        """Forget low-level commands superseded by a newer Python value."""
        if self._js_calls:
            self._js_calls = [
                call for call in self._js_calls if call["method"] != method
            ]

    def _discard_config_commands(self) -> None:
        """A complete replacement view also supersedes older camera commands."""
        self._discard_commands("setConfig")
        state = self.config.get("config", self.config).get("mapState", {})
        if {"longitude", "latitude", "zoom"}.issubset(state):
            self._discard_commands("flyTo")
        elif state:
            # A partial reset overrides only the supplied camera fields.
            for call in self._js_calls:
                if call["method"] == "flyTo":
                    kwargs = dict(call["kwargs"])
                    for key, arg in (
                        ("longitude", "lng"),
                        ("latitude", "lat"),
                        ("zoom", "zoom"),
                    ):
                        if key in state:
                            kwargs[arg] = state[key]
                    call["kwargs"] = kwargs

    def _sync_camera(self, change: dict) -> None:
        """Keep existing saved views consistent with direct trait assignments."""
        # A newer camera assignment supersedes explicit flyTo commands that
        # otherwise would run after the snapshot on display or export.
        if change["name"] == "config":
            # A camera write can itself replace the saved config. Invalidate
            # older replay commands even on that nested notification.
            self._discard_config_commands()
        if self._syncing_camera:
            return
        if change["name"] in ("center", "zoom"):
            self._discard_commands("flyTo")
        self._syncing_camera = True
        try:
            if change["name"] == "config":
                self._load_camera()
                return
            config = dict(self.config.get("config", self.config))
            if "mapState" in config:
                config["mapState"] = {
                    **config["mapState"],
                    "longitude": self.center[0],
                    "latitude": self.center[1],
                    "zoom": self.zoom,
                }
                self.config = (
                    {**self.config, "config": config}
                    if "config" in self.config
                    else config
                )
        finally:
            self._syncing_camera = False

    # -------------------------------------------------------------------------
    # Data Methods
    # -------------------------------------------------------------------------

    def add_data(
        self,
        data: Any,
        name: str | None = None,
    ) -> LayerHandle:
        """Add data to the map.

        Args:
            data: Data to add (DataFrame, GeoDataFrame, records, dict, or file path).
            name: Dataset name/label.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the added dataset.
        """
        dataset_id = name or f"data_{uuid.uuid4().hex[:8]}"
        processed_data = self._process_data(data)

        self.datasets = {
            **self.datasets,
            dataset_id: {
                "info": {
                    "id": dataset_id,
                    "label": dataset_id,
                },
                "data": processed_data,
            },
        }
        return LayerHandle(self, dataset_id, resource_type="dataset")

    @staticmethod
    def _to_json_value(val: Any) -> Any:
        """Convert a DataFrame cell value to a JSON-serializable primitive."""
        if val is None or isinstance(val, (bool, int, str)):
            return val
        if isinstance(val, float):
            return val if math.isfinite(val) else None
        # pandas is optional. Its NA singleton has no truth value.
        if val is getattr(sys.modules.get("pandas"), "NA", None):
            return None
        if hasattr(val, "isoformat"):
            cls = getattr(val, "__class__", None)
            if cls is not None and cls.__name__ == "NaTType":
                return None
            try:
                return val.isoformat()
            except ValueError:
                return None
        if hasattr(val, "item") and callable(val.item):
            try:
                scalar = val.item()
                if isinstance(scalar, float) and not math.isfinite(scalar):
                    return None
                return scalar
            except Exception:
                pass
        try:
            if val != val:
                return None
        except Exception:
            pass
        if isinstance(val, (list, tuple)):
            return [KeplerGLMap._to_json_value(v) for v in val]
        if isinstance(val, dict):
            return {str(k): KeplerGLMap._to_json_value(v) for k, v in val.items()}
        return str(val)

    def _process_data(self, data: Any) -> dict | list[dict]:
        """Process data into KeplerGL format.

        Args:
            data: Input data.

        Returns:
            A Kepler dataset, a GeoJSON wrapper, or a list of records.
        """
        if isinstance(data, list):
            if not all(isinstance(row, dict) for row in data):
                raise ValueError("Expected a list of row dictionaries")
            cleaned_list: list[dict[str, Any]] = self._to_json_value(data)
            return cleaned_list

        # Handle DataFrame
        if hasattr(data, "to_dict"):
            # Check if it's a GeoDataFrame
            if hasattr(data, "geometry"):
                # Convert to GeoJSON for geometry columns
                geojson = gdf_to_geojson(data)
                return {
                    "type": "geojson",
                    "data": geojson,
                }
            else:
                # Regular DataFrame
                fields = []
                for col in data.columns:
                    dtype = str(data[col].dtype).lower()
                    if "int" in dtype:
                        field_type = "integer"
                    elif "float" in dtype:
                        field_type = "real"
                    elif "datetime" in dtype:
                        field_type = "timestamp"
                    elif "bool" in dtype:
                        field_type = "boolean"
                    else:
                        field_type = "string"

                    fields.append({"name": col, "type": field_type})

                # Convert rows to JSON-serializable Python primitives (handles
                # pandas.Timestamp, NaT/NaN, datetime, and numpy scalars).
                rows = [
                    [self._to_json_value(val) for val in row]
                    for row in data.itertuples(index=False, name=None)
                ]

                return {
                    "fields": fields,
                    "rows": rows,
                }

        # Handle GeoJSON and Kepler fields/rows datasets.
        if isinstance(data, dict):
            if "type" in data and data["type"] in [
                "FeatureCollection",
                "Feature",
                "Point",
                "LineString",
                "Polygon",
                "MultiPoint",
                "MultiLineString",
                "MultiPolygon",
                "GeometryCollection",
            ]:
                return {"type": "geojson", "data": self._to_json_value(data)}
            if isinstance(data.get("fields"), list) and isinstance(
                data.get("rows"), list
            ):
                cleaned_dict: dict[str, Any] = self._to_json_value(data)
                return cleaned_dict
            raise ValueError(
                "Expected GeoJSON or a dataset with fields and rows. "
                "For column-oriented dictionaries, use pd.DataFrame(columns)."
            )

        # Handle file path
        if isinstance(data, (str, Path)):
            path = Path(data)
            try:
                is_file = path.is_file()
            except OSError as exc:
                raise ValueError("Invalid dataset path") from exc
            if not is_file:
                raise ValueError(f"Dataset file does not exist: {path}")
            if path.suffix.lower() in [".geojson", ".json"]:
                with open(path) as f:
                    geojson = json.load(f)
                if not isinstance(geojson, (dict, list)):
                    raise ValueError("Expected a JSON object or list of records")
                return self._process_data(geojson)
            elif path.suffix.lower() == ".csv":
                try:
                    import pandas as pd
                except ImportError as exc:
                    raise ImportError(
                        "pandas is required to load CSV files. "
                        "Install with: pip install pandas"
                    ) from exc
                return self._process_data(pd.read_csv(path))

            raise ValueError(
                f"Unsupported dataset file type {path.suffix!r}, expected CSV or JSON"
            )

        raise TypeError("Unsupported Kepler.gl dataset")

    def remove_data(self, name: str) -> None:
        """Remove a dataset.

        Args:
            name: Dataset name to remove.
        """
        did = str(name)
        if did in self.datasets:
            datasets = dict(self.datasets)
            del datasets[did]
            self.datasets = datasets

    # -------------------------------------------------------------------------
    # Configuration Methods
    # -------------------------------------------------------------------------

    def set_config(self, config: dict) -> None:
        """Replace the KeplerGL configuration.

        This replaces existing layers and filters. Add new ones afterward.
        A raw call_js_method only updates JavaScript, so a later Python
        config update replaces its effects, including when a camera change
        updates the saved map state.

        Args:
            config: Configuration dict.
        """
        # An explicit replacement clears even JS-only layer/filter edits.
        self._discard_commands("addLayer")
        self._discard_commands("addFilter")
        if self.config == config:
            self._discard_config_commands()
            self._call_js_method_ephemeral("setConfig", config=config)
        else:
            self.config = config

    def get_config(self) -> dict:
        """Get the current KeplerGL configuration.

        Returns:
            Configuration dict.
        """
        return self.config

    def save_config(self, filepath: str | Path) -> None:
        """Save configuration to a JSON file.

        Args:
            filepath: Path to save the configuration.
        """
        with open(filepath, "w") as f:
            json.dump(self.config, f, indent=2)

    def load_config(self, filepath: str | Path) -> None:
        """Load configuration from a JSON file.

        Args:
            filepath: Path to the configuration file.
        """
        with open(filepath) as f:
            config = json.load(f)
        self.set_config(config)

    # -------------------------------------------------------------------------
    # Filter Methods
    # -------------------------------------------------------------------------

    def _append_vis_item(self, key: str, item: dict) -> None:
        """Update either a plain config or a versioned Kepler.gl document."""
        wrapped = "config" in self.config
        config = dict(self.config.get("config", self.config))
        vis = dict(config.get("visState", {}))
        vis[key] = [*vis.get(key, []), item]
        config["visState"] = vis
        self.config = {**self.config, "config": config} if wrapped else config

    def add_filter(
        self,
        data_id: str,
        field: str,
        filter_type: str = "range",
        value: Any | None = None,
    ) -> None:
        """Add a filter to the visualization.

        Args:
            data_id: Dataset ID to filter.
            field: Field name to filter on.
            filter_type: Type of filter ('range', 'select', 'time').
            value: Filter value(s).
        """
        filter_config = {
            "dataId": [data_id],
            "name": [field],
            "type": filter_type,
        }
        if value is not None:
            filter_config["value"] = value

        self._append_vis_item("filters", filter_config)

    # -------------------------------------------------------------------------
    # Layer Methods
    # -------------------------------------------------------------------------

    def add_layer(
        self,
        layer_type: str,
        data_id: str,
        columns: dict[str, str],
        label: str | None = None,
        color: list[int] | None = None,
        vis_config: dict | None = None,
        *,
        name: str | None = None,
        **kwargs,
    ) -> LayerHandle:
        """Add a layer to the visualization.

        Args:
            layer_type: Layer type ('point', 'arc', 'line', 'hexagon', 'heatmap', etc.).
            data_id: Dataset ID for the layer.
            columns: Column mapping (e.g., {'lat': 'latitude', 'lng': 'longitude'}).
            label: Layer label (legacy alias for ``name``).
            color: Layer color as [r, g, b].
            vis_config: Visual configuration.
            name: Canonical layer label/name.
            **kwargs: Additional layer options.

        Returns:
            :class:`~anymap_ts.handles.LayerHandle` for the added layer.
        """
        if name is not None and label is not None:
            raise ValueError("Pass either 'name' or 'label', not both")
        explicit_label = name if name is not None else label
        resolved_label = explicit_label or f"{layer_type}_layer"

        # Ensure each visualization layer has a unique ID separate from its display label.
        inner_cfg = self.config.get("config", self.config)
        existing_vis = (
            inner_cfg.get("visState", {}) if isinstance(inner_cfg, dict) else {}
        )
        existing_ids = {
            lyr.get("id")
            for lyr in (
                existing_vis.get("layers", []) if isinstance(existing_vis, dict) else []
            )
            if isinstance(lyr, dict) and lyr.get("id")
        } | set(self.datasets.keys())
        if explicit_label is not None and explicit_label not in existing_ids:
            layer_id = explicit_label
        else:
            prefix = explicit_label or f"{layer_type}_layer"
            layer_id = self._next_id(prefix, sep="_")
            while layer_id in existing_ids:
                layer_id = self._next_id(prefix, sep="_")

        layer_config: dict[str, Any] = {
            "id": layer_id,
            "type": layer_type,
            "config": {
                "dataId": str(data_id),
                "label": resolved_label,
                "columns": columns,
                "isVisible": True,
            },
        }
        if color:
            layer_config["config"]["color"] = color
        if vis_config:
            layer_config["config"]["visConfig"] = vis_config

        layer_config["config"].update(kwargs)

        self._append_vis_item("layers", layer_config)
        return LayerHandle(self, layer_id, resource_type="kepler_layer")

    def _remove_kepler_layer(self, layer_id: str, *, exact_only: bool = False) -> None:
        """Remove a single visualization layer from ``config.visState.layers``."""
        lid = str(layer_id)
        wrapped = "config" in self.config
        config = dict(self.config.get("config", self.config))
        vis = dict(config.get("visState", {}))
        existing_layers = list(vis.get("layers", []))
        # Prefer exact ID match so removing one layer never deletes others sharing a label.
        has_id_match = any(
            isinstance(lyr, dict) and lyr.get("id") == lid for lyr in existing_layers
        )
        if has_id_match or exact_only:
            remaining = [
                lyr
                for lyr in existing_layers
                if not (isinstance(lyr, dict) and lyr.get("id") == lid)
            ]
        else:
            remaining = [
                lyr
                for lyr in existing_layers
                if not (
                    isinstance(lyr, dict)
                    and isinstance(lyr.get("config"), dict)
                    and lyr["config"].get("label") == lid
                )
            ]
        if len(remaining) != len(existing_layers):
            vis["layers"] = remaining
            config["visState"] = vis
            self.config = {**self.config, "config": config} if wrapped else config

    def remove_layer(self, layer_id: str) -> None:
        """Remove a dataset or visualization layer by ID/label."""
        lid = str(layer_id)
        if lid in self.datasets:
            self.remove_data(lid)
            return
        self._remove_kepler_layer(lid)

    # -------------------------------------------------------------------------
    # View Methods
    # -------------------------------------------------------------------------

    def fly_to(
        self,
        lng: float,
        lat: float,
        zoom: float | None = None,
        duration: int = 0,
    ) -> None:
        """Move the camera immediately without animation.

        Args:
            lng: Target longitude.
            lat: Target latitude.
            zoom: Target zoom level.
        """
        level = self.zoom if zoom is None else zoom
        if self.center == [lng, lat] and self.zoom == level:
            # Equal assignments do not notify trait observers, but a direct
            # JS command may have moved the live view away from these traits.
            self._discard_commands("flyTo")
            self._call_js_method_ephemeral("flyTo", lng=lng, lat=lat, zoom=level)
            return
        with self.hold_sync():
            self.center = [lng, lat]
            self.zoom = level

    # -------------------------------------------------------------------------
    # HTML Export
    # -------------------------------------------------------------------------

    def _generate_html_template(self) -> str:
        """Generate standalone HTML for KeplerGL."""
        return self._generate_bundle_html(
            {
                "center": self.center,
                "zoom": self.zoom,
                "config": _redact_sensitive_mapping(dict(self.config)),
                "datasets": self.datasets,
                "read_only": self.read_only,
                "show_data_table": self.show_data_table,
                "asset_base_url": _redact_url_secrets(self.asset_base_url),
                "allow_custom_assets": self.allow_custom_assets,
                # The dataset snapshot already contains all current rows.
                # Never export old copies or data the user removed.
                "js_calls": _redact_calls(
                    [
                        call
                        for call in self._get_export_js_calls()
                        if call["method"] not in ("addData", "removeData")
                    ]
                ),
            }
        )

    def _repr_html_(self) -> str:
        """Embed the map in HTML-only frontends.

        Each display embeds all current rows and, by default, the renderer
        bundle. For large maps, save one HTML file and link to it instead.
        """
        doc = html_lib.escape(self.to_html() or "", quote=True)
        width = html_lib.escape(self.width, quote=True)
        height = html_lib.escape(self.height, quote=True)
        return (
            f'<iframe title="Kepler.gl map" srcdoc="{doc}" '
            f'width="{width}" height="{height}" frameborder="0"></iframe>'
        )
