"""Interactive PySide6 QGraphicsView vector renderer for Process Maps, Petri Nets, and Process Trees."""

from __future__ import annotations

import json
import math
from typing import Any, Dict, Iterator, List, Mapping, Optional, Tuple

from PySide6.QtCore import QIODevice, QPointF, QRectF, QSaveFile, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsView,
    QStyleOptionGraphicsItem,
    QWidget,
)

from bpic17_app.discovery import DiscoveryResult, GraphEdge, GraphNode


from bpic17_app.theme import DARK


PNG_PROVENANCE_KEY = "PM4Py Provenance"


def save_png_image(img: QImage, file_path: str) -> None:
    """Encode a detached image and atomically replace the requested PNG."""
    if img.isNull():
        raise ValueError("There is no graph image to export.")
    destination = QSaveFile(file_path)
    destination.setDirectWriteFallback(False)
    if not destination.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(f"Could not open the PNG destination: {destination.errorString()}")
    if not img.save(destination, "PNG"):
        reason = destination.errorString()
        destination.cancelWriting()
        raise OSError(f"Could not encode or write the PNG: {reason}")
    if not destination.commit():
        raise OSError(f"Could not replace the PNG: {destination.errorString()}")


def _graph_colors(item: QGraphicsItem) -> dict[str, str]:
    return getattr(item.scene(), "colors", DARK)


def _heat_color(heat: float, colors: dict[str, str]) -> QColor:
    weight = max(0.0, min(1.0, float(heat)))
    cold = QColor(colors["info"])
    hot = QColor(colors["warning"])
    return QColor.fromRgbF(
        cold.redF() + (hot.redF() - cold.redF()) * weight,
        cold.greenF() + (hot.greenF() - cold.greenF()) * weight,
        cold.blueF() + (hot.blueF() - cold.blueF()) * weight,
    )


