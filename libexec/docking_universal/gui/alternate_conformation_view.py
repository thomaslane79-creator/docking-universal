"""Interactive view of deposited atom positions for receptor model review."""
from math import cos, sin, sqrt

from .qt import QtCore, QtGui, QtWidgets

COLORS = ('#187eb8', '#bd5724', '#8461ba', '#368366')


class AlternateConformationView(QtWidgets.QWidget):
    """A depth-sorted, rotatable atom overlay in the deposited coordinate frame."""

    def __init__(self, atoms, parent=None):
        super().__init__(parent)
        self.setObjectName('alternate_conformation_canvas')
        self.setMinimumSize(360, 250)
        self.setAccessibleName('Deposited conformation overlay')
        self.setMouseTracking(True)
        self._atoms = list(atoms)
        self._center = tuple(sum(a['xyz'][i] for a in atoms) / len(atoms) for i in range(3))
        self._radius = max(1., max(sqrt(sum((value - center)**2
            for value, center in zip(a['xyz'], self._center))) for a in atoms))
        locations = sorted({a['altloc'] for a in atoms if a['altloc']})
        self.colors = {'': '#687984'} if any(not a['altloc'] for a in atoms) else {}
        self.colors.update({alt: COLORS[i % len(COLORS)] for i, alt in enumerate(locations)})
        self._yaw = .4
        self._pitch = -.3
        self._last = None
        self._drawn = []

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), self.palette().base())
        yaw, pitch = self._yaw, self._pitch
        scale = .41 * min(self.width(), self.height()) / self._radius
        projected = []
        for atom in self._atoms:
            x, y, z = (value - center for value, center in zip(atom['xyz'], self._center))
            xx, zz = x*cos(yaw) + z*sin(yaw), z*cos(yaw) - x*sin(yaw)
            yy, depth = y*cos(pitch) - zz*sin(pitch), y*sin(pitch) + zz*cos(pitch)
            point = QtCore.QPointF(self.width()/2 + scale*xx, self.height()/2 - scale*yy)
            projected.append((depth, point, atom))
        self._drawn = sorted(projected, key=lambda row: row[0])
        for depth, point, atom in self._drawn:
            radius = 5.5 + 1.8 * depth / self._radius
            painter.setBrush(QtGui.QColor(self.colors[atom['altloc']]))
            painter.setPen(QtGui.QPen(QtGui.QColor('#243947'), .8))
            painter.drawEllipse(point, radius, radius)

    def mousePressEvent(self, event):
        if event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._last = event.position()

    def mouseReleaseEvent(self, event):
        self._last = None

    def mouseMoveEvent(self, event):
        if self._last is not None:
            delta = event.position() - self._last
            self._last = event.position()
            self._yaw += .012 * delta.x()
            self._pitch += .012 * delta.y()
            self.update()
            return
        for _, point, atom in reversed(self._drawn):
            delta = event.position() - point
            if delta.x()**2 + delta.y()**2 < 64:
                self.setToolTip(f"{atom['name']} · {atom['altloc'] or 'Shared'} · occupancy {atom['occupancy']:.2f}")
                return
        self.setToolTip('')
