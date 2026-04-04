import sys
import os
import re
import json
import hashlib
import datetime
import requests
from PyQt5 import QtWidgets, QtCore, QtGui
from natsort import natsorted

# --- Helpers ---
VIDEO_EXTS = ('.mp4', '.mkv', '.avi', '.mov')

def clean_name(name):
    return re.sub(r'[<>:"/\\|?*]', '', name)

def compute_fast_hash(file_path, chunk_size=1024 * 1024):
    sha1 = hashlib.sha1()
    file_size = os.path.getsize(file_path)

    with open(file_path, 'rb') as f:
        # First chunk
        first_chunk = f.read(chunk_size)
        sha1.update(first_chunk)

        # Last chunk (if file is large enough)
        if file_size > chunk_size:
            f.seek(max(file_size - chunk_size, 0))
            last_chunk = f.read(chunk_size)
            sha1.update(last_chunk)

    return sha1.hexdigest()

def safe_rename(old_path, new_path):
    base, ext = os.path.splitext(new_path)
    counter = 1
    candidate = new_path

    while os.path.exists(candidate):
        candidate = f"{base} ({counter}){ext}"
        counter += 1

    os.rename(old_path, candidate)
    return candidate


def extract_season_episode(filename):
    patterns = [
        (r'[sS](\d+)[eE](\d+)', 1.0),
        (r'(\d+)[xX](\d+)', 0.9),
    ]

    for p, score in patterns:
        match = re.search(p, filename)
        if match:
            return int(match.group(1)), int(match.group(2)), score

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


def get_cast(show_id):
    url = f"https://api.tvmaze.com/shows/{show_id}/cast"
    try:
        data = requests.get(url).json()
        return [c['person']['name'] for c in data[:5]]
    except:
        return []