class DraggableNodeItem(QGraphicsItem):
    """Interactive vector node supporting drag, selection, and dynamic edge updates."""

    def __init__(self, node: GraphNode, on_select=None, on_move=None) -> None:
        super().__init__()
        self.node = node
        self._on_select = on_select
        self._on_move = on_move
        self.edges: List["CurvedEdgeItem"] = []

        self.setPos(node.x, node.y)
        self.setZValue(2.0)
        self.setFlags(
            QGraphicsItem.ItemIsMovable
            | QGraphicsItem.ItemIsSelectable
            | QGraphicsItem.ItemSendsGeometryChanges
        )
        self.setToolTip(node.detail or node.label)

        if node.initial_tokens or node.final_tokens:
            size = max(62.0, 23.0 + 7.0 * len(str(max(node.initial_tokens, node.final_tokens))))
            self._w, self._h = size, size
        elif node.kind in ("start", "end", "place"):
            self._w, self._h = 44.0, 44.0
        elif node.kind == "tau":
            self._w, self._h = 34.0, 34.0
        elif node.kind == "operator":
            self._w, self._h = 56.0, 38.0
        else:
            est_w = max(130.0, min(220.0, len(node.label) * 7.6 + 26.0))
            self._w, self._h = est_w, 50.0 if node.subtitle else 40.0

    def boundingRect(self) -> QRectF:
        return QRectF(-self._w / 2.0 - 4, -self._h / 2.0 - 4, self._w + 8, self._h + 8)

    def half_size(self) -> Tuple[float, float]:
        return self._w / 2.0, self._h / 2.0

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: Optional[QWidget] = None,
    ) -> None:
        rect = QRectF(-self._w / 2.0, -self._h / 2.0, self._w, self._h)
        selected = self.isSelected()
        colors = _graph_colors(self)
        kind = self.node.kind

        if self.node.initial_tokens or self.node.final_tokens:
            painter.setBrush(QBrush(QColor(colors["elevated"])))
            painter.setPen(QPen(QColor(colors["info"] if selected else colors["secondary"]), 2))
            painter.drawEllipse(rect)
            painter.setFont(QFont("Segoe UI", 9, QFont.Bold))
            for offset, prefix, count, token in (
                (-10, "I", self.node.initial_tokens, "success"),
                (10, "F", self.node.final_tokens, "danger"),
            ):
                if count:
                    y = offset if self.node.initial_tokens and self.node.final_tokens else 0
                    painter.setPen(QColor(colors[token]))
                    painter.drawText(rect.translated(0, y), Qt.AlignCenter, f"{prefix}: {count}")
            return

        if kind in ("start", "end", "place"):
            fill = (
                QColor(colors["selected"])
                if kind == "start"
                else (QColor(colors["selected"]) if kind == "end" else QColor(colors["elevated"]))
            )
            border = (
                QColor(colors["info"])
                if selected
                else (
                    QColor(colors["success"])
                    if kind == "start"
                    else (QColor(colors["danger"]) if kind == "end" else QColor(colors["secondary"]))
                )
            )
            painter.setBrush(QBrush(fill))
            painter.setPen(QPen(border, 2.5 if selected else 1.8))
            painter.drawEllipse(rect)
            if self.node.label:
                painter.setPen(QColor(colors["text"]))
                painter.setFont(QFont("Segoe UI", 8, QFont.Bold))
                painter.drawText(rect, Qt.AlignCenter, self.node.label)
            elif kind == "place":
                # Small dot center for clarity
                painter.setBrush(QBrush(QColor(colors["strong"])))
                painter.setPen(Qt.NoPen)
                painter.drawEllipse(QPointF(0, 0), 3.0, 3.0)
            return

        if kind == "tau":
            painter.setBrush(QBrush(QColor(colors["input"])))
            painter.setPen(QPen(QColor(colors["info"]) if selected else QColor(colors["muted"]), 2.0))
            painter.drawRoundedRect(rect, 4, 4)
            painter.setPen(QColor(colors["secondary"]))
            painter.setFont(QFont("Segoe UI", 10, QFont.Bold))
            painter.drawText(rect, Qt.AlignCenter, "τ")
            return

        if kind == "operator":
            painter.setBrush(QBrush(QColor(colors["selected"])))
            painter.setPen(QPen(QColor(colors["info"]) if selected else QColor(colors["periwinkle"]), 2.0))
            painter.drawRoundedRect(rect, 10, 10)
            painter.setPen(QColor(colors["text"]))
            painter.setFont(QFont("Segoe UI", 11, QFont.Bold))
            painter.drawText(rect, Qt.AlignCenter, self.node.label)
            return

        # Activity / Transition card
        base_color = QColor(colors["elevated"])
        if self.node.heat > 0.65:
            base_color = QColor(colors["selected"])
        border_col = QColor(colors["info"]) if selected else _heat_color(self.node.heat, colors)
        painter.setBrush(QBrush(base_color))
        painter.setPen(QPen(border_col, 2.5 if selected else 1.6))
        painter.drawRoundedRect(rect, 8, 8)

        painter.setPen(QColor(colors["text"]))
        painter.setFont(QFont("Segoe UI", 9, QFont.DemiBold))
        if self.node.subtitle:
            top_r = QRectF(rect.left() + 6, rect.top() + 4, rect.width() - 12, 22)
            bot_r = QRectF(rect.left() + 6, rect.top() + 26, rect.width() - 12, 18)
            painter.drawText(top_r, Qt.AlignCenter | Qt.TextSingleLine, self.node.label)
            painter.setPen(QColor(colors["info"]))
            painter.setFont(QFont("Segoe UI", 8))
            painter.drawText(bot_r, Qt.AlignCenter | Qt.TextSingleLine, self.node.subtitle)
        else:
            painter.drawText(
                rect.adjusted(6, 2, -6, -2),
                Qt.AlignCenter | Qt.TextWordWrap,
                self.node.label,
            )

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):
        if change == QGraphicsItem.ItemPositionHasChanged:
            for e in self.edges:
                e.update_geometry()
            if self._on_move:
                self._on_move()
        elif change == QGraphicsItem.ItemSelectedHasChanged:
            is_sel = bool(value)
            for e in self.edges:
                e.set_highlighted(is_sel)
            if is_sel and self._on_select:
                self._on_select(self.node.detail or self.node.label)
        return super().itemChange(change, value)


