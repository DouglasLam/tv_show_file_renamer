import sys
import os
import re
import requests
from PyQt5 import QtWidgets, QtCore, QtGui
from natsort import natsorted

# --- Helpers ---
VIDEO_EXTS = ('.mp4', '.mkv', '.avi', '.mov')


def clean_name(name):
    return re.sub(r'[<>:"/\\|?*]', '', name)


def safe_rename(old_path, new_path):
    base, ext = os.path.splitext(new_path)
    counter = 1
    candidate = new_path

    while os.path.exists(candidate):
        candidate = f"{base} ({counter}){ext}"
        counter += 1

    os.rename(old_path, candidate)


def extract_season_episode(filename):
    patterns = [
        (r'[sS](\d+)[eE](\d+)', 1.0),   # strong
        (r'(\d+)[xX](\d+)', 0.9),       # strong
    ]

    for p, score in patterns:
        match = re.search(p, filename)
        if match:
            return int(match.group(1)), int(match.group(2)), score

    # fallback episode-only
    ep_match = re.search(r'[eE]p?(\d+)', filename)
    if ep_match:
        return None, int(ep_match.group(1)), 0.5

    return None, None, 0.0


# --- TVMaze API ---
def search_shows(query):
    url = f"https://api.tvmaze.com/search/shows?q={query}"
    return requests.get(url).json()


def get_episodes(show_id):
    url = f"https://api.tvmaze.com/shows/{show_id}/episodes"
    return requests.get(url).json()


