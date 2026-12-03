
import heapq
from itertools import count

from PySide6.QtCore import QObject, QTimer, Signal


class NotificationManager(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()

        self.message = ""
        self.current_id = None
        self.current_priority = -1

        self.queue = []
        self.sequence = count()

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._show_next)

    def show_notification(
        self,
        message,
        duration=6000,
        priority=0,
        notification_id=None,
    ):
        duration = max(1, int(duration))

        # Remove an older alert with the same ID.
        if notification_id is not None:
            self.queue = [
                item
                for item in self.queue
                if item[4] != notification_id
            ]
            heapq.heapify(self.queue)

            if self.current_id == notification_id:
                self._display(
                    message, duration, priority, notification_id
                )
                return

        if not self.message:
            self._display(
                message, duration, priority, notification_id
            )
            return

        if priority > self.current_priority:
            remaining = self.timer.remainingTime()

            if remaining > 0:
                self._enqueue(
                    self.message,
                    remaining,
                    self.current_priority,
                    self.current_id,
                )

            self._display(
                message, duration, priority, notification_id
            )
        else:
            self._enqueue(
                message, duration, priority, notification_id
            )

    def _enqueue(self, message, duration, priority, notification_id):
        heapq.heappush(
            self.queue,
            (
                -priority,
                next(self.sequence),
                message,
                duration,
                notification_id,
            ),
        )

    def _display(self, message, duration, priority, notification_id):
        self.message = message
        self.current_priority = priority
        self.current_id = notification_id

        self.changed.emit()
        self.timer.start(duration)

    def _show_next(self):
        if self.queue:
            negative_priority, _, message, duration, notification_id = (
                heapq.heappop(self.queue)
            )

            self._display(
                message,
                duration,
                -negative_priority,
                notification_id,
            )
        else:
            self.message = ""
            self.current_id = None
            self.current_priority = -1
            self.changed.emit()

    def clear_notification(self, notification_id):
        # Remove matching notifications waiting in the queue.
        self.queue = [
            item
            for item in self.queue
            if item[4] != notification_id
        ]
        heapq.heapify(self.queue)

        # If this notification is visible, dismiss it.
        if self.current_id == notification_id:
            self.timer.stop()
            self._show_next()

    def clear(self):
        # Explicitly clear ALL notifications.
        self.timer.stop()
        self.queue.clear()

        self.message = ""
        self.current_id = None
        self.current_priority = -1

        self.changed.emit()