class CurvedEdgeItem(QGraphicsPathItem):
    """Curved cubic Bezier edge with arrowhead, midpoint label, and hover/highlight styling."""

    def __init__(
        self,
        edge: GraphEdge,
        src_item: DraggableNodeItem,
        tgt_item: DraggableNodeItem,
        curve_offset: float = 0.0,
        on_select=None,
    ) -> None:
        super().__init__()
        self.edge = edge
        self.src_item = src_item
        self.tgt_item = tgt_item
        self.curve_offset = curve_offset
        self._on_select = on_select
        self._highlighted = False
        self._arrow_poly = QPolygonF()
        self._label_pos = QPointF()
        self._label_font = QFont("Segoe UI", 8, QFont.DemiBold)
        metrics = QFontMetricsF(self._label_font)
        self._label_width = metrics.horizontalAdvance(edge.label) + 10
        self._label_height = metrics.height() + 4

        self.setZValue(1.0)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setToolTip(edge.detail or edge.label)

        src_item.edges.append(self)
        if tgt_item is not src_item:
            tgt_item.edges.append(self)

        self.update_geometry()

    def set_highlighted(self, highlighted: bool) -> None:
        self._highlighted = highlighted
        self.setZValue(3.0 if highlighted else 1.0)
        self.update()

    @staticmethod
    def _clip_to_box(center: QPointF, target: QPointF, hw: float, hh: float) -> QPointF:
        dx = target.x() - center.x()
        dy = target.y() - center.y()
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            return center
        sx = hw / abs(dx) if abs(dx) > 1e-6 else 1e9
        sy = hh / abs(dy) if abs(dy) > 1e-6 else 1e9
        t = min(sx, sy)
        return QPointF(center.x() + dx * t, center.y() + dy * t)

    def update_geometry(self) -> None:
        self.prepareGeometryChange()
        p1_c = self.src_item.pos()
        p2_c = self.tgt_item.pos()
        hw1, hh1 = self.src_item.half_size()
        hw2, hh2 = self.tgt_item.half_size()

        path = QPainterPath()
        if self.src_item is self.tgt_item:
            # Self-loop arc above node
            start = QPointF(p1_c.x() - hw1 * 0.35, p1_c.y() - hh1)
            end = QPointF(p1_c.x() + hw1 * 0.35, p1_c.y() - hh1)
            c1 = QPointF(p1_c.x() - hw1 * 0.8, p1_c.y() - hh1 - 56.0)
            c2 = QPointF(p1_c.x() + hw1 * 0.8, p1_c.y() - hh1 - 56.0)
            path.moveTo(start)
            path.cubicTo(c1, c2, end)
            self._label_pos = QPointF(p1_c.x(), p1_c.y() - hh1 - 42.0)
            tangent = end - c2
            tip = end
        else:
            dx = p2_c.x() - p1_c.x()
            dy = p2_c.y() - p1_c.y()
            dist = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / dist, dx / dist

            mid = QPointF((p1_c.x() + p2_c.x()) / 2.0, (p1_c.y() + p2_c.y()) / 2.0)
            # Subtle natural curve + explicit separation for bidirectional or back-edges
            offset = self.curve_offset
            if dx < -20.0 and abs(offset) < 1e-3:
                offset = -45.0

            ctrl = QPointF(mid.x() + nx * offset, mid.y() + ny * offset)
            start = self._clip_to_box(p1_c, ctrl, hw1 + 2.0, hh1 + 2.0)
            end = self._clip_to_box(p2_c, ctrl, hw2 + 4.0, hh2 + 4.0)

            path.moveTo(start)
            path.quadTo(ctrl, end)
            self._label_pos = path.pointAtPercent(0.5)
            tangent = end - ctrl
            tip = end

        self.setPath(path)

        # Compute arrowhead polygon
        ang = math.atan2(tangent.y(), tangent.x())
        arrow_len = 9.0
        arrow_ang = math.radians(26.0)
        p_left = QPointF(
            tip.x() - arrow_len * math.cos(ang - arrow_ang),
            tip.y() - arrow_len * math.sin(ang - arrow_ang),
        )
        p_right = QPointF(
            tip.x() - arrow_len * math.cos(ang + arrow_ang),
            tip.y() - arrow_len * math.sin(ang + arrow_ang),
        )
        self._arrow_poly = QPolygonF([tip, p_left, p_right])

    def boundingRect(self) -> QRectF:
        bounds = super().boundingRect().adjusted(-10, -10, 10, 10)
        return bounds.united(self._label_rect().adjusted(-1, -1, 1, 1)) if self.edge.label else bounds

    def _label_rect(self) -> QRectF:
        return QRectF(
            self._label_pos.x() - self._label_width / 2,
            self._label_pos.y() - self._label_height / 2,
            self._label_width,
            self._label_height,
        )

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: Optional[QWidget] = None,
    ) -> None:
        colors = _graph_colors(self)
        base_col = _heat_color(self.edge.heat, colors)
        if self._highlighted or self.isSelected():
            col = QColor(colors["text"])
            width = 3.2
        else:
            col = base_col
            width = 1.4 + self.edge.heat * 2.4

        painter.setPen(QPen(col, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(self.path())

        painter.setBrush(QBrush(col))
        painter.setPen(Qt.NoPen)
        painter.drawPolygon(self._arrow_poly)

        if self.edge.label and (
            widget is None or self.isSelected() or self._highlighted
            or QStyleOptionGraphicsItem.levelOfDetailFromTransform(painter.worldTransform()) >= 0.45
        ):
            painter.setFont(self._label_font)
            pill = self._label_rect()
            painter.setBrush(QBrush(QColor(colors["input"])))
            painter.setPen(QPen(col, 1.0))
            painter.drawRoundedRect(pill, 4, 4)
            painter.setPen(QColor(colors["text"]))
            painter.drawText(pill, Qt.AlignCenter, self.edge.label)

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value):
        if change == QGraphicsItem.ItemSelectedHasChanged and bool(value):
            if self._on_select:
                self._on_select(self.edge.detail or self.edge.label)
        return super().itemChange(change, value)


class ProcessGraphView(QGraphicsView):
    """Interactive zoomable, pannable, draggable vector canvas for process models."""

    item_inspected = Signal(str)
    build_state_changed = Signal(bool)
    zoom_changed = Signal(float)
    BATCH_SIZE = 160
    BATCH_THRESHOLD = 640

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)

        self.setRenderHints(
            QPainter.Antialiasing
            | QPainter.TextAntialiasing
            | QPainter.SmoothPixmapTransform
        )
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("Process model graph")
        self.setAccessibleDescription("N and P inspect graph elements. Plus and minus zoom. Zero fits the model.")
        self.set_theme(DARK)

        self._node_items: Dict[str, DraggableNodeItem] = {}
        self._inspect_items: List[QGraphicsItem] = []
        self._inspect_index: Optional[int] = None
        self._graph_bounds: Optional[QRectF] = None
        self._build_items: Optional[Iterator[None]] = None
        self._build_timer = QTimer(self)
        self._build_timer.setSingleShot(True)
        self._build_timer.timeout.connect(self._build_batch)

    @property
    def is_building(self) -> bool:
        return self._build_items is not None

    @property
    def has_exportable_graph(self) -> bool:
        return bool(self._node_items) and not self.is_building

    def render_discovery(self, result: DiscoveryResult) -> None:
        self._build_timer.stop()
        self._build_items = None
        self._scene.clear()
        self._node_items.clear()
        self._inspect_items.clear()
        self._inspect_index = None
        self._invalidate_bounds()

        if not result.nodes:
            self._scene.setSceneRect(QRectF())
            self.build_state_changed.emit(False)
            return

        items = self._add_graph_items(result)
        if len(result.nodes) + len(result.edges) <= self.BATCH_THRESHOLD:
            for _ in items:
                pass
            self._complete_build()
        else:
            self._build_items = items
            self.build_state_changed.emit(True)
            self._build_timer.start(0)

    def _add_graph_items(self, result: DiscoveryResult) -> Iterator[None]:
        for node in result.nodes:
            item = DraggableNodeItem(
                node, on_select=self.item_inspected.emit, on_move=self._invalidate_bounds
            )
            self._scene.addItem(item)
            self._node_items[node.id] = item
            self._inspect_items.append(item)
            yield None

        edge_pairs = {(e.source, e.target) for e in result.edges}
        for edge in result.edges:
            src_item = self._node_items.get(edge.source)
            tgt_item = self._node_items.get(edge.target)
            if src_item is None or tgt_item is None:
                continue
            has_reverse = (edge.target, edge.source) in edge_pairs and edge.source != edge.target
            offset = 32.0 if has_reverse else 0.0
            e_item = CurvedEdgeItem(
                edge,
                src_item,
                tgt_item,
                curve_offset=offset,
                on_select=self.item_inspected.emit,
            )
            self._scene.addItem(e_item)
            self._inspect_items.append(e_item)
            yield None

    def _build_batch(self) -> None:
        if self._build_items is None:
            return
        try:
            for _ in range(self.BATCH_SIZE):
                next(self._build_items)
        except StopIteration:
            self._complete_build()
            return
        self._build_timer.start(0)

    def _complete_build(self) -> None:
        self._build_items = None
        self.fit_graph()
        if self.transform().m11() < 0.45 and self._graph_bounds is not None:
            self.resetTransform()
            self.scale(0.45, 0.45)
            first_node = next(iter(self._node_items.values()))
            start = first_node.pos()
            self.centerOn(start + (self._graph_bounds.center() - start) * 0.25)
            self.zoom_changed.emit(self.transform().m11())
        self.build_state_changed.emit(False)

    def _invalidate_bounds(self) -> None:
        self._graph_bounds = None

    def set_theme(self, colors: dict[str, str]) -> None:
        self._scene.colors = colors
        self.setBackgroundBrush(QColor(colors["input"]))
        self._scene.update()
        self.viewport().update()

    def zoom_by(self, factor: float) -> None:
        target = max(0.025, min(8.0, self.transform().m11() * factor))
        ratio = target / self.transform().m11()
        self.scale(ratio, ratio)
        self.zoom_changed.emit(target)

    def reset_zoom(self) -> None:
        self.zoom_by(1.0 / self.transform().m11())

    def find_activities(self, query: str) -> int:
        terms = [part.strip().casefold() for part in query.split(",") if part.strip()]
        matches = [
            item for item in self._node_items.values()
            if item.node.kind in {"transition", "activity", "leaf"}
            and any(term in item.node.label.casefold() for term in terms)
        ]
        self._scene.clearSelection()
        bounds = QRectF()
        for item in matches:
            item.setSelected(True)
            bounds = bounds.united(item.sceneBoundingRect())
        if matches:
            self.fitInView(bounds.adjusted(-42, -42, 42, 42), Qt.KeepAspectRatio)
            if self.transform().m11() > 1.35:
                self.zoom_by(1.35 / self.transform().m11())
            self.centerOn(bounds.center())
            self.zoom_changed.emit(self.transform().m11())
        return len(matches)

    def fit_graph(self) -> None:
        if self.is_building or not self._node_items:
            return
        if self._graph_bounds is None:
            self._graph_bounds = self._scene.itemsBoundingRect()
            self._scene.setSceneRect(self._graph_bounds.adjusted(-60, -60, 60, 60))
        self.fitInView(self._graph_bounds.adjusted(-28, -28, 28, 28), Qt.KeepAspectRatio)
        self.zoom_changed.emit(self.transform().m11())

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key in (Qt.Key_Plus, Qt.Key_Equal, Qt.Key_Minus):
            factor = 1.0 / 1.15 if key == Qt.Key_Minus else 1.15
            self.zoom_by(factor)
        elif key == Qt.Key_0:
            self.fit_graph()
        elif key in (Qt.Key_N, Qt.Key_P) and self._inspect_items and not self.is_building:
            direction = 1 if key == Qt.Key_N else -1
            start = self._inspect_index if self._inspect_index is not None else (-1 if direction > 0 else 0)
            self._inspect_index = (start + direction) % len(self._inspect_items)
            item = self._inspect_items[self._inspect_index]
            self._scene.clearSelection()
            item.setSelected(True)
            self.ensureVisible(item)
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def wheelEvent(self, event: QWheelEvent) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self.zoom_by(factor)

    def export_png(self, file_path: str) -> None:
        save_png_image(self.snapshot_png(), file_path)

    def snapshot_png(self, provenance: Optional[Mapping[str, Any]] = None) -> QImage:
        """Rasterize the current complete graph on the GUI thread."""
        if not self.has_exportable_graph:
            raise ValueError("Wait for a complete process model before exporting a PNG.")
        scene_bounds = self._graph_bounds or self._scene.itemsBoundingRect()
        if scene_bounds.isEmpty():
            raise ValueError("The process model has no drawable bounds.")
        bounds = scene_bounds.adjusted(-40, -40, 40, 40)
        scale = 2.0
        w = max(800, min(6000, int(bounds.width() * scale)))
        h = max(500, min(4000, int(bounds.height() * scale)))
        img = QImage(w, h, QImage.Format_ARGB32)
        if img.isNull():
            raise OSError("Could not allocate the graph image.")
        img.fill(QColor(self._scene.colors["input"]))
        painter = QPainter(img)
        if not painter.isActive():
            raise OSError("Could not start rendering the graph image.")
        try:
            painter.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
            self._scene.render(painter, QRectF(0, 0, w, h), bounds)
        finally:
            painter.end()
        if provenance is not None:
            img.setText(PNG_PROVENANCE_KEY, json.dumps(provenance, ensure_ascii=True))
        return img