class RenameApp(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("TV Show File Renamer")
        self.resize(1000, 650)
        self.setAcceptDrops(True)

        self.layout = QtWidgets.QVBoxLayout(self)

        # --- Search row ---
        search_layout = QtWidgets.QHBoxLayout()
        self.search_box = QtWidgets.QLineEdit()
        self.search_btn = QtWidgets.QPushButton("Search")
        self.search_btn.clicked.connect(self.perform_search)
        search_layout.addWidget(self.search_box)
        search_layout.addWidget(self.search_btn)
        self.layout.addLayout(search_layout)

        # --- Show dropdown ---
        self.show_dropdown = QtWidgets.QComboBox()
        self.layout.addWidget(self.show_dropdown)

        # --- Season dropdown ---
        self.season_dropdown = QtWidgets.QComboBox()
        self.layout.addWidget(self.season_dropdown)

        # --- Load files ---
        self.load_btn = QtWidgets.QPushButton("Load Files")
        self.load_btn.clicked.connect(self.load_files)
        self.layout.addWidget(self.load_btn)

        # --- Table ---
        self.table = QtWidgets.QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["File", "Episode"])
        self.layout.addWidget(self.table)

        # --- Rename button ---
        self.rename_btn = QtWidgets.QPushButton("Rename Files")
        self.rename_btn.clicked.connect(self.preview_rename)
        self.layout.addWidget(self.rename_btn)

        self.shows = []
        self.episodes = []
        self.files = []

    # --- Drag & Drop ---
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.accept()
        else:
            event.ignore()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls()]
        paths = [p for p in paths if p.lower().endswith(VIDEO_EXTS)]
        self.files = natsorted(paths)
        self.populate_table()

    def perform_search(self):
        query = self.search_box.text()
        results = search_shows(query)

        self.show_dropdown.clear()
        self.shows = results

        for item in results:
            show = item['show']
            name = show['name']
            premiered = show.get('premiered', 'Unknown')
            self.show_dropdown.addItem(f"{name} ({premiered})")

        self.show_dropdown.currentIndexChanged.connect(self.load_seasons)

    def load_seasons(self):
        index = self.show_dropdown.currentIndex()
        if index < 0:
            return

        show_id = self.shows[index]['show']['id']
        self.episodes = get_episodes(show_id)

        seasons = sorted(set(ep['season'] for ep in self.episodes))
        self.season_dropdown.clear()

        for s in seasons:
            self.season_dropdown.addItem(f"Season {s}", s)

        self.season_dropdown.currentIndexChanged.connect(self.populate_table)

    def load_files(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, "Select Files")

        if not paths:
            folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Select Folder")
            if folder:
                paths = [
                    os.path.join(folder, f)
                    for f in os.listdir(folder)
                    if f.lower().endswith(VIDEO_EXTS)
                ]

        else:
            paths = [p for p in paths if p.lower().endswith(VIDEO_EXTS)]

        self.files = natsorted(paths)
        self.populate_table()

    def populate_table(self):
        if not self.files or not self.episodes:
            return

        self.table.setRowCount(len(self.files))

        for i, file in enumerate(self.files):
            filename = os.path.basename(file)
            file_item = QtWidgets.QTableWidgetItem(filename)
            self.table.setItem(i, 0, file_item)

            combo = QtWidgets.QComboBox()

            detected_season, detected_ep, confidence = extract_season_episode(filename)

            if detected_season:
                eps = [ep for ep in self.episodes if ep['season'] == detected_season]
            else:
                season = self.season_dropdown.currentData()
                eps = [ep for ep in self.episodes if ep['season'] == season]

            for ep in eps:
                combo.addItem(f"S{ep['season']:02d}E{ep['number']:02d} - {ep['name']}", ep)

            matched = False
            if detected_ep:
                for idx, ep in enumerate(eps):
                    if ep['number'] == detected_ep:
                        combo.setCurrentIndex(idx)
                        matched = True
                        break

            if not matched and i < len(eps):
                combo.setCurrentIndex(i)

            self.table.setCellWidget(i, 1, combo)

            # --- Confidence coloring ---
            if confidence >= 0.9:
                color = QtGui.QColor(200, 255, 200)  # green
            elif confidence >= 0.5:
                color = QtGui.QColor(255, 255, 200)  # yellow
            else:
                color = QtGui.QColor(255, 200, 200)  # red

            file_item.setBackground(color)

        # Warning for mismatch
        total_eps = len(set((ep['season'], ep['number']) for ep in self.episodes))
        if len(self.files) > total_eps:
            QtWidgets.QMessageBox.warning(self, "Warning", "More files than available episodes. Check assignments.")

    def preview_rename(self):
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle("Preview Rename")
        layout = QtWidgets.QVBoxLayout(dialog)

        text = QtWidgets.QTextEdit()
        text.setReadOnly(True)

        index = self.show_dropdown.currentIndex()
        show_name = clean_name(self.shows[index]['show']['name'])

        preview_lines = []

        for i in range(self.table.rowCount()):
            file = self.files[i]
            combo = self.table.cellWidget(i, 1)
            ep = combo.currentData()

            season = ep['season']
            number = ep['number']
            name = clean_name(ep['name'])

            new_name = f"{show_name} - S{season:02d}E{number:02d} - {name}{os.path.splitext(file)[1]}"
            preview_lines.append(f"{os.path.basename(file)} -> {new_name}")

        text.setText("\n".join(preview_lines))
        layout.addWidget(text)

        btn_layout = QtWidgets.QHBoxLayout()
        cancel = QtWidgets.QPushButton("Cancel")
        confirm = QtWidgets.QPushButton("Perform Rename")

        cancel.clicked.connect(dialog.close)
        confirm.clicked.connect(lambda: self.perform_rename(dialog))

        btn_layout.addWidget(cancel)
        btn_layout.addWidget(confirm)
        layout.addLayout(btn_layout)

        dialog.exec_()

    def perform_rename(self, dialog):
        index = self.show_dropdown.currentIndex()
        show_name = clean_name(self.shows[index]['show']['name'])

        for i in range(self.table.rowCount()):
            old_path = self.files[i]
            combo = self.table.cellWidget(i, 1)
            ep = combo.currentData()

            season = ep['season']
            number = ep['number']
            name = clean_name(ep['name'])

            new_name = f"{show_name} - S{season:02d}E{number:02d} - {name}{os.path.splitext(old_path)[1]}"
            new_path = os.path.join(os.path.dirname(old_path), new_name)

            safe_rename(old_path, new_path)

        dialog.close()
        QtWidgets.QMessageBox.information(self, "Done", "Files renamed successfully!")


if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    window = RenameApp()
    window.show()
    sys.exit(app.exec_())