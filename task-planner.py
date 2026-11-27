import os
import sys
import sqlite3
import math
from contextlib import closing
from datetime import datetime, timedelta

from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
                             QHBoxLayout, QLineEdit, QPushButton, QTableWidget,
                             QTableWidgetItem, QLabel, QComboBox, QMessageBox,
                             QHeaderView)
from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QColor, QFont

# настр
DATE_FMT = '%Y-%m-%d %H:%M'
CHECK_INTERVAL_MS = 30000
REMIND_BEFORE_MIN = 60
OVERDUE_LIMIT_MIN = 1440


def get_db_path():
    if getattr(sys, 'frozen', False):
        base_dir = os.path.dirname(sys.executable)
    else:
        base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_dir, 'tasks.db')


DB_NAME = get_db_path()


# бд
def get_db():
    return closing(sqlite3.connect(DB_NAME, timeout=10))


def init_db():
    with get_db() as conn, conn:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                deadline TEXT NOT NULL,
                done INTEGER DEFAULT 0,
                notified INTEGER DEFAULT 0,
                repeat INTEGER DEFAULT 0,
                priority INTEGER DEFAULT 1
            )
        ''')
        cols = [r[1] for r in conn.execute('PRAGMA table_info(tasks)')]
        if 'notified' not in cols:
            conn.execute('ALTER TABLE tasks ADD COLUMN notified INTEGER DEFAULT 0')
        if 'repeat' not in cols:
            conn.execute('ALTER TABLE tasks ADD COLUMN repeat INTEGER DEFAULT 0')
        if 'priority' not in cols:
            conn.execute('ALTER TABLE tasks ADD COLUMN priority INTEGER DEFAULT 1')


def add_task(title, deadline, repeat=0, priority=1):
    with get_db() as conn, conn:
        conn.execute(
            'INSERT INTO tasks (title, deadline, repeat, priority) VALUES (?, ?, ?, ?)',
            (title, deadline, repeat, priority)
        )


def get_tasks(search_query='', status_filter='all'):
    sql = 'SELECT id, title, deadline, done, repeat, priority FROM tasks WHERE 1=1'
    params = []

    if search_query:
        sql += ' AND title LIKE ?'
        params.append(f'%{search_query}%')

    now_str = datetime.now().strftime(DATE_FMT)
    if status_filter == 'active':
        sql += ' AND done = 0 AND deadline > ?'
        params.append(now_str)
    elif status_filter == 'overdue':
        sql += ' AND done = 0 AND deadline <= ?'
        params.append(now_str)
    elif status_filter == 'completed':
        sql += ' AND done = 1'

    sql += ' ORDER BY done ASC, priority DESC, deadline ASC'

    with get_db() as conn:
        return conn.execute(sql, params).fetchall()


def mark_done(task_id):
    with get_db() as conn, conn:
        row = conn.execute(
            'SELECT title, deadline, repeat, done, priority FROM tasks WHERE id = ?',
            (task_id,)
        ).fetchone()
        if not row or row[3]:
            return
        title, deadline_str, repeat, _, priority = row
        conn.execute('UPDATE tasks SET done = 1 WHERE id = ?', (task_id,))

        if repeat in (1, 2):
            try:
                dt = datetime.strptime(deadline_str, DATE_FMT)
            except ValueError:
                return
            delta = timedelta(days=1) if repeat == 1 else timedelta(days=7)
            conn.execute(
                'INSERT INTO tasks (title, deadline, repeat, priority) VALUES (?, ?, ?, ?)',
                (title, (dt + delta).strftime(DATE_FMT), repeat, priority)
            )


def delete_task(task_id):
    with get_db() as conn, conn:
        conn.execute('DELETE FROM tasks WHERE id = ?', (task_id,))


def get_stats():
    now_str = datetime.now().strftime(DATE_FMT)
    with get_db() as conn:
        total = conn.execute('SELECT COUNT(*) FROM tasks').fetchone()[0]
        active = conn.execute(
            'SELECT COUNT(*) FROM tasks WHERE done = 0 AND deadline > ?', (now_str,)).fetchone()[0]
        overdue = conn.execute(
            'SELECT COUNT(*) FROM tasks WHERE done = 0 AND deadline <= ?', (now_str,)).fetchone()[0]
        completed = conn.execute(
            'SELECT COUNT(*) FROM tasks WHERE done = 1').fetchone()[0]
    return total, active, overdue, completed


def set_notified(task_id, stage):
    with get_db() as conn, conn:
        conn.execute('UPDATE tasks SET notified = ? WHERE id = ?', (stage, task_id))


def get_tasks_to_notify():
    """notified: 0 - ничего не слали, 1 - слали «осталось N мин», 2 - слали «дедлайн наступил»."""
    now = datetime.now()
    with get_db() as conn:
        rows = conn.execute(
            'SELECT id, title, deadline, notified FROM tasks WHERE done = 0 AND notified < 2'
        ).fetchall()

    result = []
    for task_id, title, deadline_str, stage in rows:
        try:
            deadline = datetime.strptime(deadline_str, DATE_FMT)
        except ValueError:
            continue
        delta_min = (deadline - now).total_seconds() / 60

        if delta_min <= 0:
            if delta_min < -OVERDUE_LIMIT_MIN:
                set_notified(task_id, 2)
            else:
                result.append((task_id, title, deadline_str, int(delta_min), 2))
        elif delta_min <= REMIND_BEFORE_MIN and stage == 0:
            result.append((task_id, title, deadline_str, math.ceil(delta_min), 1))
    return result


# интер
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Планировщик задач (PyQt6)")
        self.resize(1000, 650)
        init_db()
        self._notifying = False

        self.setStyleSheet("""
            QMainWindow { background-color: #2b2b2b; }
            QLabel { color: #ffffff; font-size: 14px; }
            QLineEdit, QComboBox {
                background-color: #3c3f41; color: #ffffff;
                border: 1px solid #555; border-radius: 4px; padding: 4px;
            }
            QPushButton {
                background-color: #4a4a4a; color: #ffffff;
                border: 1px solid #555; border-radius: 4px; padding: 6px 12px;
            }
            QPushButton:hover { background-color: #5a5a5a; }
            QTableWidget {
                background-color: #2b2b2b; color: #ffffff;
                gridline-color: #444; border: none;
            }
            QHeaderView::section {
                background-color: #3c3f41; color: #ffffff;
                border: 1px solid #555; padding: 4px;
            }
        """)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        input_layout = QHBoxLayout()
        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("Название задачи")
        self.title_input.returnPressed.connect(self.add_task)

        self.deadline_input = QLineEdit()
        self.deadline_input.setPlaceholderText("ГГГГ-ММ-ДД ЧЧ:ММ")
        self.deadline_input.setText(self.default_deadline())
        self.deadline_input.returnPressed.connect(self.add_task)

        self.repeat_combo = QComboBox()
        self.repeat_combo.addItems(["Без повтора", "Каждый день", "Каждую неделю"])

        self.priority_combo = QComboBox()
        self.priority_combo.addItems(["Высокий 🔴", "Средний 🟡", "Низкий 🟢"])
        self.priority_combo.setCurrentIndex(1)

        btn_add = QPushButton("Добавить")
        btn_add.clicked.connect(self.add_task)

        input_layout.addWidget(self.title_input, 3)
        input_layout.addWidget(self.deadline_input, 2)
        input_layout.addWidget(self.repeat_combo, 1)
        input_layout.addWidget(self.priority_combo, 1)
        input_layout.addWidget(btn_add, 1)
        layout.addLayout(input_layout)

        search_layout = QHBoxLayout()
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Поиск по названию...")
        self.search_input.textChanged.connect(self.load_tasks)

        self.status_combo = QComboBox()
        self.status_combo.addItems(["Все задачи", "Активные", "Просроченные", "Завершенные"])
        self.status_combo.currentIndexChanged.connect(self.load_tasks)

        search_layout.addWidget(QLabel("Поиск:"))
        search_layout.addWidget(self.search_input, 2)
        search_layout.addWidget(QLabel("Фильтр:"))
        search_layout.addWidget(self.status_combo, 1)
        layout.addLayout(search_layout)

        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels(
            ["ID", "Приоритет", "Задача", "Дедлайн", "Статус", "Повтор"])
        self.table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionsClickable(False)
        self.table.setSortingEnabled(False)
        layout.addWidget(self.table)

        self.stats_label = QLabel("")
        self.stats_label.setFont(QFont("Arial", 12, QFont.Weight.Bold))
        layout.addWidget(self.stats_label)

        action_layout = QHBoxLayout()
        btn_done = QPushButton("Отметить выполненной")
        btn_done.clicked.connect(self.mark_done)
        btn_delete = QPushButton("Удалить")
        btn_delete.clicked.connect(self.delete_task)
        action_layout.addWidget(btn_done)
        action_layout.addWidget(btn_delete)
        layout.addLayout(action_layout)

        self.load_tasks()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check_notifications)
        self.timer.start(CHECK_INTERVAL_MS)

    @staticmethod
    def default_deadline():
        return (datetime.now() + timedelta(hours=1)).strftime(DATE_FMT)

    def add_task(self):
        title = self.title_input.text().strip()
        deadline = self.deadline_input.text().strip()
        if not title:
            QMessageBox.warning(self, "Ошибка", "Введите название задачи")
            return
        try:
            dt = datetime.strptime(deadline, DATE_FMT)
        except ValueError:
            QMessageBox.warning(self, "Ошибка",
                                "Неверный формат даты. Нужно: ГГГГ-ММ-ДД ЧЧ:ММ")
            return

        repeat_idx = self.repeat_combo.currentIndex()
        priority = {0: 2, 1: 1, 2: 0}[self.priority_combo.currentIndex()]

        add_task(title, dt.strftime(DATE_FMT), repeat_idx, priority)
        self.title_input.clear()
        self.deadline_input.setText(self.default_deadline())
        self.load_tasks()

    def load_tasks(self):
        query = self.search_input.text().strip()
        status_map = {0: 'all', 1: 'active', 2: 'overdue', 3: 'completed'}
        status_filter = status_map[self.status_combo.currentIndex()]

        tasks = get_tasks(search_query=query, status_filter=status_filter)
        self.table.setRowCount(len(tasks))
        now = datetime.now()

        for row, (task_id, title, deadline, done, repeat, priority) in enumerate(tasks):
            self.table.setItem(row, 0, QTableWidgetItem(str(task_id)))

            prio_text = ("🔴 Высокий" if priority == 2
                         else "🟡 Средний" if priority == 1 else "🟢 Низкий")
            self.table.setItem(row, 1, QTableWidgetItem(prio_text))

            title_item = QTableWidgetItem(title)
            self.table.setItem(row, 2, title_item)
            self.table.setItem(row, 3, QTableWidgetItem(deadline))

            status = "Активна"
            text_color = QColor("white")
            if done:
                status = "✓ Выполнена"
                text_color = QColor("#4CAF50")
            else:
                try:
                    hours_left = (datetime.strptime(deadline, DATE_FMT) - now).total_seconds() / 3600
                    if hours_left < 0:
                        status = "Просрочена"
                        text_color = QColor("#F44336")
                    elif hours_left <= 24:
                        status = "Скоро"
                        text_color = QColor("#FFC107")
                except ValueError:
                    pass

            status_item = QTableWidgetItem(status)
            status_item.setForeground(text_color)
            self.table.setItem(row, 4, status_item)

            repeat_text = {0: "Нет", 1: "Ежедневно", 2: "Еженедельно"}.get(repeat, "Нет")
            self.table.setItem(row, 5, QTableWidgetItem(repeat_text))

            if done:
                title_item.setForeground(text_color)

        total, active, overdue, completed = get_stats()
        self.stats_label.setText(
            f"Всего: {total}  |  Активных: {active}  |  "
            f"Просрочено: {overdue}  |  Выполнено: {completed}")

    def get_selected_id(self):
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.information(self, "Инфо", "Выберите задачу")
            return None
        return int(self.table.item(row, 0).text())

    def mark_done(self):
        task_id = self.get_selected_id()
        if task_id is not None:
            mark_done(task_id)
            self.load_tasks()

    def delete_task(self):
        task_id = self.get_selected_id()
        if task_id is not None:
            reply = QMessageBox.question(
                self, 'Удаление', 'Удалить задачу?',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if reply == QMessageBox.StandardButton.Yes:
                delete_task(task_id)
                self.load_tasks()

    def check_notifications(self):
        if self._notifying:
            return

        tasks = get_tasks_to_notify()
        if not tasks:
            return

        self._notifying = True
        try:
            for task_id, title, deadline, minutes_left, stage in tasks:
                if stage == 2:
                    msg = (
                        f"Задача: {title}\n"
                        f"Дедлайн: {deadline}\n"
                        "ДЕДЛАЙН НАСТУПИЛ!"
                    )
                else:
                    msg = (
                        f"Задача: {title}\n"
                        f"Дедлайн: {deadline}\n"
                        f"Осталось: {minutes_left} мин."
                    )

                QMessageBox.warning(self, "Напоминание", msg)

                set_notified(task_id, stage)

            self.load_tasks()
        finally:
            self._notifying = False


if __name__ == '__main__':
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())
