"""
PyQt 主視窗與 UI 互動邏輯
修正 QCalendarWidget 禁用日期（disabled date）視覺無區隔，
並將圖檔選擇按鈕移除，改由點擊 DragDropLabel 直接啟動選檔。
"""

import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from application_dates import ApplicationDatesError, application_date_range

from PyQt6 import QtWidgets
from PyQt6.QtCore import QDate, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QTextCharFormat
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QApplication,
    QCalendarWidget,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config import HTML_CONTENT, LOC_COORDINATES, WEEKDAYS_ZH
from gis import get_coordinates_by_address
from map_bridge import MapBridge
from models import ApplicationResultRecord, DynamicApplyInfo
from threads import AsyncProcessThread, PreloadChiefDataThread, SeleniumThread

logger = logging.getLogger(__name__)


class ApplicationDatesThread(QThread):
    loaded = pyqtSignal(object, object)
    failed = pyqtSignal(str)

    def run(self):
        try:
            self.loaded.emit(*application_date_range())
        except ApplicationDatesError as exc:
            self.failed.emit(str(exc))


class DragDropLabel(QLabel):
    """自訂支援點擊與拖曳檔案進來的 QLabel 元件"""

    file_dropped = pyqtSignal(str)
    clicked = pyqtSignal()

    def __init__(self, text=""):
        super().__init__(text)
        self.setAcceptDrops(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            file_path = urls[0].toLocalFile()
            self.file_dropped.emit(file_path)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class GeocodeThread(QThread):
    """專門處理手動輸入地址轉經緯度的背景線程"""

    finished_signal = pyqtSignal(float, float)
    error_signal = pyqtSignal(str)

    def __init__(self, address: str):
        super().__init__()
        self.address = address

    def run(self):
        try:
            lat, lng = get_coordinates_by_address(self.address)
            self.finished_signal.emit(lat, lng)
        except Exception as e:
            self.error_signal.emit(str(e))


MSG_BOX_STYLE = """
QMessageBox {
    font-size: 18px;
    font-family: "Microsoft JhengHei", "微軟正黑體", sans-serif;
}
QMessageBox QLabel {
    font-size: 18px;
    color: #212529;
}
QMessageBox QPushButton {
    font-size: 16px;
    font-weight: bold;
    min-width: 100px;
    min-height: 40px;
    padding: 5px 15px;
    border-radius: 6px;
    background-color: #0d6efd;
    color: white;
}
QMessageBox QPushButton:hover {
    background-color: #0b5ed7;
}
"""


def show_elder_warning(parent: QWidget, title: str, text: str):
    msg = QMessageBox(parent)
    msg.setIcon(QMessageBox.Icon.Warning)
    msg.setWindowTitle(title)
    msg.setText(text)
    msg.setStyleSheet(MSG_BOX_STYLE)
    ok_btn = msg.addButton("確定", QMessageBox.ButtonRole.AcceptRole)
    msg.setDefaultButton(ok_btn)
    msg.exec()


def show_elder_critical(parent: QWidget, title: str, text: str):
    msg = QMessageBox(parent)
    msg.setIcon(QMessageBox.Icon.Critical)
    msg.setWindowTitle(title)
    msg.setText(text)
    msg.setStyleSheet(MSG_BOX_STYLE)
    ok_btn = msg.addButton("確定", QMessageBox.ButtonRole.AcceptRole)
    msg.setDefaultButton(ok_btn)
    msg.exec()


def show_elder_question(parent: QWidget, title: str, text: str) -> bool:
    msg = QMessageBox(parent)
    msg.setIcon(QMessageBox.Icon.Question)
    msg.setWindowTitle(title)
    msg.setText(text)
    msg.setStyleSheet(MSG_BOX_STYLE)

    no_btn = msg.addButton("取消", QMessageBox.ButtonRole.NoRole)
    no_btn.setStyleSheet("""
        QPushButton {
            color: #6c757d;
            background-color: transparent;
            border: 1px solid #6c757d;
        }
        QPushButton:hover {
            color: #ffffff;
            background-color: #5c636a;
            border: 1px solid #5c636a;
        }
        QPushButton:pressed {
            background-color: #495057;
            border: 1px solid #495057;
        }
    """)
    yes_btn = msg.addButton("確定", QMessageBox.ButtonRole.YesRole)
    msg.setDefaultButton(yes_btn)
    msg.exec()
    return msg.clickedButton() == yes_btn


def format_hour_item(hour: int) -> str:
    if 0 <= hour <= 5:
        period = "凌晨"
    elif 6 <= hour <= 11:
        period = "早上"
    elif hour == 12:
        period = "中午"
    elif 13 <= hour <= 16:
        period = "下午"
    else:
        period = "晚上"

    return f"{period} {hour:02d} 點"


class IntegratedApp(QtWidgets.QMainWindow):
    def __init__(self, version):
        super().__init__()
        self.setWindowTitle(f"新北市路權申請系統 {version}")
        self.resize(1200, 800)

        self.selected_date = None
        self.last_selected_qdate = None
        self.image_path = ""
        self.last_dir = str(Path.home() / "Desktop")
        self.is_updating_address = False

        self.geocode_thread = None
        self.parsed_apply_info = None
        self.is_parsing_address = False

        self.init_ui()

        # 🚀 程式一開啟，立刻在背景非同步預載里長資料
        self.preload_thread = PreloadChiefDataThread()
        self.preload_thread.start()

    def init_ui(self):
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        root_layout = QHBoxLayout(main_widget)

        left_container = QWidget()
        left_layout = QVBoxLayout(left_container)

        # 頂部進度列與重置按鈕容器
        top_header_layout = QHBoxLayout()
        self.lbl_progress = QLabel("步驟 1 / 4：上傳路權圖檔")
        self.lbl_progress.setFont(QFont("Microsoft JhengHei", 16, QFont.Weight.Bold))
        self.lbl_progress.setStyleSheet("color: #0d6efd; background-color: #e7f1ff; padding: 10px; border-radius: 6px;")

        self.btn_reset = QPushButton("🔄 重新填寫")
        self.btn_reset.setFont(QFont("Microsoft JhengHei", 12))
        self.btn_reset.setToolTip("放棄目前的輸入並重新開始")
        self.btn_reset.setStyleSheet("""
            QPushButton {
                background-color: #f8f9fa;
                color: #6c757d;
                border: 1px solid #ced4da;
                border-radius: 6px;
                padding: 10px 14px;
            }
            QPushButton:hover {
                background-color: #e2e6ea;
                color: #495057;
                border-color: #adb5bd;
            }
        """)
        self.btn_reset.clicked.connect(lambda: self.reset_form_completely(ask=True))

        top_header_layout.addWidget(self.lbl_progress, stretch=1)
        top_header_layout.addWidget(self.btn_reset)
        left_layout.addLayout(top_header_layout)

        self.stacked_widget = QStackedWidget()

        # 卡片 1: 路權圖檔
        page1 = QWidget()
        p1_layout = QVBoxLayout(page1)
        lbl_p1 = QLabel("請點擊下方區域或將圖檔拖曳至此：")
        lbl_p1.setFont(QFont("Microsoft JhengHei", 13))

        img_layout = QHBoxLayout()
        self.img_label = DragDropLabel("📁 點擊此處選擇圖檔 或 將檔案拖曳至此")
        self.img_label.setFont(QFont("Microsoft JhengHei", 13))
        self.img_label.setStyleSheet("""
            QLabel {
                border: 2px dashed #0d6efd;
                border-radius: 8px;
                background-color: #f8f9fa;
                color: #6c757d;
                padding: 40px;
                min-height: 200px;
            }
            QLabel:hover {
                background-color: #e9ecef;
                color: #495057;
                border-color: #0b5ed7;
            }
        """)
        self.img_label.file_dropped.connect(self.handle_dropped_image)
        self.img_label.clicked.connect(self.choose_image)

        img_layout.addWidget(self.img_label, stretch=1)

        p1_layout.addWidget(lbl_p1)
        p1_layout.addLayout(img_layout)
        p1_layout.addStretch()
        self.stacked_widget.addWidget(page1)

        # 卡片 2: 施工地址
        page2 = QWidget()
        p2_layout = QVBoxLayout(page2)
        lbl_p2 = QLabel("請輸入施工地址 (或點擊右側地圖選擇)：")
        lbl_p2.setFont(QFont("Microsoft JhengHei", 13))

        addr_container = QWidget()
        addr_layout = QHBoxLayout(addr_container)
        addr_layout.setContentsMargins(0, 0, 0, 0)
        addr_layout.setSpacing(8)

        self.addr_entry = QLineEdit("")
        self.addr_entry.setPlaceholderText("例如：新北市板橋區中山路一段1號")
        self.addr_entry.setFont(QFont("Microsoft JhengHei", 14))

        self.loading_label = QLabel("⏳ 載入中...")
        self.loading_label.setFont(QFont("Microsoft JhengHei", 12, QFont.Weight.Bold))
        self.loading_label.setStyleSheet(
            "color: #0d6efd; background-color: #e7f1ff; border: 1px solid #0d6efd; border-radius: 4px; padding: 4px 8px;"
        )
        self.loading_label.hide()

        addr_layout.addWidget(self.addr_entry, stretch=1)
        addr_layout.addWidget(self.loading_label)

        self.addr_entry.textChanged.connect(self.on_address_input_changed)
        self.addr_entry.editingFinished.connect(self.on_address_changed)

        p2_layout.addWidget(lbl_p2)
        p2_layout.addWidget(addr_container)
        p2_layout.addStretch()
        self.stacked_widget.addWidget(page2)

        # 卡片 3: 合併「日期、時間、時長」選擇
        page3 = QWidget()
        p3_layout = QVBoxLayout(page3)
        lbl_p3 = QLabel("請選擇施工日期、開始時間與時長：")
        lbl_p3.setFont(QFont("Microsoft JhengHei", 13))

        # 日曆元件
        self.calendar = QCalendarWidget()
        min_date = QDate.currentDate()
        self.calendar.setEnabled(False)
        self.application_bounds = None
        self.calendar.setFont(QFont("Microsoft JhengHei", 10))
        self.calendar.setMaximumHeight(240)  # 稍微限制高度以容納下方控制項

        self.calendar.setStyleSheet("""
            QCalendarWidget {
                background-color: #ffffff;
                border: 2px solid #0d6efd;
                border-radius: 8px;
            }
            QCalendarWidget QWidget#qt_calendar_navigationbar {
                background-color: #0b3d91;
                border-top-left-radius: 6px;
                border-top-right-radius: 6px;
                min-height: 38px;
            }
            QCalendarWidget QToolButton {
                color: #ffc107;
                font-size: 14px;
                font-weight: bold;
                background-color: transparent;
                border: none;
                margin: 2px;
                padding: 2px 8px;
                border-radius: 4px;
            }
            QCalendarWidget QToolButton:hover {
                background-color: #1d4ed8;
                color: #ffffff;
            }
            QCalendarWidget QToolButton::menu-indicator {
                image: none;
            }
            QCalendarWidget QWidget#qt_calendar_calendarview QHeaderView::section {
                background-color: #e7f1ff;
                color: #0a58ca;
                font-weight: bold;
                font-size: 12px;
                padding: 4px;
                border: none;
                border-bottom: 2px solid #b6d4fe;
            }
            QCalendarWidget QAbstractItemView:enabled {
                background-color: #ffffff;
                color: #212529;
                font-size: 13px;
                font-weight: bold;
            }
            """)

        self.apply_disabled_dates_format(min_date)
        self.calendar.clicked.connect(self.on_date_selected)
        self.calendar.currentPageChanged.connect(lambda: self.apply_disabled_dates_format(self.calendar.minimumDate()))

        self.lbl_selected_date_info = QLabel("⚠️ 尚未選擇日期")
        self.lbl_selected_date_info.setFont(QFont("Microsoft JhengHei", 11, QFont.Weight.Bold))
        self.lbl_selected_date_info.setStyleSheet(
            "color: #842029; background-color: #f8d7da; border: 1px solid #f5c2c7; "
            "padding: 8px 12px; border-radius: 6px; font-size: 13px; font-weight: bold;"
        )

        # 時間與時長選單配置
        time_duration_layout = QHBoxLayout()
        time_duration_layout.setContentsMargins(0, 10, 0, 10)  # 上下增加留白

        # 開始時間組合 (時 + 分)
        start_time_layout = QVBoxLayout()
        lbl_time = QLabel("開始時間：")
        lbl_time.setFont(QFont("Microsoft JhengHei", 11))

        h_layout = QHBoxLayout()
        self.hour_cb = QComboBox()
        self.hour_cb.setFont(QFont("Microsoft JhengHei", 11))
        self.hour_cb.setStyleSheet("padding: 4px;")  # 讓下拉選單內部有空間
        hour_options = [format_hour_item(i) for i in range(24)]
        self.hour_cb.addItems(["-- 請選擇 --"] + hour_options)
        self.hour_cb.currentIndexChanged.connect(self.update_duration_options)

        self.minute_cb = QComboBox()
        self.minute_cb.setFont(QFont("Microsoft JhengHei", 11))
        self.minute_cb.setStyleSheet("padding: 4px;")
        self.minute_cb.addItems(["00 分", "30 分"])
        self.minute_cb.currentIndexChanged.connect(self.update_duration_options)

        h_layout.addWidget(self.hour_cb, stretch=3)
        h_layout.addWidget(self.minute_cb, stretch=2)
        start_time_layout.addWidget(lbl_time)
        start_time_layout.addLayout(h_layout)

        # 施工時長組合
        duration_layout_box = QVBoxLayout()
        lbl_duration = QLabel("施工時長：")
        lbl_duration.setFont(QFont("Microsoft JhengHei", 11))

        self.duration_cb = QComboBox()
        self.duration_cb.setFont(QFont("Microsoft JhengHei", 11))
        self.duration_cb.setStyleSheet("padding: 4px;")
        self.duration_cb.addItem("-- 請選擇時長 --")

        duration_layout_box.addWidget(lbl_duration)
        duration_layout_box.addWidget(self.duration_cb)

        time_duration_layout.addLayout(start_time_layout, stretch=1)
        time_duration_layout.addLayout(duration_layout_box, stretch=1)

        p3_layout.addWidget(lbl_p3)
        p3_layout.addWidget(self.calendar)
        p3_layout.addWidget(self.lbl_selected_date_info)
        p3_layout.addLayout(time_duration_layout)
        p3_layout.addStretch()
        self.stacked_widget.addWidget(page3)

        # 卡片 4: 確認送出頁面 (原本的卡片 5)
        page4 = QWidget()
        p4_layout = QVBoxLayout(page4)
        lbl_p4 = QLabel("請確認以下申請內容是否正確：")
        lbl_p4.setFont(QFont("Microsoft JhengHei", 13))

        self.summary_label = QLabel()
        self.summary_label.setFont(QFont("Microsoft JhengHei", 11))
        self.summary_label.setStyleSheet(
            "background-color: #f8f9fa; border: 1px solid #dee2e6; padding: 15px; border-radius: 6px;"
        )

        p4_layout.addWidget(lbl_p4)
        p4_layout.addWidget(self.summary_label)
        p4_layout.addStretch()
        self.stacked_widget.addWidget(page4)

        left_layout.addWidget(self.stacked_widget, stretch=1)

        # 底部導覽按鈕
        nav_layout = QHBoxLayout()
        self.btn_prev = QPushButton("⬅️ 上一步")
        self.btn_prev.setFont(QFont("Microsoft JhengHei", 13))
        self.btn_prev.setEnabled(False)
        self.btn_prev.clicked.connect(self.go_prev)

        self.btn_next = QPushButton("下一步 ➡️")
        self.btn_next.setFont(QFont("Microsoft JhengHei", 13, QFont.Weight.Bold))
        # 加入 hover 與 pressed 樣式，點擊時會自動變深並微幅下沉
        self.btn_next.setStyleSheet("""
            QPushButton {
                background-color: #0d6efd;
                color: white;
                padding: 8px;
                border-radius: 6px;
                border: none;
            }
            QPushButton:hover {
                background-color: #0b5ed7;
            }
            QPushButton:pressed {
                background-color: #052c65;
                padding-top: 10px;
            }
            QPushButton:disabled {
                background-color: #e9ecef;
                color: #adb5bd;
                border: 1px solid #ced4da;
            }
        """)
        self.btn_next.clicked.connect(self.go_next)  # 直接接回原本的 go_next

        nav_layout.addWidget(self.btn_prev)
        nav_layout.addWidget(self.btn_next)
        left_layout.addLayout(nav_layout)

        root_layout.addWidget(left_container, stretch=4)

        # ------------------- 右側：地圖與空白佔位切換容器 -------------------
        self.map_container = QWidget()
        map_container_layout = QVBoxLayout(self.map_container)
        map_container_layout.setContentsMargins(5, 5, 5, 5)

        self.right_stack = QStackedWidget()

        self.empty_page = QWidget()
        self.right_stack.addWidget(self.empty_page)

        map_page = QWidget()
        map_layout = QVBoxLayout(map_page)
        map_layout.setContentsMargins(0, 0, 0, 0)

        combo_layout = QHBoxLayout()
        lbl_jump = QLabel("快速跳轉標點：")
        lbl_jump.setFont(QFont("Microsoft JhengHei", 11))
        combo_layout.addWidget(lbl_jump)
        self.comboBox_campus = QComboBox()
        self.comboBox_campus.setFont(QFont("Microsoft JhengHei", 11))
        self.comboBox_campus.addItems(list(LOC_COORDINATES.keys()))
        self.comboBox_campus.currentIndexChanged.connect(self.which_campus)
        combo_layout.addWidget(self.comboBox_campus)

        self.web_view = QWebEngineView()
        self.bridge = MapBridge()

        self.bridge.request_started.connect(self.show_loading)
        self.bridge.address_found.connect(self.update_address_ui)

        self.channel = QWebChannel()
        self.channel.registerObject("pyBridge", self.bridge)
        self.web_view.page().setWebChannel(self.channel)
        self.web_view.setHtml(HTML_CONTENT)

        map_layout.addWidget(self.web_view, stretch=1)
        self.right_stack.addWidget(map_page)

        map_container_layout.addWidget(self.right_stack)
        root_layout.addWidget(self.map_container, stretch=5)

        self.right_stack.setCurrentIndex(0)

    def apply_disabled_dates_format(self, min_date: QDate):
        """強行替最小可選擇日期之前的全部日期著色為灰底灰字"""
        disabled_fmt = QTextCharFormat()
        disabled_fmt.setBackground(QColor("#e9ecef"))
        disabled_fmt.setForeground(QColor("#adb5bd"))

        curr = min_date.addDays(-1)
        start_bound = min_date.addDays(-60)

        while curr >= start_bound:
            self.calendar.setDateTextFormat(curr, disabled_fmt)
            curr = curr.addDays(-1)

    def show_loading(self):
        self.loading_label.show()
        QApplication.processEvents()

    def hide_loading(self):
        self.loading_label.hide()
        QApplication.processEvents()

    def on_address_changed(self):
        if self.is_updating_address:
            return

        address = self.addr_entry.text().strip()
        if not address:
            return

        self.show_loading()

        self.geocode_thread = GeocodeThread(address)
        self.geocode_thread.finished_signal.connect(self._on_manual_geocode_finished)
        self.geocode_thread.error_signal.connect(self._on_manual_geocode_error)
        self.geocode_thread.start()

    def _on_manual_geocode_finished(self, lat: float, lng: float):
        self.web_view.page().runJavaScript(f"setMapCenter({lat}, {lng});")
        self.hide_loading()

    def _on_manual_geocode_error(self, err_msg: str):
        logger.warning(f"無法查詢地址座標: {err_msg}")
        self.hide_loading()

    def start_background_address_parse(self):
        address = self.addr_entry.text().strip()
        if not address or "新北市" not in address:
            return

        self.is_parsing_address = True
        self.parsed_apply_info = None

        dummy_dt = datetime.now()
        dummy_duration = timedelta(hours=1)

        self.async_thread = AsyncProcessThread(address, dummy_dt, dummy_duration, "")
        self.async_thread.finished_signal.connect(self.on_bg_info_processed)
        self.async_thread.error_signal.connect(self.on_bg_info_error)
        self.async_thread.start()

    def on_bg_info_processed(self, apply_info: DynamicApplyInfo):
        self.parsed_apply_info = apply_info
        self.is_parsing_address = False
        self.hide_loading()
        logger.info(f"背景解析里長成功: {apply_info.town} {apply_info.village} 里長: {apply_info.chief_name}")
        if self.stacked_widget.currentIndex() == 3:  # 步驟 4 (索引 3) 為確認頁面
            self.update_summary()

    def on_bg_info_error(self, msg: str):
        self.is_parsing_address = False
        self.hide_loading()
        logger.warning(f"背景解析地址失敗: {msg}")

    def update_progress_header(self):
        idx = self.stacked_widget.currentIndex()
        steps = [
            "步驟 1 / 4：上傳路權圖檔",
            "步驟 2 / 4：輸入施工地址",
            "步驟 3 / 4：選擇施工區間",
            "步驟 4 / 4：確認申請內容並送出",
        ]
        self.lbl_progress.setText(steps[idx])
        self.btn_prev.setEnabled(idx > 0)

        # 控制右側顯示空白佔位或地圖
        if idx == 0:
            self.right_stack.setCurrentIndex(0)
        else:
            self.right_stack.setCurrentIndex(1)

            if idx == 1:
                self.comboBox_campus.setEnabled(True)
                self.web_view.page().runJavaScript(
                    "if (typeof setMapClickable === 'function') { setMapClickable(true); }"
                )
            else:
                self.comboBox_campus.setEnabled(False)
                self.web_view.page().runJavaScript(
                    "if (typeof setMapClickable === 'function') { setMapClickable(false); }"
                )

        # 索引 3 代表步驟 4（確認送出頁面）
        if idx == 3:
            self.btn_next.setText("🚀 送出自動填表")
            self.btn_next.setStyleSheet("""
                QPushButton {
                    background-color: #198754;
                    color: white;
                    padding: 8px;
                    font-weight: bold;
                    border-radius: 6px;
                    border: none;
                }
                QPushButton:hover {
                    background-color: #157347;
                }
                QPushButton:pressed {
                    background-color: #0f5132;
                    padding-top: 10px;
                }
            """)
            self.update_summary()
        else:
            self.btn_next.setText("下一步 ➡️")
            self.btn_next.setStyleSheet("""
                QPushButton {
                    background-color: #0d6efd;
                    color: white;
                    padding: 8px;
                    font-weight: bold;
                    border-radius: 6px;
                    border: none;
                }
                QPushButton:hover {
                    background-color: #0b5ed7;
                }
                QPushButton:pressed {
                    background-color: #052c65;
                    padding-top: 10px;
                }
            """)

    def update_duration_options(self):
        """根據已選擇的開始時間，動態計算並更新施工時長選項"""
        current_duration_selection = self.duration_cb.currentText()
        self.duration_cb.clear()
        self.duration_cb.addItem("-- 請選擇時長 --")

        if not self.selected_date:
            return

        hour_match = re.search(r"(\d+)", self.hour_cb.currentText())
        if not hour_match:
            return

        start_hour = int(hour_match.group(1))
        minute = int(self.minute_cb.currentText().replace(" 分", ""))

        start_dt = datetime(
            self.selected_date.year,
            self.selected_date.month,
            self.selected_date.day,
            start_hour,
            minute,
        )

        for i in range(1, 49):
            end_dt = start_dt + timedelta(hours=i)
            delta_days = (end_dt.date() - start_dt.date()).days
            if delta_days >= 2:
                break

            end_str = end_dt.strftime("%m-%d %H:%M")
            item_text = f"{i} 小時 【結束: {end_str}】"
            self.duration_cb.addItem(item_text)

        # 嘗試保留原先選中的時長
        idx = self.duration_cb.findText(current_duration_selection)
        if idx >= 0:
            self.duration_cb.setCurrentIndex(idx)

    def validate_current_step(self) -> bool:
        idx = self.stacked_widget.currentIndex()
        if idx == 0:
            if not self.image_path:
                show_elder_warning(self, "提醒", "請先上傳路權圖檔！")
                return False
        elif idx == 1:
            addr = self.addr_entry.text().strip()
            if not addr or "新北市" not in addr:
                show_elder_warning(self, "提醒", "請輸入包含『新北市』的完整地址！")
                return False
        elif idx == 2:
            if not self.application_bounds:
                show_elder_warning(self, "提醒", "請先取得官方可申請日期區間；若查詢失敗，請返回上一步後重試。")
                return False
            # 驗證合併後的步驟 3：日期、時間、時長是否完整填寫
            if not self.selected_date:
                show_elder_warning(self, "提醒", "請在日曆上點選施工日期！")
                return False
            minimum, maximum = self.application_bounds
            if not minimum <= self.selected_date <= maximum:
                show_elder_warning(self, "提醒", f"可申請日期為 {minimum} 至 {maximum}")
                return False
            if self.hour_cb.currentIndex() == 0:
                show_elder_warning(self, "提醒", "請選擇開始時間！")
                return False
            if self.duration_cb.currentIndex() == 0:
                show_elder_warning(self, "提醒", "請選擇施工時長！")
                return False

            hour_match = re.search(r"(\d+)", self.hour_cb.currentText())
            duration_match = re.match(r"^(\d+)", self.duration_cb.currentText())

            if hour_match and duration_match:
                start_hour = int(hour_match.group(1))
                duration_hours = int(duration_match.group(1))
                minute = int(self.minute_cb.currentText().replace(" 分", ""))

                start_dt = datetime(
                    self.selected_date.year,
                    self.selected_date.month,
                    self.selected_date.day,
                    start_hour,
                    minute,
                )
                end_dt = start_dt + timedelta(hours=duration_hours)
                delta_days = (end_dt.date() - start_dt.date()).days
                if delta_days >= 2:
                    show_elder_warning(
                        self,
                        "提醒",
                        "施工時長不可跨到第三日，請縮短施工時長或提早開始時間！",
                    )
                    return False

        return True

    def go_next(self):
        if not self.validate_current_step():
            return

        idx = self.stacked_widget.currentIndex()

        # 從地址頁面 (idx == 1) 前往合併日期頁面 (idx == 2) 時觸發背景解析
        if idx == 1:
            self.load_application_dates()
            if self.parsed_apply_info is None and not self.is_parsing_address:
                self.start_background_address_parse()

        if idx < 3:
            self.stacked_widget.setCurrentIndex(idx + 1)
            self.update_progress_header()
        else:
            self.submit()

    def go_prev(self):
        idx = self.stacked_widget.currentIndex()
        if idx > 0:
            self.stacked_widget.setCurrentIndex(idx - 1)
            self.update_progress_header()

    def reset_form_completely(self, ask=True):
        """一鍵清空所有填寫內容並返回步驟 1"""
        if ask and not show_elder_question(self, "重新填寫確認", "確定要放棄目前的輸入並重新開始嗎？"):
            return

        self.selected_date = None
        self.last_selected_qdate = None
        self.image_path = ""
        self.parsed_apply_info = None
        self.is_parsing_address = False

        self.addr_entry.clear()
        self.calendar.setSelectedDate(QDate.currentDate())

        min_date = self.calendar.minimumDate()
        self.apply_disabled_dates_format(min_date)

        self.lbl_selected_date_info = QLabel("⚠️ 尚未選擇日期")
        self.lbl_selected_date_info.setStyleSheet(
            "color: #842029; background-color: #f8d7da; border: 1px solid #f5c2c7; "
            "padding: 8px 12px; border-radius: 6px; font-size: 13px; font-weight: bold;"
        )

        self.hour_cb.setCurrentIndex(0)
        self.minute_cb.setCurrentIndex(0)
        self.duration_cb.clear()
        self.duration_cb.addItem("-- 請選擇時長 --")

        self.img_label.setText("📁 點擊此處選擇圖檔 或 將檔案拖曳至此")
        self.img_label.setStyleSheet("""
            QLabel {
                border: 2px dashed #0d6efd;
                border-radius: 8px;
                background-color: #f8f9fa;
                color: #6c757d;
                padding: 40px;
                min-height: 200px;
            }
            QLabel:hover {
                background-color: #e9ecef;
                color: #495057;
                border-color: #0b5ed7;
            }
        """)
        self.summary_label.clear()

        self.stacked_widget.setCurrentIndex(0)
        self.update_progress_header()

        self.comboBox_campus.setEnabled(False)
        self.web_view.page().runJavaScript("if (typeof setMapClickable === 'function') { setMapClickable(false); }")

        logger.info("使用者已重置表單，回到步驟 1。")

    def get_selected_datetime_range(self):
        if not self.selected_date:
            return None, None

        hour_match = re.search(r"(\d+)", self.hour_cb.currentText())
        duration_match = re.match(r"^(\d+)", self.duration_cb.currentText())

        if not hour_match or not duration_match:
            return None, None

        hour = int(hour_match.group(1))
        minute = int(self.minute_cb.currentText().replace(" 分", ""))
        duration_hours = int(duration_match.group(1))

        start_dt = datetime(
            self.selected_date.year,
            self.selected_date.month,
            self.selected_date.day,
            hour,
            minute,
        )
        end_dt = start_dt + timedelta(hours=duration_hours)
        return start_dt, end_dt

    def update_summary(self):
        w_name = WEEKDAYS_ZH[self.selected_date.weekday()] if self.selected_date else ""
        date_str = f"{self.selected_date.strftime('%Y-%m-%d')} ({w_name})" if self.selected_date else ""
        file_name = Path(self.image_path).name if self.image_path else "未選擇"

        chief_info_str = (
            "查詢中..."
            if self.is_parsing_address
            else (
                f"{self.parsed_apply_info.town} ({self.parsed_apply_info.village}) - 里長: {self.parsed_apply_info.chief_name}"
                if self.parsed_apply_info
                else "尚未取得資訊"
            )
        )

        summary_text = (
            f"<b>📁 圖檔名稱：</b> {file_name}<br>"
            f"<b>📍 施工地址：</b> {self.addr_entry.text().strip()}<br>"
            f"<b>🏛️ 行政區/里長：</b> {chief_info_str}<br>"
            f"<b>📅 施工日期：</b> {date_str}<br>"
            f"<b>⏰ 開始時間：</b> {self.hour_cb.currentText()} {self.minute_cb.currentText()}<br>"
            f"<b>⏳ 施工時長：</b> {self.duration_cb.currentText()}"
        )
        self.summary_label.setText(summary_text)

    def on_address_input_changed(self):
        self.parsed_apply_info = None

    def update_address_ui(self, address: str, lat: float, lng: float):
        if self.stacked_widget.currentIndex() != 1:
            self.hide_loading()
            return

        self.is_updating_address = True
        self.addr_entry.setText(address)
        self.parsed_apply_info = None
        self.is_updating_address = False

        self.hide_loading()

    def which_campus(self):
        if self.stacked_widget.currentIndex() != 1:
            return

        loc = self.comboBox_campus.currentText()
        if loc in LOC_COORDINATES:
            lat, lng = LOC_COORDINATES[loc]
            self.web_view.page().runJavaScript(f"setMapCenter({lat}, {lng});")
            self.bridge.on_map_clicked(lat, lng)

    def on_date_selected(self, qdate: QDate):
        min_date = self.calendar.minimumDate()
        if qdate < min_date or qdate > self.calendar.maximumDate():
            return

        if self.last_selected_qdate and self.last_selected_qdate >= min_date:
            self.calendar.setDateTextFormat(self.last_selected_qdate, QTextCharFormat())

        fmt = QTextCharFormat()
        fmt.setBackground(QColor("#0d6efd"))
        fmt.setForeground(QColor("#ffffff"))
        fmt.setFontWeight(QFont.Weight.Bold)

        self.calendar.setDateTextFormat(qdate, fmt)
        self.last_selected_qdate = qdate

        self.selected_date = date(qdate.year(), qdate.month(), qdate.day())
        w_name = WEEKDAYS_ZH[self.selected_date.weekday()]

        self.lbl_selected_date_info.setText(f"✅ 已選擇施工日期：{self.selected_date.strftime('%Y-%m-%d')} ({w_name})")
        self.lbl_selected_date_info.setStyleSheet(
            "color: #198754; background-color: #d1e7dd; border: 1px solid #198754; "
            "padding: 8px 12px; border-radius: 6px; font-size: 13px; font-weight: bold;"
        )

        # 日期改變時連動更新時長選項
        self.update_duration_options()

    def process_selected_image(self, path: str):
        """處理選定或拖曳的圖檔，並檢查檔名是否包含『新北市』以自動填入地址"""
        if path.lower().endswith((".jpg", ".png", ".pdf", ".jpeg")):
            self.image_path = path
            file_name = Path(path).name
            self.img_label.setText(f"已上傳: {file_name}")
            self.img_label.setStyleSheet("""
                QLabel {
                    border: 2px solid #198754;
                    border-radius: 8px;
                    background-color: #d1e7dd;
                    color: #155724;
                    font-weight: bold;
                    padding: 40px;
                    min-height: 200px;
                }
            """)

            if "新北市" in file_name:
                stem_name = Path(file_name).stem
                clean_addr = re.sub(r"\(\d+\)$", "", stem_name).strip()
                self.addr_entry.setText(clean_addr)
                self.on_address_changed()
                logger.info(f"偵測到檔案名稱包含『新北市』，已自動設為預設施工地址: {clean_addr}")

            self.go_next()
        else:
            show_elder_warning(self, "格式錯誤", "請上傳格式為 .jpg, .png 或 .pdf 的圖檔！")

    def handle_dropped_image(self, path: str):
        self.process_selected_image(path)

    def choose_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "選擇圖檔", self.last_dir, "圖片 (*.jpg *.png *.pdf)")
        if path:
            self.last_dir = str(Path(path).parent)
            self.process_selected_image(path)

    def load_application_dates(self):
        if hasattr(self, "dates_thread") and self.dates_thread.isRunning():
            return
        self.application_bounds = None
        self.calendar.setEnabled(False)
        self.lbl_selected_date_info.setText("正在取得官方可申請日期區間...")
        self.dates_thread = ApplicationDatesThread(self)
        self.dates_thread.loaded.connect(self.on_application_dates_loaded)
        self.dates_thread.failed.connect(self.on_application_dates_failed)
        self.dates_thread.start()

    def on_application_dates_loaded(self, minimum, maximum):
        self.application_bounds = (minimum, maximum)
        self.calendar.setDateRange(QDate(minimum.year, minimum.month, minimum.day),
                                   QDate(maximum.year, maximum.month, maximum.day))
        self.calendar.setEnabled(True)
        self.apply_disabled_dates_format(self.calendar.minimumDate())
        self.lbl_selected_date_info.setText(f"可申請日期：{minimum} 至 {maximum}，請選擇日期。")
        if self.selected_date and not minimum <= self.selected_date <= maximum:
            self.selected_date = None

    def on_application_dates_failed(self, message):
        self.lbl_selected_date_info.setText(message + " 請返回上一步後重試。")

    def submit(self):
        start_dt, end_dt = self.get_selected_datetime_range()
        if not start_dt or not end_dt:
            show_elder_warning(self, "錯誤", "時間或時長格式不正確！")
            return

        try:
            minimum, maximum = application_date_range()
        except ApplicationDatesError as exc:
            show_elder_warning(self, "日期查詢失敗", str(exc))
            return
        if not minimum <= start_dt.date() <= maximum:
            self.on_application_dates_loaded(minimum, maximum)
            show_elder_warning(self, "日期超出範圍", f"可申請日期為 {minimum} 至 {maximum}")
            return
        if (end_dt.date() - start_dt.date()).days >= 2:
            show_elder_warning(self, "時間錯誤", "施工時長不可跨到第三日！")
            return
        duration = end_dt - start_dt

        if self.parsed_apply_info:
            self.on_info_processed(self.parsed_apply_info)
        else:
            self.btn_next.setEnabled(False)
            self.btn_next.setText("查詢資料中...")
            address = self.addr_entry.text().strip()

            self.async_thread = AsyncProcessThread(address, start_dt, duration, self.image_path)
            self.async_thread.finished_signal.connect(self.on_info_processed)
            self.async_thread.error_signal.connect(self.on_error)
            self.async_thread.start()

    def on_info_processed(self, apply_info: DynamicApplyInfo):
        start_dt, end_dt = self.get_selected_datetime_range()
        if start_dt and end_dt:
            apply_info.start_datetime = start_dt
            apply_info.start_time = start_dt
            apply_info.end_time = end_dt
            apply_info.duration = end_dt - start_dt

        if self.image_path:
            apply_info.image_path = self.image_path

        confirm = True
        # confirm = show_elder_question(
        #     self,
        #     "資料確認送出",
        #     textwrap.dedent(
        #         f"""
        #         解析成功！

        #         行政區：{apply_info.town} ({apply_info.village})
        #         里長：{apply_info.chief_name}
        #         開始時間：{apply_info.start_datetime.strftime('%Y-%m-%d %H:%M')}
        #         截止時間：{apply_info.end_time.strftime('%Y-%m-%d %H:%M')}

        #         請問是否要開啟自動填表？
        #         """
        #     ).strip(),
        # )
        if confirm:
            self.selenium_thread = SeleniumThread(apply_info)
            self.selenium_thread.error_signal.connect(self.on_error)
            self.selenium_thread.success_signal.connect(self.on_submission_success)
            self.selenium_thread.finished.connect(self.reset_btn)
            self.selenium_thread.start()
        else:
            self.reset_btn()

    def on_error(self, msg: str):
        show_elder_critical(self, "發生錯誤", msg)
        self.reset_btn()

    def reset_btn(self):
        self.btn_next.setEnabled(True)
        self.update_progress_header()

    def on_submission_success(self, record: ApplicationResultRecord):
        msg_text = (
            f"表單已成功送達並完成日誌記錄！\n\n"
            f"📍 地址：{record.address}\n"
            f"📌 案件編號：{record.case_no}\n"
            f"🔑 案件查詢碼：{record.query_code}\n"
            f"瀏覽器已自動關閉。"
        )

        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_message = f"[{timestamp}] 申辦成功！ | 案件編號: {record.case_no} | 案件查詢碼: {record.query_code} | {record.to_dict()}"

        with open("application_success.log", "a", encoding="utf-8") as f:
            f.write(log_message + "\n")
            logger.info(f"已成功紀錄至本地日誌: {log_message}")

        show_elder_warning(self, "申辦完成", msg_text)
        self.reset_form_completely(ask=False)
