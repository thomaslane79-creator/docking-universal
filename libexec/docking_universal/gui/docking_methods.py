"""Catalog and read-only explanations shared by the method choosers."""

from __future__ import annotations

from dataclasses import dataclass
from sys import platform as HOST_PLATFORM
from typing import Callable

from .. import ad4_gpu
from ..services.gnina import find_gnina
from .explanations import ExplanationLabel
from .qt import QtCore, QtWidgets


@dataclass(frozen=True)
class DockingMethod:
    key: str
    label: str
    search: str
    receptor: str
    scoring: str
    use: str
    details: str = ""
    windows_label: str = ""
    available: Callable[[], bool] | None = None

    def display_label(self) -> str:
        return self.windows_label if HOST_PLATFORM == "win32" and self.windows_label else self.label

    def breakdown(self) -> str:
        return "\n".join((
            f"Search · {self.search}",
            f"Receptor · {self.receptor}",
            f"Scoring · {self.scoring}",
            f"Use for · {self.use}",
        ))


DOCKING_ENGINES = (
    DockingMethod(
        key="vina",
        label="AutoDock Vina",
        search="Random steps and local optimization sample ligand poses inside the box.",
        receptor="Fixed during docking.",
        scoring="Vina energy estimate (kcal/mol).",
        use="Routine docking into a defined pocket.",
        details="Supports flexible ligand macrocycles when Meeko can prepare them.",
    ),
    DockingMethod(
        key="qvinaw",
        label="QuickVina-W",
        search="Vina-family CPU search designed for wider boxes.",
        receptor="Fixed during docking.",
        scoring="Vina energy estimate (kcal/mol).",
        use="Searching a broad region or trying another search on the same pocket.",
        details="Uses a set of rigid ring conformers for large ligand rings.",
        windows_label="QuickVina-W (native Windows: 1 CPU worker)",
    ),
    DockingMethod(
        key="adgpu",
        label=ad4_gpu.ENGINE_LABEL,
        search="GPU genetic search with local optimization.",
        receptor="Fixed during docking.",
        scoring="AD4 energy from AutoGrid maps (kcal/mol).",
        use="AD4 comparisons on supported Apple Silicon Macs.",
        details="Requires AD4-compatible atom types and charges. Compare AD4 scores on their own scale.",
        available=lambda: ad4_gpu.available(),
    ),
)

SCREENING_ENGINES = (*DOCKING_ENGINES, DockingMethod(
    key="gnina",
    label="GNINA docking",
    search="Runs an independent ligand search in the approved box on the CPU.",
    receptor="Fixed during docking.",
    scoring="CNNscore ranks poses. Minimized affinity is reported separately.",
    use="Compare GNINA’s search with the usual Vina and GNINA workflow.",
    details="Requires a local GNINA executable. Available for exploratory screening protocols.",
    available=lambda: find_gnina() is not None,
))

POSE_RANKING_METHODS = (
    DockingMethod(
        key="gnina",
        label="Vina + GNINA (default)",
        search="Vina generates poses. GNINA reranks the saved coordinates.",
        receptor="The prepared receptor stays fixed.",
        scoring="GNINA CNNscore ranks pose plausibility.",
        use="Most Vina screens when GNINA is available.",
        details="CNNscore can reorder clusters and change the representative pose within a cluster.",
    ),
    DockingMethod(
        key="consensus",
        label="Vina + Boltz-2 + GNINA",
        search="Vina docks. Boltz-2 predicts more poses.",
        receptor="Vina keeps it fixed. Boltz-2 predicts its own structure.",
        scoring="GNINA CNNscore can promote the best Boltz-2 pose.",
        use="Ligands that may need a different receptor shape.",
        details=(
            "Boltz-2 predicts a complex for the leading Vina ligand state. GNINA scores each pose "
            "on its corresponding receptor. Requires local GNINA and a configured Boltz-2 runtime and model cache."
        ),
    ),
    DockingMethod(
        key="engine",
        label="Docking engine scores",
        search="The selected docking program generates the poses.",
        receptor="Follows the selected program's receptor settings.",
        scoring="The selected program's native docking score.",
        use="Engine-only comparisons or screening without GNINA.",
    ),
)


class MethodChooser(QtWidgets.QComboBox):
    """A regular combo box with structured help that follows the selected method."""

    def __init__(self, methods, guide_title, link_text, *, context=""):
        super().__init__()
        self._methods = {method.key: method for method in methods}
        self._context = context
        for method in self._methods.values():
            if method.available is None or method.available():
                self.addItem(method.display_label(), method.key)
                self.setItemData(self.count() - 1, method.breakdown(), QtCore.Qt.ItemDataRole.ToolTipRole)
        self.note = ExplanationLabel("", guide_title, "", link_text=link_text)
        self.currentIndexChanged.connect(self._refresh_note)
        self.model().dataChanged.connect(self._refresh_note)
        self._refresh_note()

    def _refresh_note(self, *_):
        selected = self._methods.get(self.currentData())
        breakdown = selected.breakdown() if selected else ""
        if selected and not self.model().item(self.currentIndex()).isEnabled():
            breakdown += "\nRequires a supported runtime or protocol."
        entries = []
        for method in self._methods.values():
            index = self.findData(method.key)
            if index < 0:
                continue
            label = method.display_label()
            if not self.model().item(index).isEnabled():
                label += " · unavailable with the current runtime or protocol"
            entry = f"{label}\n{method.breakdown()}"
            if method.details:
                entry += f"\n{method.details}"
            entries.append(entry)
        guide = "\n\n".join(filter(None, (*entries, self._context)))
        self.note.set_content(breakdown, guide)
        self.setToolTip(breakdown)
        self.setAccessibleDescription(breakdown)
