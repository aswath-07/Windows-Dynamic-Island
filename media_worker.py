"""Responsive Windows media monitoring, transport controls and album artwork."""

import asyncio
from queue import Empty, Queue

from PySide6.QtCore import QThread, Signal
from winrt.windows.media.control import (
    GlobalSystemMediaTransportControlsSessionManager,
)
from winrt.windows.storage.streams import DataReader


class MediaWorker(QThread):
    media_changed = Signal(str, str, str)
    artwork_changed = Signal(bytes)
    timeline_changed = Signal(int, int)

    def __init__(self):
        super().__init__()
        self.commands = Queue()

    def send_command(self, command, value=None):
        self.commands.put((command, value))

    def run(self):
        try:
            asyncio.run(self.monitor_media())
        except Exception as error:
            print("Windows media worker stopped:", error)

    async def read_artwork(self, media):
        if media is None or media.thumbnail is None:
            return b""
        try:
            stream = await media.thumbnail.open_read_async()
            size = int(stream.size)
            if size <= 0 or size > 2 * 1024 * 1024:
                return b""
            reader = DataReader(stream)
            try:
                loaded = int(await reader.load_async(size))
                if loaded <= 0:
                    return b""
                buffer = bytearray(loaded)
                reader.read_bytes(buffer)
                return bytes(buffer)
            finally:
                try:
                    reader.close()
                except Exception:
                    pass
        except Exception as error:
            print("Could not read album artwork:", error)
            return b""

    async def execute_command(self, manager, command, value):
        try:
            session = manager.get_current_session()
            if session is None:
                return
            if command == "play_pause":
                success = await session.try_toggle_play_pause_async()
            elif command == "next":
                success = await session.try_skip_next_async()
            elif command == "previous":
                success = await session.try_skip_previous_async()
            elif command == "seek":
                timeline = session.get_timeline_properties()
                playback = session.get_playback_info()
                controls = playback.controls if playback else None
                if timeline is None or controls is None:
                    return
                if not controls.is_playback_position_enabled:
                    return
                start = timeline.start_time.total_seconds()
                minimum = timeline.min_seek_time.total_seconds()
                maximum = timeline.max_seek_time.total_seconds()
                if maximum < minimum:
                    return
                requested = max(minimum, min(start + float(value), maximum))
                success = await session.try_change_playback_position_async(
                    int(requested * 10_000_000)
                )
            else:
                return
            if not success:
                print("Media application did not accept:", command)
        except Exception as error:
            print("Media control error:", command, error)

    async def monitor_media(self):
        try:
            manager = (
                await GlobalSystemMediaTransportControlsSessionManager.request_async()
            )
        except Exception as error:
            print("Could not initialize Windows media:", error)
            self.media_changed.emit("", "", "")
            self.timeline_changed.emit(0, 0)
            self.artwork_changed.emit(b"")
            return

        loop = asyncio.get_running_loop()
        next_refresh = 0.0
        last_track = None
        artwork_task = None
        command_task = None
        pending_refresh = False

        async def refresh():
            nonlocal last_track, artwork_task
            try:
                session = manager.get_current_session()
                if session is None:
                    self.media_changed.emit("", "", "")
                    self.timeline_changed.emit(0, 0)
                    if last_track is not None:
                        last_track = None
                        if artwork_task is not None:
                            artwork_task.cancel()
                        self.artwork_changed.emit(b"")
                    return

                media = await session.try_get_media_properties_async()
                playback = session.get_playback_info()
                title = (media.title or "") if media else ""
                artist = (media.artist or "") if media else ""
                status = playback.playback_status.name if playback else "UNKNOWN"
                self.media_changed.emit(title, artist, status)

                track = (session.source_app_user_model_id, title, artist)
                if track != last_track:
                    last_track = track
                    if artwork_task is not None:
                        artwork_task.cancel()

                    async def update_artwork(track_key, properties):
                        try:
                            image = await self.read_artwork(properties)
                            if track_key == last_track:
                                self.artwork_changed.emit(image)
                        except asyncio.CancelledError:
                            pass

                    artwork_task = asyncio.create_task(update_artwork(track, media))

                timeline = session.get_timeline_properties()
                if timeline is None:
                    self.timeline_changed.emit(0, 0)
                else:
                    start = timeline.start_time.total_seconds()
                    length = max(0, round(timeline.end_time.total_seconds() - start))
                    elapsed = max(
                        0, min(length, round(timeline.position.total_seconds() - start))
                    )
                    self.timeline_changed.emit(elapsed, length)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                print("Media monitoring error:", error)

        # Commands are checked every 40 ms rather than waiting for the next
        # periodic metadata refresh. A separate artwork task cannot hold them up.
        try:
            while not self.isInterruptionRequested():
                if command_task is None or command_task.done():
                    try:
                        command, value = self.commands.get_nowait()
                    except Empty:
                        pass
                    else:
                        command_task = asyncio.create_task(
                            self.execute_command(manager, command, value)
                        )
                        pending_refresh = True

                now = loop.time()
                if (pending_refresh or now >= next_refresh) and (
                    command_task is None or command_task.done()
                ):
                    await refresh()
                    next_refresh = loop.time() + 0.75
                    pending_refresh = False

                await asyncio.sleep(0.04)
        finally:
            tasks = [task for task in (command_task, artwork_task) if task is not None]
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
