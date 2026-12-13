import os
import threading
import traceback
import vlc
from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import LabelBase
from kivy.core.window import Window
from kivy.lang import Builder
from kivy.uix.boxlayout import BoxLayout
from pathlib import Path
from tkinter import Tk, filedialog, messagebox
from utils import format_duration

APP_DIR = Path(__file__).resolve().parent

# Audio file types accepted by the file dialog and by drag and drop
AUDIO_EXTS = ('.mp3', '.wav', '.flac', '.ogg', '.m4a', '.aac', '.webm')

class AudioPlayer(BoxLayout):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)

        self.default = (0.25, 0.25, 0.25, 1)     # normal row
        self.highlight = (0.5, 0.5, 0.5, 1)      # selected row
        self.playing_color = (0.35, 0.35, 0.35, 1)  # playing row (when not selected)
        
        #Empty list to fill and display track list on Kivy GUI
        self.playlist = []

        self.player = vlc.MediaPlayer()  # Regular media player

        self.current_index = 0      # currently highlighted track
        self.playing_index = None   # currently playing track

        em = self.player.event_manager()
        em.event_attach(vlc.EventType.MediaPlayerEndReached, self._on_track_end)

        self.paused = False
        self.last_file_path = ''

        # Set up keyboard listener
        Window.bind(on_key_down=self.on_key_down)
        # Accept files and folders dropped on the window
        Window.bind(on_drop_file=self.on_file_drop)

    def get_media(self):
        root = Tk()
        root.withdraw()              # Hide the Tk root window
        root.attributes('-topmost', True)

        file_paths = filedialog.askopenfilenames(
            title='Select media files',
            initialdir = self.last_file_path,
            filetypes=[
                ('Media files', ' '.join('*' + ext for ext in AUDIO_EXTS)),
                ('All files', '*.*')
            ]
        )

        root.destroy()
        if file_paths:
            for file_path in file_paths:
                file_name = os.path.basename(file_path)
                self.add_media(file_path, file_name)
            self.last_file_path = os.path.dirname(file_paths[-1])
            # Update tracklist to see every new media
            self.show_tracklist()


    def on_file_drop(self, window, file_path, x, y, *args):
        '''Add a dropped audio file, or every audio file in a dropped folder.
        Unsupported files are silently ignored.'''
        path = os.fsdecode(file_path)  # Kivy passes the path as bytes

        if os.path.isdir(path):
            audio_files = []
            for folder, subfolders, files in os.walk(path):
                subfolders.sort()  # walk subfolders in alphabetical order
                audio_files += [os.path.join(folder, f) for f in sorted(files) if f.lower().endswith(AUDIO_EXTS)]
            if not audio_files:
                return
            self.last_file_path = path
        elif path.lower().endswith(AUDIO_EXTS):
            audio_files = [path]
            self.last_file_path = os.path.dirname(path)
        else:
            return

        for audio_file in audio_files:
            self.add_media(audio_file, os.path.basename(audio_file))
        self.show_tracklist()


    def add_media(self, file_path, file_name):
        '''Adds a media file to the list'''
        # Create vlc Media from file
        media = vlc.Media(file_path)
        # Define metadata for this media
        media.parse()
        # Get the duration in SECONDS as INT
        duration = media.get_duration()
        track = {
            'file_path': file_path,
            'file_name': file_name,
            'duration': duration,
            'repeat': False
        }
        # Add track info to playlist
        self.playlist.append(track)
        self.update_track_highlight()


    def remove_media(self, instance):
        if not self.playlist:
            return

        removed_index = self.current_index  # we keep track of the current index BEFORE the track deletion that will change it

        self.playlist.pop(self.current_index)

        # Fix current selection
        if self.current_index >= len(self.playlist):
            self.current_index = max(0, len(self.playlist) - 1)

        # Keep playing_index pointing at the track that is actually playing
        if removed_index == self.playing_index:
            self.stop_audio(None)
        elif self.playing_index is not None and removed_index < self.playing_index:
            self.playing_index -= 1
        self.show_tracklist()
        self.update_track_highlight()


    def move_track_up(self, instance):
        if self.current_index <= 0:
            return

        i = self.current_index

        # Swap tracks
        self.playlist[i], self.playlist[i - 1] = (
            self.playlist[i - 1],
            self.playlist[i]
        )
        self._follow_swap(i, i - 1)

        self.current_index -= 1

        self.show_tracklist()
        self.update_track_highlight()


    def move_track_down(self, instance):
        if self.current_index >= len(self.playlist) - 1:
            return

        i = self.current_index

        # Swap tracks
        self.playlist[i], self.playlist[i + 1] = (
            self.playlist[i + 1],
            self.playlist[i]
        )
        self._follow_swap(i, i + 1)

        self.current_index += 1

        self.show_tracklist()
        self.update_track_highlight()


    def _follow_swap(self, a, b):
        '''Keep playing_index on the same track when tracks a and b swap places'''
        if self.playing_index == a:
            self.playing_index = b
        elif self.playing_index == b:
            self.playing_index = a

    def play_audio(self, instance=None, index=None, select=True):
        '''Play the track at index (default: the selected track).
        select=False plays it without moving the selection.'''
        count = len(self.playlist)
        
        if count == 0:
            return

        target = self.current_index if index is None else index
        target = max(0, min(target, count - 1))

        if select:
            self.current_index = target

        # Resume only if the paused track is the one we're asked to play
        if self.paused and index is None and target == self.playing_index:
            # If yes keep playing at same point
            self.player.play()
        else:
            # Otherwise play the target track from the start
            track = self.playlist[target]
            media = vlc.Media(track['file_path'])
            self.player.set_media(media)
            self.player.play()
        self.playing_index = target
        self.paused = False
        self.update_track_highlight()
        Clock.schedule_interval(self.check_playback, 1)  # Check every second
    
    def check_playback(self, dt):
        if self.player.get_state() != vlc.State.Playing:
            Clock.unschedule(self.check_playback)  # Stop checking when playback finishes

    def stop_audio(self, instance):
        self.paused = False  # Reset pause tracking
        self.player.stop()
        self.playing_index = None
        Clock.unschedule(self.check_playback)  # Ensure the scheduled check stops
        self.update_track_highlight()

    def pause_audio(self, instance):
        if self.playing_index is None:  # nothing playing, nothing to pause
            return
        self.paused = True  # Track paused state
        self.player.set_pause(1)  # explicit pause (player.pause() would toggle)

    def next_track(self, instance):
        '''Skip to the next track'''
        count = len(self.playlist)
        if count == 0:
            return
        # Step from the playing track if there is one, else from the selection
        base = self.playing_index if self.playing_index is not None else self.current_index
        # If last track in playlist, don't go to next
        if base >= count - 1:
            return

        self.play_audio(index=base + 1)

    def previous_track(self, instance):
        '''Go back to the previous track'''
        count = len(self.playlist)
        if count == 0:
            return
        # Step from the playing track if there is one, else from the selection
        base = self.playing_index if self.playing_index is not None else self.current_index
        # If first track in playlist, don't go to previous
        if base <= 0:
            return

        self.play_audio(index=base - 1)

    def ensure_pause(self, instance):
        '''Ensure the player is paused only after it's started playing'''
        if self.player.get_state() == vlc.State.Playing:
            self.pause_audio(None)

    def _on_track_end(self, event):
        """VLC event callback when a track finishes naturally."""

        # schedule to main thread if called from VLC thread
        if threading.current_thread() is not threading.main_thread():
            Clock.schedule_once(lambda dt: self._on_track_end(event))
            return

        count = len(self.playlist)
        ended = self.playing_index
        if count == 0 or ended is None or ended >= count:
            return

        # Selection follows playback only if it was on the track that just ended
        follow = self.current_index == ended

        # Check if the track that just ended is set on repeat
        if self.playlist[ended]['repeat']:
            # prevent duplicate timers and race conditions
            Clock.unschedule(self.check_playback)
            try:
                self.player.stop()
            except Exception:
                pass

            self.play_audio(index=ended, select=follow)
            return

        self.play_audio(index=(ended + 1) % count, select=follow)

    def show_tracklist(self):
        # refering to RecycleView id in kv file
        rv = self.ids.tracklist
        # Assigning track names from tracklist to recycleview
        rv.data = [
            {
                'text': item['file_name'],
                'duration': format_duration(item['duration']),
                'index': i,
                **self._row_state(i),
            } for i, item in enumerate(self.playlist) ]

    def _row_state(self, i):
        '''Display state of row i: selection wins the background, playing is bold'''
        playing = i == self.playing_index
        if i == self.current_index:
            bg = self.highlight
        elif playing:
            bg = self.playing_color
        else:
            bg = self.default
        return {'bg_color': bg, 'playing': playing, 'checked': self.playlist[i]['repeat']}

    def update_track_highlight(self):
        rv = self.ids.tracklist
        # rv.data can briefly be out of sync with the playlist (e.g. mid-removal)
        for i, item in enumerate(rv.data[:len(self.playlist)]):
            item.update(self._row_state(i))
        rv.refresh_from_data()

    def on_row_checkbox(self, index, active):
        self.playlist[index]['repeat'] = active

    def row_pressed(self, index, touch):
        '''Behaviour when media row is (double-)clicked on playlist'''
        self.current_index = index
        self.update_track_highlight()

        if touch.is_double_tap:
            self.play_audio(None, index=index)


    ### KEYBOARD COMMANDS ###

    def on_key_down(self, window, key, *args):

        if key == 32:
            # Toggle pause, only if a track is playing or paused
            if self.playing_index is None:
                return True
            if self.paused:
                self.player.set_pause(0)
                self.paused = False
            else:
                self.pause_audio(None)
            return True

        elif key == 115:
            self.stop_audio(None)

        elif key == 127:
            self.remove_media(None)

        elif key == 273:
            self.move_track_up(None)
            return True

        elif key == 274:
            self.move_track_down(None)
            return True

        elif key == 275:
            self.next_track(None)
            return True

        elif key == 276:
            self.previous_track(None)
            return True

        return False

class RPGSoundtrackApp(App):
    def build(self):
        self.title = 'RPG Soundtrack'
        # Register regular + bold files under one name so `bold: True` works
        LabelBase.register(
            name='NotoSans',
            fn_regular=str(APP_DIR / 'NotoSans-Medium.ttf'),
            fn_bold=str(APP_DIR / 'NotoSans-Bold.ttf'),
        )
        Builder.load_file(str(APP_DIR / 'audio_player.kv'))
        return AudioPlayer()

def show_error(error_text):
    root = Tk()
    root.withdraw()
    root.attributes('-topmost', True)

    messagebox.showerror(
        "RPG Soundtrack - Fatal Error",
        error_text
    )

    root.destroy()

def main():
    try:
        RPGSoundtrackApp().run()

    except Exception as e:
        error_text = traceback.format_exc()
        print(error_text)
        show_error(error_text)
    
if __name__ == '__main__':
    main()