class RenameApp(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("TV Show File Renamer")
        self.resize(1250, 650)

        self.layout = QtWidgets.QVBoxLayout(self)

        # Main split layout (table + side panel)
        self.main_split = QtWidgets.QHBoxLayout()
        self.layout.addLayout(self.main_split)

        # --- Search row ---
        search_layout = QtWidgets.QHBoxLayout()

        self.search_label = QtWidgets.QLabel("Show Name:")
        self.search_box = QtWidgets.QLineEdit()
        self.search_btn = QtWidgets.QPushButton("Search")

        self.search_box.returnPressed.connect(self.perform_search)
        self.search_btn.clicked.connect(self.perform_search)
        self.search_btn.setStyleSheet("background-color: #007BFF; color: white; font-weight: bold;")

        search_layout.addWidget(self.search_label)
        search_layout.addWidget(self.search_box)
        search_layout.addWidget(self.search_btn)
        self.layout.addLayout(search_layout)

        # --- Show dropdown ---
        self.show_dropdown = QtWidgets.QComboBox()
        self.layout.addWidget(self.show_dropdown)

        # --- Season row ---
        season_layout = QtWidgets.QHBoxLayout()
        self.season_label = QtWidgets.QLabel("Season:")
        self.season_dropdown = QtWidgets.QComboBox()

        season_layout.addWidget(self.season_label)
        season_layout.addWidget(self.season_dropdown)
        self.layout.addLayout(season_layout)

        # --- Load inputs ---
        button_height = 40

        load_layout = QtWidgets.QVBoxLayout()
        load_layout.setSpacing(6)
        load_layout.setContentsMargins(0, 0, 0, 0)

        self.load_files_btn = QtWidgets.QPushButton("Load Files")
        self.load_folder_btn = QtWidgets.QPushButton("Load Folder")

        self.load_files_btn.clicked.connect(self.load_files_only)
        self.load_folder_btn.clicked.connect(self.load_folder_recursive)

        btn_style = "background-color: #007BFF; color: white; font-weight: bold;"
        self.load_files_btn.setStyleSheet(btn_style)
        self.load_folder_btn.setStyleSheet(btn_style)

        self.load_files_btn.setFixedHeight(button_height)
        self.load_folder_btn.setFixedHeight(button_height)
        self.load_files_btn.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)
        self.load_folder_btn.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)

        load_layout.addWidget(self.load_files_btn)
        load_layout.addWidget(self.load_folder_btn)

        # --- Bottom buttons layout ---
        bottom_layout = QtWidgets.QHBoxLayout()
        bottom_layout.setContentsMargins(0, 0, 0, 0)
        bottom_layout.setSpacing(12)
        bottom_layout.addLayout(load_layout)

        self.rename_btn = QtWidgets.QPushButton("Rename Files")
        self.rename_btn.clicked.connect(self.preview_rename)
        self.rename_btn.setStyleSheet("background-color: #28a745; color: white; font-weight: bold;")
        self.rename_btn.setFixedHeight(button_height * 2 + load_layout.spacing())
        self.rename_btn.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)

        bottom_layout.addWidget(self.rename_btn)

        self.restore_btn = QtWidgets.QPushButton("Restore from Log")
        self.restore_btn.clicked.connect(self.restore_from_log)
        self.restore_btn.setFixedHeight(button_height * 2 + load_layout.spacing())
        self.restore_btn.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)

        bottom_layout.addWidget(self.restore_btn)

        self.layout.addLayout(bottom_layout)

        # --- Table ---
        self.table = QtWidgets.QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["File", "Folder", "Size", "Episode", "New Name", "Selected"])
        # Wrap table in left container
        left_container = QtWidgets.QVBoxLayout()
        left_container.addWidget(self.table)

        # Right side info panel
        self.info_panel = QtWidgets.QTextEdit()
        self.info_panel.setReadOnly(True)
        self.info_panel.setMinimumWidth(300)

        # Add to split layout
        self.main_split.addLayout(left_container, 3)
        self.main_split.addWidget(self.info_panel, 1)



        self.shows = []
        self.episodes = []
        self.files = []
        self.base_folder = None
        self.row_widgets = []

        self.cancel_requested = False

    def perform_search(self):
        # Spinner effect
        self.search_btn.setEnabled(False)
        self.search_btn.setText("Searching...")
        query = self.search_box.text()
        QtWidgets.QApplication.processEvents()
        results = search_shows(query)

        self.show_dropdown.blockSignals(True)
        self.show_dropdown.clear()
        self.shows = results

        self.show_dropdown.addItem("Select show...")
        self.show_dropdown.model().item(0).setEnabled(False)

        for item in results:
            show = item['show']
            name = show['name']

            premiered = show.get('premiered')
            year = premiered.split('-')[0] if premiered else 'Unknown'

            cast = get_cast(show['id'])
            cast_str = ', '.join(cast) if cast else 'No cast info'

            display = f"{name} ({year}) - {cast_str}"
            self.show_dropdown.addItem(display)

        self.show_dropdown.setCurrentIndex(0)
        self.show_dropdown.blockSignals(False)

        self.show_dropdown.currentIndexChanged.connect(self.load_seasons)

        # Restore button state
        self.search_btn.setEnabled(True)
        self.search_btn.setText("Search")

    def load_seasons(self):
        # Clear side panel
        self.info_panel.clear()
        index = self.show_dropdown.currentIndex()
        if index <= 0:
            return

        show_id = self.shows[index - 1]['show']['id']
        self.episodes = get_episodes(show_id)

        # Build disc/folder summary
        self.build_disc_summary()

        seasons = sorted(set(ep['season'] for ep in self.episodes))
        self.season_dropdown.clear()

        for s in seasons:
            self.season_dropdown.addItem(f"Season {s}", s)

        self.season_dropdown.setCurrentIndex(0)
        self.season_dropdown.currentIndexChanged.connect(self.populate_table)

    def build_disc_summary(self):
        if not self.files:
            return

        summary = {}

        for file in self.files:
            folder = os.path.dirname(file)
            folder_name = os.path.basename(folder)

            summary.setdefault(folder_name, []).append(file)

        lines = []

        for folder in sorted(summary.keys()):
            files = summary[folder]
            lines.append(f"{folder} ({len(files)} files)")

        self.info_panel.setText("".join(lines))

    def load_files_only(self):
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, "Select Files")
        paths = [p for p in paths if p.lower().endswith(VIDEO_EXTS)]

        self.base_folder = None
        self.files = natsorted(paths)
        self.populate_table()

    def load_folder_recursive(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Select Folder")
        if not folder:
            return

        self.base_folder = folder
        paths = []

        for root, _, files in os.walk(folder):
            for f in files:
                full = os.path.join(root, f)
                if full.lower().endswith(VIDEO_EXTS):
                    paths.append(full)

        self.files = natsorted(paths)
        self.populate_table()

    def get_folder_display(self, file_path):
        folder = os.path.dirname(file_path)
        if self.base_folder:
            try:
                rel = os.path.relpath(folder, self.base_folder)
                return rel if rel != '.' else os.path.basename(folder)
            except:
                return folder
        return folder

    def build_new_name(self, file, ep, show_name):
        season = ep['season']
        number = ep['number']
        name = clean_name(ep['name'])
        ext = os.path.splitext(file)[1]

        return f"{show_name} - S{season:02d}E{number:02d} - {name}{ext}"

    def get_rename_checkbox(self, row):
        container = self.table.cellWidget(row, 4)
        if not container:
            return None
        return container.findChild(QtWidgets.QCheckBox)

    def select_all_rename(self):
        for row in self.row_widgets:
            row["checkbox"].setChecked(True)

    def deselect_all_rename(self):
        for row in self.row_widgets:
            row["checkbox"].setChecked(False)

    def set_row_faded(self, row_index, faded):
        for col in range(self.table.columnCount()):
            item = self.table.item(row_index, col)

            if item:
                if faded:
                    item.setForeground(QtGui.QBrush(QtGui.QColor(150, 150, 150)))
                else:
                    item.setForeground(QtWidgets.QApplication.palette().text().color())
                    # item.setForeground(QtGui.QBrush(QtGui.QColor(0, 0, 0)))

        # Also fade the combo box (Episode column)
        combo = self.table.cellWidget(row_index, 3)
        if combo:
            combo.setEnabled(not faded)

    def populate_table(self):
        if not self.files or not self.episodes:
            return

        self.table.setRowCount(len(self.files))
        self.row_widgets = []  # reset

        for i, file in enumerate(self.files):
            filename = os.path.basename(file)
            folder_display = self.get_folder_display(file)

            file_item = QtWidgets.QTableWidgetItem(filename)
            folder_item = QtWidgets.QTableWidgetItem(folder_display)

            # File size
            try:
                size_bytes = os.path.getsize(file)
                size_mb = size_bytes / (1024 * 1024)
                size_str = f"{size_mb:.2f} MB"
            except:
                size_str = "Unknown"

            size_item = QtWidgets.QTableWidgetItem(size_str)

            self.table.setItem(i, 0, file_item)
            self.table.setItem(i, 1, folder_item)
            self.table.setItem(i, 2, size_item)

            # Episode dropdown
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

            self.table.setCellWidget(i, 3, combo)

            # --- New Name column ---
            new_name_item = QtWidgets.QTableWidgetItem("")
            self.table.setItem(i, 4, new_name_item)

            # Checkbox (now column 5)
            checkbox = QtWidgets.QCheckBox()
            checkbox.setChecked(True)

            container = QtWidgets.QWidget()
            layout = QtWidgets.QHBoxLayout(container)
            layout.addWidget(checkbox)
            layout.setAlignment(QtCore.Qt.AlignCenter)
            layout.setContentsMargins(0, 0, 0, 0)

            self.table.setCellWidget(i, 5, container)

            # # Store references ✅
            row_data = {
                "file": file,
                "combo": combo,
                "checkbox": checkbox,
                "new_name_item": new_name_item
            }
            self.row_widgets.append(row_data)

            # Update name when combo changes
            combo.currentIndexChanged.connect(
                lambda _, r=row_data: self.update_new_name_for_row(r)
            )

            # Fade when checkbox toggled
            checkbox.stateChanged.connect(
                lambda state, row=i: self.set_row_faded(row, state == QtCore.Qt.Unchecked)
            )

            # Apply initial fade state
            self.set_row_faded(i, not checkbox.isChecked())


            # Color coding
            if confidence >= 0.9:
                color = QtGui.QColor(200, 255, 200)
            elif confidence >= 0.5:
                color = QtGui.QColor(255, 255, 200)
            else:
                color = QtGui.QColor(255, 200, 200)

            file_item.setBackground(color)
            folder_item.setBackground(color)

        self.table.resizeColumnsToContents()
        for row in self.row_widgets:
            self.update_new_name_for_row(row)            

    def preview_rename(self):
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle("Preview Rename")
        dialog.resize(900, 600)
        layout = QtWidgets.QVBoxLayout(dialog)

        text = QtWidgets.QTextEdit()
        text.setReadOnly(True)

        progress = QtWidgets.QProgressBar()
        progress.setValue(0)
        layout.addWidget(progress)

        index = self.show_dropdown.currentIndex()
        show_name = clean_name(self.shows[index - 1]['show']['name'])

        preview_lines = []

        for row in self.row_widgets:
            if not row["checkbox"].isChecked():
                continue
            file = row["file"]
            new_name = row["new_name_item"].text()

            preview_lines.append(f"{os.path.basename(file)} -> {new_name}")

        text.setText("\n".join(preview_lines))
        layout.addWidget(text)

        btn_layout = QtWidgets.QHBoxLayout()
        cancel = QtWidgets.QPushButton("Cancel")
        confirm = QtWidgets.QPushButton("Start Rename")
        stop_btn = QtWidgets.QPushButton("Stop")
        stop_btn.setEnabled(False)        

        cancel.clicked.connect(dialog.close)
        confirm.clicked.connect(lambda: self.perform_rename(dialog, text, progress, stop_btn))
        stop_btn.clicked.connect(self.request_cancel)


        btn_layout.addWidget(cancel)
        btn_layout.addWidget(confirm)
        btn_layout.addWidget(stop_btn)
        layout.addLayout(btn_layout)

        dialog.exec_()

    def request_cancel(self):
        self.cancel_requested = True

    def perform_rename(self, dialog, text, progress, stop_btn):
        self.cancel_requested = False
        stop_btn.setEnabled(True)

        index = self.show_dropdown.currentIndex()
        show_name = clean_name(self.shows[index - 1]['show']['name'])

        log_entries = []

        rows_to_process = [r for r in self.row_widgets if r["checkbox"].isChecked()]
        total = len(rows_to_process)

        if total == 0:
            QtWidgets.QMessageBox.warning(self, "Nothing to do", "No files selected.")
            return

        progress.setMaximum(total)

        for i, row in enumerate(rows_to_process, start=1):
            if self.cancel_requested:
                text.append("⚠ Operation cancelled by user.")
                break

            old_path = row["file"]
            new_name = row["new_name_item"].text()
            new_path = os.path.join(os.path.dirname(old_path), new_name)

            try:
                final_path = safe_rename(old_path, new_path)

                # 🚀 Fast hash
                sha1 = compute_fast_hash(final_path)

                log_entries.append({
                    "original_path": old_path,
                    "new_path": final_path,
                    "original_name": os.path.basename(old_path),
                    "new_name": os.path.basename(final_path),
                    "sha1": sha1
                })

                text.append(f"✔ Renamed: {os.path.basename(old_path)}")

            except Exception as e:
                text.append(f"✖ Failed: {os.path.basename(old_path)} ({e})")

            progress.setValue(i)
            QtWidgets.QApplication.processEvents()

        stop_btn.setEnabled(False)

        # Save log only if something happened
        if log_entries:
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            log_name = f"rename_log_{timestamp}.json"

            if self.base_folder:
                log_path = os.path.join(self.base_folder, log_name)
            else:
                log_path = os.path.join(os.getcwd(), log_name)

            with open(log_path, 'w', encoding='utf-8') as f:
                json.dump(log_entries, f, indent=2)

            text.append(f"\n📄 Log saved to: {log_path}")

        if not self.cancel_requested:
            QtWidgets.QMessageBox.information(self, "Done", "Rename process completed.")

    def restore_from_log(self):
        log_file, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Select Log File", filter="JSON Files (*.json)")
        if not log_file:
            return

        try:
            with open(log_file, 'r', encoding='utf-8') as f:
                entries = json.load(f)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, "Error", f"Failed to read log file:{e}")
            return

        errors = []
        hash_mismatches = []

        for entry in entries:
            try:
                current_path = entry.get("new_path")
                original_path = entry.get("original_path")
                expected_hash = entry.get("sha1")

                if not current_path or not original_path:
                    errors.append(f"Missing paths for entry: {entry}")
                    continue

                if not os.path.exists(current_path):
                    errors.append(f"File not found: {current_path}")
                    continue

                # Verify hash before restore
                actual_hash = compute_fast_hash(current_path)
                if expected_hash and actual_hash != expected_hash:
                    hash_mismatches.append(f"Hash mismatch: {os.path.basename(current_path)}")
                    continue

                safe_rename(current_path, original_path)

            except Exception as e:
                errors.append(str(e))

        messages = []

        if hash_mismatches:
            messages.append("Skipped due to hash mismatch:" + "".join(hash_mismatches[:10]))

        if errors:
            messages.append("Errors:" + "".join(errors[:10]))

        if messages:
            QtWidgets.QMessageBox.warning(self, "Restore Completed with Issues", "".join(messages))
        else:
            QtWidgets.QMessageBox.information(self, "Restore Complete", "All files restored successfully!")

        # Reload file list from folder after restore
        if self.base_folder:
            paths = []
            for root, _, files in os.walk(self.base_folder):
                for f in files:
                    full = os.path.join(root, f)
                    if full.lower().endswith(VIDEO_EXTS):
                        paths.append(full)
            self.files = natsorted(paths)
            self.populate_table()

    def update_new_name_for_row(self, row_data):
        index = self.show_dropdown.currentIndex()
        if index <= 0:
            return

        show_name = clean_name(self.shows[index - 1]['show']['name'])
        ep = row_data["combo"].currentData()

        if not ep:
            return

        new_name = self.build_new_name(row_data["file"], ep, show_name)
        row_data["new_name_item"].setText(new_name)

if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    window = RenameApp()
    window.show()
    sys.exit(app.exec_())
