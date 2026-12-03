
class ActivityManager:
    def __init__(self):
        self.activities = {}

    def set_activity(self, activity_id, text, priority=0):
        self.activities[activity_id] = {
            "text": text,
            "priority": priority,
        }

    def remove_activity(self, activity_id):
        self.activities.pop(activity_id, None)

    def get_active_activity(self):
        if not self.activities:
            return None

        return max(
            self.activities.values(),
            key=lambda activity: activity["priority"],
        )

    
    def get_active_activity_id(self):
        if not self.activities:
            return None

        return max(
            self.activities,
            key=lambda activity_id: (
                self.activities[activity_id]["priority"]
            ),
        )
